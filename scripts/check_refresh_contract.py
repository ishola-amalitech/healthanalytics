#!/usr/bin/env python3
"""Verify refresh quality counts, rollback, and dated history in a disposable database."""

import argparse
import csv
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

from benchmark_baseline import (
    IMAGE,
    REPORTING,
    REPORTING_MIGRATIONS,
    ROOT,
    SOURCE,
    docker,
    psql,
    refresh_reporting,
    verify_reports,
    wait_for_postgres,
    write_json,
)

SUPPLIED_COUNTS = {
    "specialties": 12,
    "departments": 33,
    "providers": 318,
    "patients": 40520,
    "encounters": 138688,
    "diagnoses": 255612,
    "procedures": 126377,
    "billing": 136612,
}


def latest_batch(container: str) -> str:
    return psql(
        container,
        "SELECT to_jsonb(b) FROM reporting.refresh_batch b ORDER BY refresh_number DESC LIMIT 1;",
        "-At",
    )


def verify_supplied(container: str, output: Path, queries: list[Path]) -> None:
    refresh_reporting(container, "lab-extract-v1", SUPPLIED_COUNTS)
    ledger = latest_batch(container)
    batch = json.loads(ledger)
    checksums = verify_reports(container, queries)

    # Run the clinical exclusions audit independently of the refresh.
    audit = ROOT / "scripts" / "baseline" / "checks" / "diagnosis_procedure_exclusions.sql"
    exclusions = {
        row["source_table"]: {
            key: int(row[key])
            for key in ("blank_code_rows", "unresolved_encounter_rows", "excluded_rows")
        }
        for row in csv.DictReader(psql(container, audit.read_text(), "--csv").splitlines())
    }
    quality = batch["quality_counts"]
    assert quality["code_exclusions"] == exclusions

    results = {}
    for query in queries:
        report = psql(container, query.read_text(), "--csv")
        filename = f"{query.stem}.csv"
        raw = report.encode("utf-8")
        checksum = hashlib.sha256(raw).hexdigest()
        assert checksum == checksums[query.stem]
        rows = list(csv.DictReader(report.splitlines()))
        if query.name.startswith("01"):
            assert (
                sum(int(row["unresolved_patient_encounters"]) for row in rows)
                == quality["unresolved_patient_encounters"]
            )
        (output / filename).write_bytes(raw)
        results[filename] = {"rows": len(rows), "sha256": checksum}

    # Fail after deleting old facts and while inserting their replacements.
    psql(
        container,
        """
        ALTER TABLE reporting.fact_billing
        ADD CONSTRAINT reject_test_insert CHECK (false) NOT VALID;
    """,
        read_only=False,
    )
    try:
        psql(
            container,
            (REPORTING / "03_refresh_from_snapshot.sql").read_text(),
            "-v",
            "batch_id=forced-failure",
            "-v",
            f"expected_counts={json.dumps(SUPPLIED_COUNTS)}",
            "-v",
            "VERBOSITY=terse",  # Omit rejected row values from the error output.
            read_only=False,
        )
    except subprocess.CalledProcessError:
        assert latest_batch(container) == ledger
        assert verify_reports(container, queries) == checksums
    else:
        raise AssertionError("The forced insert failure unexpectedly committed")
    psql(
        container,
        "ALTER TABLE reporting.fact_billing DROP CONSTRAINT reject_test_insert;",
        read_only=False,
    )
    # Replaying a committed batch leaves the publication record intact.
    refresh_reporting(container, "lab-extract-v1", SUPPLIED_COUNTS)
    assert latest_batch(container) == ledger
    write_json(
        output / "manifest.json",
        {
            **batch,
            "postgresql_version": psql(container, "SHOW server_version;", "-At").strip(),
            "results": results,
            "verification": {
                "clinical_and_reporting_csv_match": True,
                "code_exclusions_match_clinical_audit": True,
                "unresolved_patient_count_matches_activity_report": True,
                "refresh_batch_replay": True,
                "forced_failure_preserved_all_four_reports": True,
            },
        },
    )


def verify_dated_fixture(container: str, output: Path, queries: list[Path]) -> None:
    # This tiny staging schema is synthetic. It deliberately includes one
    # code row with both exclusion reasons and one with each reason alone.
    fixture = (ROOT / "tests" / "reporting_refresh_fixture.sql").read_text()
    psql(container, fixture, "--single-transaction", read_only=False)
    manifest = {
        "specialties": 1,
        "departments": 2,
        "providers": 1,
        "patients": 1,
        "encounters": 4,
        "diagnoses": 4,
        "procedures": 4,
        "billing": 0,
    }
    refresh = (REPORTING / "03_refresh_from_snapshot.sql").read_text()
    observations = []
    for day, expected in [(2, [None, 1, 1, 1]), (4, [None, 1, 1, 1, 2])]:
        if day == 4:
            psql(
                container,
                """
                UPDATE fixture.providers SET department_id = 2;
                INSERT INTO fixture.encounters
                    (encounter_id, patient_id, provider_id, department_id,
                     visit_type, admission_date, specialty_id)
                VALUES (6, 1, 1, 1, 'outpatient', '2026-01-04', 1);
            """,
                "--single-transaction",
                read_only=False,
            )
            manifest["encounters"] = 5
        observed_on = f"2026-01-0{day}"
        psql(
            container,
            refresh,
            "-v",
            f"batch_id=fixture-day-{day}",
            "-v",
            "source_schema=fixture",
            "-v",
            f"snapshot_date={observed_on}",
            "-v",
            f"expected_counts={json.dumps(manifest)}",
            read_only=False,
        )
        batch = json.loads(latest_batch(container))
        quality = batch["quality_counts"]
        assert batch["snapshot_date"] == observed_on
        assert quality["unknown_provider_assignments"] == 1
        assert quality["unresolved_patient_encounters"] == 1
        assert batch["reporting_counts"]["pairs"] == 1
        exclusions = {
            "blank_code_rows": 2,
            "unresolved_encounter_rows": 2,
            "excluded_rows": 3,
        }
        assert quality["code_exclusions"] == {
            "diagnoses": exclusions,
            "procedures": exclusions,
        }
        activity = list(
            csv.DictReader(psql(container, queries[0].read_text(), "--csv").splitlines())
        )
        assert [(row["specialty"], row["visit_type"]) for row in activity] == [
            ("Specialty 1", "outpatient"),
            ("Specialty 1", "Unknown visit type"),
            ("Unknown specialty", "outpatient"),
        ]
        coverage = json.loads(
            psql(
                container,
                """
            SELECT jsonb_agg(jsonb_build_object(
                'admission_day', e.admission_date,
                'assigned_department', h.department_id,
                'recorded_department', e.encounter_department_id
            ) ORDER BY e.encounter_id)
            FROM reporting.fact_encounter e
            LEFT JOIN reporting.dim_provider_department_assignment h
                USING (provider_department_assignment_id);
        """,
                "-At",
            )
        )
        assert [visit["assigned_department"] for visit in coverage] == expected
        assert all(visit["recorded_department"] == 1 for visit in coverage)
        observations.append({"batch": batch, "synthetic_encounter_coverage": coverage})
    write_json(
        output / "dated-fixture.json",
        {"synthetic_fixture": True, "observations": observations},
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new evidence directory")
    output = parser.parse_args().output
    output.mkdir(parents=True)
    queries = sorted((REPORTING / "queries").glob("0[1-4]_*.sql"))
    with tempfile.TemporaryDirectory(prefix="healthtech-refresh-check-") as temporary:
        container = Path(temporary).name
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
            f"type=bind,source={SOURCE},target=/lab/extract,readonly",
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
                    migration.read_text(),
                    "--single-transaction",
                    read_only=False,
                )
            verify_supplied(container, output, queries)
            for migration in REPORTING_MIGRATIONS[1:]:
                psql(
                    container,
                    migration.read_text(),
                    "--single-transaction",
                    read_only=False,
                )
            verify_dated_fixture(container, output, queries)
        finally:
            docker("stop", container)


if __name__ == "__main__":
    main()
