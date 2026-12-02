#!/usr/bin/env python3
"""Measure the baseline SELECTs in isolated PostgreSQL 16 containers."""

import argparse
import csv
import hashlib
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "provided_resources"
IMAGE = "postgres:16"
SCALES = (4, 12)
WARM_RUNS = 5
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


def psql(container: str, statement: str, *options: str) -> str:
    return docker(
        "exec", "-i", "-e", "PGOPTIONS=-c default_transaction_read_only=on", container,
        "psql", "-X", "-q", "-U", "postgres", "-d", "postgres",
        "-v", "ON_ERROR_STOP=1", *options, "-f", "-", statement=statement,
    )


def write_json(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def benchmark_scale(factor: int, queries: list[Path], destination: Path, timings: csv.DictWriter) -> None:
    results = destination / f"scale-{factor}"
    results.mkdir()
    with tempfile.TemporaryDirectory(prefix="healthtech-benchmark-") as temp:
        bundle = Path(temp) / "extract"
        subprocess.run(
            [sys.executable, str(ROOT / "scale_up.py"), "--source", str(SOURCE),
             "--factor", str(factor), "--output", str(bundle)],
            check=True,
        )
        container = Path(temp).name
        docker(
            "run", "-d", "--rm", "--name", container, "--network", "none",
            "-e", "POSTGRES_HOST_AUTH_METHOD=trust",
            "--mount", f"type=bind,source={bundle},target=/lab/extract,readonly",
            IMAGE,
        )
        try:
            wait_for_postgres(container)
            load = docker(
                "exec", "-w", "/lab/extract", container, "psql", "-X", "-U", "postgres",
                "-d", "postgres", "-v", "ON_ERROR_STOP=1", "--single-transaction",
                "-f", "schema.sql", "-f", "load.sql",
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
            for query in queries:
                # Start each cold measurement with fresh PostgreSQL shared
                # buffers. The Docker host's filesystem cache is left alone.
                docker("restart", container)
                wait_for_postgres(container)
                statement = f"{EXPLAIN}\n{query.read_text(encoding='utf-8')}"
                plans = []
                for run in range(WARM_RUNS + 1):
                    phase = "postgres_cold" if run == 0 else "warm"
                    (plan,) = json.loads(psql(container, statement, "-A", "-t"))
                    plans.append({"phase": phase, "run": run, "explain": plan})
                    root = plan["Plan"]
                    timings.writerow({
                        "scale": factor, "query": query.stem, "phase": phase, "run": run,
                        "planning_ms": plan["Planning Time"], "execution_ms": plan["Execution Time"],
                        "result_rows": root["Actual Rows"],
                        "shared_hit_blocks": root["Shared Hit Blocks"],
                        "shared_read_blocks": root["Shared Read Blocks"],
                        "temp_read_blocks": root["Temp Read Blocks"],
                        "temp_written_blocks": root["Temp Written Blocks"],
                    })
                write_json(results / f"{query.stem}.json", plans)
                print(f"Measured {factor}x {query.stem}", flush=True)
        finally:
            docker("stop", container)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new directory for benchmark evidence")
    args = parser.parse_args()
    queries = sorted((ROOT / "scripts" / "baseline").glob("0[1-4]_*.sql"))
    if len(queries) != 4:
        parser.error("expected four baseline query files")
    destination = args.output
    destination.mkdir(parents=True)
    docker_host = json.loads(docker("info", "--format", "{{json .}}"))
    inputs = [
        *queries, ROOT / "scale_up.py", SOURCE / "schema.sql", SOURCE / "load.sql",
        *sorted((SOURCE / "data").glob("*.csv")),
    ]
    write_json(destination / "environment.json", {
        "postgres_image": IMAGE,
        "postgres_image_id": docker("image", "inspect", IMAGE, "--format", "{{.Id}}").strip(),
        "docker_host": {key: docker_host[key] for key in (
            "ServerVersion", "OperatingSystem", "KernelVersion", "Architecture", "NCPU", "MemTotal"
        )},
        "container_settings": "Image defaults, with no CPU or memory limits and no published ports",
        "explain": EXPLAIN,
        "scales": SCALES,
        "warm_runs_per_query": WARM_RUNS,
        "input_sha256": {
            str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in inputs
        },
    })
    with (destination / "timings.csv").open("w", newline="", encoding="utf-8") as stream:
        timings = csv.DictWriter(stream, lineterminator="\n", fieldnames=[
            "scale", "query", "phase", "run", "planning_ms", "execution_ms", "result_rows",
            "shared_hit_blocks", "shared_read_blocks", "temp_read_blocks", "temp_written_blocks",
        ])
        timings.writeheader()
        for factor in SCALES:
            benchmark_scale(factor, queries, destination, timings)
            stream.flush()


if __name__ == "__main__":
    main()
