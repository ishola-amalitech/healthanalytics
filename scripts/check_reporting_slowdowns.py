#!/usr/bin/env python3
"""Isolate the effect of date and specialty statistics on the 4x reports."""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import cast

from benchmark_baseline import (
    EXPLAIN,
    IMAGE,
    REPORTING,
    REPORTING_MIGRATIONS,
    ROOT,
    SOURCE,
    WARM_RUNS,
    PlanRun,
    docker,
    explain_query,
    psql,
    refresh_reporting,
    verify_reports,
    wait_for_postgres,
    write_json,
)

QUERIES = (
    "01_monthly_specialty_activity.sql",
    "04_monthly_specialty_revenue.sql",
)


def capture(container: str, destination: Path, outputs: dict[str, str]) -> None:
    destination.mkdir()
    # Capture planner statistics before the queries. Disable automatic
    # statistics updates on these two dimensions for the controlled test.
    stats = psql(
        container,
        """
        SELECT tablename, attname, null_frac, n_distinct
        FROM pg_stats
        WHERE schemaname = 'reporting'
          AND tablename IN ('dim_date', 'dim_specialty')
        ORDER BY tablename, attname;
    """,
        "--csv",
    )
    (destination / "dimension_stats.csv").write_text(stats, encoding="utf-8")
    for name in QUERIES:
        query = (REPORTING / "queries" / name).read_text(encoding="utf-8")
        docker("restart", container)
        wait_for_postgres(container)
        runs: list[PlanRun] = [
            {
                "phase": "postgres_cold" if run == 0 else "warm",
                "run": run,
                "explain": explain_query(container, query),
            }
            for run in range(WARM_RUNS + 1)
        ]
        write_json(destination / f"{Path(name).stem}.json", runs)
        print(f"{destination.name}: measured {name}", flush=True)
    # Only the two slowdowns are timed. All four reports must still agree
    # with the baseline under each statistics condition.
    queries = sorted((REPORTING / "queries").glob("0[1-4]_*.sql"))
    hashes = verify_reports(container, queries)
    if hashes != outputs:
        raise RuntimeError(
            f"{destination.name}: output checksums differ from the clinical baseline"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="healthtech-stats-") as temp:
        bundle = Path(temp) / "extract"
        subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "scale_up.py"),
                "--source",
                str(SOURCE),
                "--factor",
                "4",
                "--output",
                str(bundle),
            ],
            check=True,
        )
        container = Path(temp).name
        docker(
            "run",
            "-d",
            "--rm",
            "--name",
            container,
            "--network",
            "none",
            "-e",
            "POSTGRES_HOST_AUTH_METHOD=trust",
            "--mount",
            f"type=bind,source={bundle},target=/lab/extract,readonly",
            IMAGE,
        )
        try:
            wait_for_postgres(container)
            docker(
                "exec",
                "-w",
                "/lab/extract",
                container,
                "psql",
                "-X",
                "-U",
                "postgres",
                "-d",
                "postgres",
                "-v",
                "ON_ERROR_STOP=1",
                "--single-transaction",
                "-f",
                "schema.sql",
                "-f",
                "load.sql",
            )
            for migration in REPORTING_MIGRATIONS:
                psql(
                    container,
                    migration.read_text(encoding="utf-8"),
                    "--single-transaction",
                    read_only=False,
                )
            psql(
                container,
                """
                ALTER TABLE reporting.dim_date SET (autovacuum_enabled = false);
                ALTER TABLE reporting.dim_specialty SET (autovacuum_enabled = false);
            """,
                read_only=False,
            )
            manifest = cast(
                dict[str, int],
                json.loads(
                    psql(
                        container,
                        """
                SELECT jsonb_build_object(
                    'encounters', (SELECT count(*) FROM clinical.encounters),
                    'patients', (SELECT count(*) FROM clinical.patients),
                    'providers', (SELECT count(*) FROM clinical.providers),
                    'specialties', (SELECT count(*) FROM clinical.specialties),
                    'departments', (SELECT count(*) FROM clinical.departments),
                    'diagnoses', (SELECT count(*) FROM clinical.diagnoses),
                    'procedures', (SELECT count(*) FROM clinical.procedures),
                    'billing', (SELECT count(*) FROM clinical.billing)
                );
            """,
                        "-A",
                        "-t",
                    )
                ),
            )
            refresh = refresh_reporting(container, "stats-check-4x", manifest)
            outputs = {
                path.stem: hashlib.sha256(
                    psql(container, path.read_text(encoding="utf-8"), "--csv").encode(
                        "utf-8"
                    )
                ).hexdigest()
                for path in sorted((ROOT / "scripts" / "baseline").glob("0[1-4]_*.sql"))
            }
            write_json(
                args.output / "environment.json",
                {
                    "scale": 4,
                    "postgres_version": psql(
                        container, "SHOW server_version;", "-A", "-t"
                    ).strip(),
                    "image_id": docker(
                        "image", "inspect", IMAGE, "--format", "{{.Id}}"
                    ).strip(),
                    "explain": EXPLAIN,
                    "warm_runs": WARM_RUNS,
                    "refresh_batch_id": refresh["batch"]["batch_id"],
                    "expected_output_sha256": outputs,
                },
            )
            print("4x reporting facts ready; running statistics control.", flush=True)
            capture(container, args.output / "before", outputs)
            psql(
                container,
                "ANALYZE reporting.dim_date, reporting.dim_specialty;",
                read_only=False,
            )
            capture(container, args.output / "after", outputs)
        finally:
            docker("stop", container)


if __name__ == "__main__":
    main()
