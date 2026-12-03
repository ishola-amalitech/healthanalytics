#!/usr/bin/env python3
"""Verify submission links, evidence, and Git paths without a live database."""

import csv
import hashlib
import json
import re
import subprocess
from pathlib import Path, PurePosixPath
from typing import TypedDict, cast

from benchmark_baseline import PlanRun

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
EVIDENCE = DOCS / "evidence"


class AnswerEvidence(TypedDict):
    rows: int
    sha256: str


class AnswerManifest(TypedDict):
    results: dict[str, AnswerEvidence]
    quality_counts: dict[str, object]


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def git(*args: str) -> str:
    return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True)


def private_path(path: str) -> bool:
    filename = PurePosixPath(path).name
    return (
        path.startswith(("provided_resources/data/", "generated/", ".venv-review/"))
        or filename == "AGENTS.md"
        or (filename.startswith(".env") and filename != ".env.example")
        or (filename.endswith(".csv") and not path.startswith("docs/evidence/"))
        or filename.endswith((".dump", ".backup"))
    )


def check_repository_paths() -> None:
    included = git("ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    history = git("log", "--all", "--full-history", "--name-only", "--format=").splitlines()
    exposed = sorted({path for path in included + history if private_path(path)})
    require(
        not exposed, f"Review private paths in the submission or Git history: {', '.join(exposed)}"
    )
    cleanup = [
        path
        for path in included
        if path.endswith((".pyc", ":Zone.Identifier")) and (ROOT / path).exists()
    ]
    require(not cleanup, f"Remove generated or download artifacts: {', '.join(cleanup)}")


def check_links() -> None:
    documents = [ROOT / "README.md", *DOCS.rglob("*.md")]
    # Use the same slug convention as the headings linked in the README.
    headings = {
        re.sub(r"[^\w -]", "", heading.lower()).replace(" ", "-")
        for heading in re.findall(r"^#{1,6} (.+)$", documents[0].read_text(), re.MULTILINE)
    }
    for document in documents:
        for link in re.findall(r"\]\(([^)]+)\)", document.read_text()):
            if "://" in link:
                continue
            target, _, fragment = link.partition("#")
            if target:
                require((document.parent / target).exists(), f"{document.name}: missing {link}")
            if not target and document == documents[0]:
                require(fragment in headings, f"README.md: missing heading {link}")


def check_answers(report_names: set[str]) -> None:
    answers = EVIDENCE / "report-answers"
    manifest = cast(AnswerManifest, json.loads((answers / "manifest.json").read_text()))
    require(
        set(manifest["results"]) == {f"{name}.csv" for name in report_names},
        "Expected four report exports",
    )
    for filename, result in manifest["results"].items():
        path = answers / filename
        require(
            hashlib.sha256(path.read_bytes()).hexdigest() == result["sha256"],
            f"Changed report: {filename}",
        )
        with path.open(newline="") as stream:
            rows = list(csv.DictReader(stream))
            require(
                len(rows) == result["rows"],
                f"Wrong row count: {filename}",
            )
        if filename.startswith("01_"):
            unresolved = sum(int(row["unresolved_patient_encounters"]) for row in rows)
            require(
                unresolved == manifest["quality_counts"]["unresolved_patient_encounters"],
                "Unresolved-patient count differs between activity and the refresh ledger",
            )


def check_benchmark_inputs() -> None:
    for layer in ("baseline", "reporting"):
        path = EVIDENCE / layer / "environment.json"
        checksums = cast(dict[str, str], json.loads(path.read_text())["input_sha256"])
        require("scripts/scale_up.py" in checksums, f"Missing scaler checksum: {path}")
        require(not any(private_path(name) for name in checksums), f"Private inputs in {path}")


def check_scaled_output_checksums(report_names: set[str]) -> None:
    reporting = EVIDENCE / "reporting"
    hashes = {}
    for scale in (4, 12):
        path = reporting / f"scale-{scale}" / "output_checksums.json"
        values = cast(dict[str, str], json.loads(path.read_text()))
        require(values.keys() == report_names, f"Expected all four report checksums: {path}")
        hashes[scale] = values
    require(
        all(hashes[4][name] != hashes[12][name] for name in report_names),
        "Expected the scaled counts and amounts to change each report output",
    )
    stats = reporting / "scale-4" / "dimension-stats" / "environment.json"
    stats_hashes = cast(dict[str, str], json.loads(stats.read_text())["expected_output_sha256"])
    require(stats_hashes == hashes[4], "Statistics follow-up must reconcile all four 4× reports")


def check_benchmarks(report_names: set[str]) -> None:
    for layer in ("baseline", "reporting"):
        root = EVIDENCE / layer
        with (root / "timings.csv").open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        observed = {(int(row["scale"]), row["query"], int(row["run"])): row for row in rows}
        expected = {
            (scale, name, run) for scale in (4, 12) for name in report_names for run in range(6)
        }
        require(
            len(rows) == len(expected) and observed.keys() == expected,
            f"Incomplete {layer} timings",
        )
        for scale in (4, 12):
            for name in report_names:
                plan_path = root / f"scale-{scale}" / f"{name}.json"
                plans = cast(list[PlanRun], json.loads(plan_path.read_text()))
                require(len(plans) == 6, f"Incomplete plans: {plan_path}")
                for run, plan in enumerate(plans):
                    row = observed[scale, name, run]
                    phase = "postgres_cold" if run == 0 else "warm"
                    valid = (
                        plan["run"] == run
                        and plan["phase"] == row["phase"] == phase
                        and float(row["execution_ms"]) == plan["explain"]["Execution Time"]
                        and int(row["result_rows"]) == plan["explain"]["Plan"]["Actual Rows"]
                    )
                    require(valid, f"Timing disagrees with execution plan: {plan_path}, run {run}")


def main() -> None:
    reports = {path.stem for path in (ROOT / "scripts" / "baseline").glob("0[1-4]_*.sql")}
    require(len(reports) == 4, "Expected four clinical baseline queries")
    check_repository_paths()
    check_links()
    check_answers(reports)
    check_benchmark_inputs()
    check_benchmarks(reports)
    check_scaled_output_checksums(reports)
    print(
        "Submission checks passed: links, Git paths, four aggregate exports, and 96 benchmark runs."
    )


if __name__ == "__main__":
    main()
