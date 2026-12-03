#!/usr/bin/env python3
"""Measure clinical baseline or reporting SELECTs in isolated PostgreSQL 16 containers."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import TypedDict, cast

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "provided_resources"
IMAGE = "postgres:16"
SCALES = (4, 12)
WARM_RUNS = 5
REPORTING = ROOT / "scripts" / "reporting"
REPORTING_MIGRATIONS = (
    REPORTING / "01_create_schema.sql",
    REPORTING / "02_refresh_metadata.sql",
    REPORTING / "create_indexes.sql",
)
REFRESH_SQL = REPORTING / "03_refresh_from_snapshot.sql"
EXPLAIN = "EXPLAIN (ANALYZE, BUFFERS, SETTINGS, TIMING OFF, SUMMARY ON, FORMAT JSON)"
SETTINGS = """
SELECT name, setting, unit FROM pg_settings
WHERE name IN (
    'server_version', 'block_size', 'shared_buffers', 'effective_cache_size',
    'work_mem', 'maintenance_work_mem', 'jit', 'max_parallel_workers',
    'max_parallel_workers_per_gather', 'parallel_leader_participation',
    'random_page_cost', 'seq_page_cost', 'track_io_timing'
)
ORDER BY name;
"""


class BatchEvidence(TypedDict):
    batch_id: str
    refresh_number: int
    source_counts: dict[str, int]
    reporting_counts: dict[str, int]


class RefreshMeasurement(TypedDict):
    wall_seconds: float
    batch: BatchEvidence


PlanNode = TypedDict(
    "PlanNode",
    {
        "Actual Rows": int,
        "Shared Hit Blocks": int,
        "Shared Read Blocks": int,
        "Temp Read Blocks": int,
        "Temp Written Blocks": int,
    },
)
ExplainPlan = TypedDict(
    "ExplainPlan",
    {
        "Plan": PlanNode,
        "Planning Time": float,
        "Execution Time": float,
    },
)


class PlanRun(TypedDict):
    phase: str
    run: int
    explain: ExplainPlan


def explain_query(container: str, query: str) -> ExplainPlan:
    (plan,) = cast(
        list[ExplainPlan], json.loads(psql(container, f"{EXPLAIN}\n{query}", "-A", "-t"))
    )
    return plan


def docker(*args: str, statement: str | None = None) -> str:
    return subprocess.run(
        ["docker", *args], input=statement, text=True, stdout=subprocess.PIPE, check=True
    ).stdout


def wait_for_postgres(container: str) -> None:
    # Probe TCP inside the isolated container. The temporary setup server
    # accepts only Unix socket connections while the image initializes.
    for _ in range(60):
        result = subprocess.run(
            ["docker", "exec", container, "pg_isready", "-q", "-h", "127.0.0.1", "-U", "postgres"],
            check=False,
        )
        if result.returncode == 0:
            return
        time.sleep(1)
    raise RuntimeError(f"PostgreSQL did not become ready in {container}")


def psql(container: str, statement: str, *options: str, read_only: bool = True) -> str:
    environment = ("-e", "PGOPTIONS=-c default_transaction_read_only=on") if read_only else ()
    return docker(
        "exec",
        "-i",
        *environment,
        container,
        "psql",
        "-X",
        "-q",
        "-U",
        "postgres",
        "-d",
        "postgres",
        "-v",
        "ON_ERROR_STOP=1",
        *options,
        "-f",
        "-",
        statement=statement,
    )


def write_json(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def refresh_reporting(
    container: str, batch_id: str, manifest: dict[str, int]
) -> RefreshMeasurement:
    started = time.perf_counter()
    psql(
        container,
        REFRESH_SQL.read_text(encoding="utf-8"),
        "-v",
        f"batch_id={batch_id}",
        "-v",
        f"expected_counts={json.dumps(manifest)}",
        read_only=False,
    )
    wall_seconds = time.perf_counter() - started
    # Read the latest committed ledger entry after timing the invocation.
    batch = cast(
        BatchEvidence,
        json.loads(
            psql(
                container,
                """
        SELECT to_jsonb(b)
        FROM reporting.refresh_batch b
        ORDER BY refresh_number DESC LIMIT 1;
    """,
                "-A",
                "-t",
            )
        ),
    )
    if batch["batch_id"] != batch_id or batch["source_counts"] != manifest:
        raise RuntimeError(f"Refresh did not publish expected batch {batch_id}")
    return {"wall_seconds": round(wall_seconds, 3), "batch": batch}


def verify_reports(container: str, queries: list[Path]) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for query in queries:
        baseline = ROOT / "scripts" / "baseline" / query.name
        clinical = psql(container, baseline.read_text(encoding="utf-8"), "--csv")
        reporting = psql(container, query.read_text(encoding="utf-8"), "--csv")
        if reporting != clinical:
            raise RuntimeError(f"{query.name}: reporting output differs from baseline")
        hashes[query.stem] = hashlib.sha256(reporting.encode("utf-8")).hexdigest()
    return hashes


def benchmark_scale(
    factor: int,
    queries: list[Path],
    destination: Path,
    timings: csv.DictWriter[str],
    layer: str,
) -> None:
    results = destination / f"scale-{factor}"
    results.mkdir()
    with tempfile.TemporaryDirectory(prefix="healthtech-benchmark-") as temp:
        bundle = Path(temp) / "extract"
        subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "scale_up.py"),
                "--source",
                str(SOURCE),
                "--factor",
                str(factor),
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
            load = docker(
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
            # The supplied loader emits timings for CSV imports. Keep its
            # final row-count table as evidence and omit import timings.
            row_counts = " table_name" + load.split(" table_name", 1)[1].split("\n\nTime:", 1)[0]
            (results / "loaded_rows.txt").write_text(
                "\n".join(line.rstrip() for line in row_counts.splitlines()) + "\n",
                encoding="utf-8",
            )
            (results / "postgres_settings.csv").write_text(
                psql(container, SETTINGS, "--csv"), encoding="utf-8"
            )
            initial: RefreshMeasurement | None = None
            manifest: dict[str, int] = {}
            if layer == "reporting":
                # Use the row counts verified by the scaled source load.
                for line in row_counts.splitlines():
                    key, separator, count = line.partition("|")
                    if separator and count.strip().isdecimal():
                        manifest[key.strip()] = int(count)
                for migration in REPORTING_MIGRATIONS:
                    psql(
                        container,
                        migration.read_text(encoding="utf-8"),
                        "--single-transaction",
                        read_only=False,
                    )
                initial = refresh_reporting(container, f"scale-{factor}-initial", manifest)
                write_json(results / "initial_refresh.json", initial)
                print(
                    f"Published {factor}x reporting facts in {initial['wall_seconds']:.3f}s",
                    flush=True,
                )
            for query in queries:
                # Start each cold measurement with fresh PostgreSQL shared
                # buffers. The Docker host's filesystem cache is left alone.
                docker("restart", container)
                wait_for_postgres(container)
                statement = query.read_text(encoding="utf-8")
                plans: list[PlanRun] = []
                for run in range(WARM_RUNS + 1):
                    phase = "postgres_cold" if run == 0 else "warm"
                    plan = explain_query(container, statement)
                    plans.append({"phase": phase, "run": run, "explain": plan})
                    root = plan["Plan"]
                    timings.writerow(
                        {
                            "scale": factor,
                            "query": query.stem,
                            "phase": phase,
                            "run": run,
                            "planning_ms": plan["Planning Time"],
                            "execution_ms": plan["Execution Time"],
                            "result_rows": root["Actual Rows"],
                            "shared_hit_blocks": root["Shared Hit Blocks"],
                            "shared_read_blocks": root["Shared Read Blocks"],
                            "temp_read_blocks": root["Temp Read Blocks"],
                            "temp_written_blocks": root["Temp Written Blocks"],
                        }
                    )
                write_json(results / f"{query.stem}.json", plans)
                print(f"Measured {factor}x {query.stem}", flush=True)
            if initial is not None:
                output_hashes = verify_reports(container, queries)
                write_json(results / "output_checksums.json", output_hashes)
                if factor == SCALES[0]:
                    # Publish a distinct ID with the same input so we time
                    # replacing populated facts and avoid the replay shortcut.
                    repeated = refresh_reporting(container, f"scale-{factor}-replacement", manifest)
                    if (
                        repeated["batch"]["reporting_counts"]
                        != initial["batch"]["reporting_counts"]
                    ):
                        raise RuntimeError("Replacement refresh changed the reporting counts")
                    ledger = psql(
                        container,
                        "SELECT batch_id FROM reporting.refresh_batch ORDER BY refresh_number;",
                        "-A",
                        "-t",
                    ).splitlines()
                    if ledger != [initial["batch"]["batch_id"], repeated["batch"]["batch_id"]]:
                        raise RuntimeError("Expected both the previous and current ledger entries")
                    if verify_reports(container, queries) != output_hashes:
                        raise RuntimeError("Replacement changed report output for the same input")
                    write_json(results / "replacement_refresh.json", repeated)
                    write_json(
                        results / "replacement_verification.json",
                        {
                            "ledger_batch_ids_in_publish_order": ledger,
                            "current_batch_id": ledger[-1],
                            "report_outputs_match_initial": True,
                        },
                    )
                    print(
                        f"Replaced {factor}x reporting facts in {repeated['wall_seconds']:.3f}s",
                        flush=True,
                    )
        finally:
            docker("stop", container)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, required=True, help="new directory for benchmark evidence"
    )
    parser.add_argument("--layer", choices=("baseline", "reporting"), default="baseline")
    args = parser.parse_args()
    query_path = (
        REPORTING / "queries" if args.layer == "reporting" else ROOT / "scripts" / "baseline"
    )
    queries = sorted(query_path.glob("0[1-4]_*.sql"))
    if len(queries) != 4:
        parser.error(f"expected four {args.layer} query files")
    destination = args.output
    destination.mkdir(parents=True)
    docker_host = json.loads(docker("info", "--format", "{{json .}}"))
    inputs = [
        *queries,
        ROOT / "scripts" / "scale_up.py",
        SOURCE / "schema.sql",
        SOURCE / "load.sql",
    ]
    if args.layer == "reporting":
        inputs.extend((*REPORTING_MIGRATIONS, REFRESH_SQL))
        inputs.extend((ROOT / "scripts" / "baseline") / query.name for query in queries)
    write_json(
        destination / "environment.json",
        {
            "layer": args.layer,
            "postgres_image": IMAGE,
            "postgres_image_id": docker("image", "inspect", IMAGE, "--format", "{{.Id}}").strip(),
            "docker_host": {
                key: docker_host[key]
                for key in (
                    "ServerVersion",
                    "OperatingSystem",
                    "KernelVersion",
                    "Architecture",
                    "NCPU",
                    "MemTotal",
                )
            },
            "container_settings": "Image defaults, with no CPU or memory limits and no published ports",
            "explain": EXPLAIN,
            "scales": SCALES,
            "warm_runs_per_query": WARM_RUNS,
            "input_sha256": {
                str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in inputs
            },
        },
    )
    with (destination / "timings.csv").open("w", newline="", encoding="utf-8") as stream:
        timings = csv.DictWriter(
            stream,
            lineterminator="\n",
            fieldnames=[
                "scale",
                "query",
                "phase",
                "run",
                "planning_ms",
                "execution_ms",
                "result_rows",
                "shared_hit_blocks",
                "shared_read_blocks",
                "temp_read_blocks",
                "temp_written_blocks",
            ],
        )
        timings.writeheader()
        for factor in SCALES:
            benchmark_scale(factor, queries, destination, timings, args.layer)
            stream.flush()


if __name__ == "__main__":
    main()
