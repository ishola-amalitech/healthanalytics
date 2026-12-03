#!/usr/bin/env python3
"""Expand the HealthTech extract into a standalone PostgreSQL load bundle."""

import argparse
import csv
import shutil
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import TextIO, cast

# Four dimensions represent the same network and workforce throughout the
# measurement. Their rows and all references to them stay unchanged.
FIXED_TABLES = ("specialties", "departments", "providers")

# Each listed column belongs to an ID domain. The same shift applies to
# every use of that domain, whether the value is a primary key, a valid
# reference, or an orphan. A missing reference receives no shift.
SCALED_COLUMNS = {
    "patients": {"patient_id": "patient"},
    "encounters": {"encounter_id": "encounter", "patient_id": "patient"},
    "diagnoses": {"diagnosis_id": "diagnosis", "encounter_id": "encounter"},
    "procedures": {"procedure_id": "procedure", "encounter_id": "encounter"},
    "billing": {"billing_id": "billing", "encounter_id": "encounter"},
}
DEFAULT_FACTOR = 4
PG_INTEGER_MAX = 2**31 - 1
PG_INTEGER_MIN = -(2**31)


def read_csv(stream: TextIO, path: Path) -> tuple[list[str], Iterator[list[str | None]]]:
    # COPY CSV treats an unquoted empty field as NULL and a quoted empty field
    # as an empty string. QUOTE_NOTNULL preserves that distinction in both
    # directions. The reader needs Python 3.13+ for this behavior.
    reader = csv.reader(stream, quoting=csv.QUOTE_NOTNULL, strict=True)
    header = next(reader, None)
    if not header or any(not column for column in header):
        raise ValueError(f"{path}: missing or invalid CSV header")
    columns = [str(column) for column in header]
    if len(set(columns)) != len(columns):
        raise ValueError(f"{path}: duplicate column names")

    def rows() -> Iterator[list[str | None]]:
        # The csv stub types all readers as list[str], but QUOTE_NOTNULL
        # also returns None for unquoted empty fields on Python 3.13+.
        for row in cast(Iterator[list[str | None]], reader):
            if len(row) != len(columns):
                raise ValueError(f"{path}:{reader.line_num}: expected {len(columns)} fields")
            yield row

    return columns, rows()


def id_value(value: str, path: Path, column: str) -> int:
    number = int(value)
    if not PG_INTEGER_MIN <= number <= PG_INTEGER_MAX:
        raise ValueError(f"{path}: {column} value {value!r} exceeds PostgreSQL integer range")
    return number


def column_positions(header: list[str], mapping: dict[str, str], path: Path) -> dict[int, str]:
    missing = mapping.keys() - set(header)
    if missing:
        raise ValueError(f"{path}: missing columns {', '.join(sorted(missing))}")
    return {header.index(column): domain for column, domain in mapping.items()}


def plan_expansion(data: Path, factor: int) -> tuple[dict[str, int], dict[str, int]]:
    limits: dict[str, tuple[int, int]] = {}
    counts: dict[str, int] = {}

    # Scan every value in each domain, including references without parents.
    # Basing the stride on primary keys alone could move an orphan into a
    # different cohort's key range and silently turn it into a valid link.
    for table, mapping in SCALED_COLUMNS.items():
        path = data / f"{table}.csv"
        with path.open(encoding="utf-8", newline="") as stream:
            header, rows = read_csv(stream, path)
            positions = column_positions(header, mapping, path)
            counts[table] = 0
            for row in rows:
                counts[table] += 1
                for index, domain in positions.items():
                    value = row[index]
                    if value is None or value == "":
                        continue
                    number = id_value(value, path, header[index])
                    low, high = limits.get(domain, (number, number))
                    limits[domain] = (min(low, number), max(high, number))

    strides: dict[str, int] = {}
    for domain, (low, high) in limits.items():
        # The inclusive range fits wholly inside one cohort. The next
        # cohort starts above its maximum, even for sparse or negative IDs.
        stride = high - low + 1
        if high + (factor - 1) * stride > PG_INTEGER_MAX:
            raise ValueError(f"factor {factor} would overflow PostgreSQL integer IDs in {domain!r}")
        strides[domain] = stride
    return strides, counts


def expand_table(
    source: Path,
    output: Path,
    mapping: dict[str, str],
    strides: dict[str, int],
    factor: int,
) -> None:
    with output.open("x", encoding="utf-8", newline="") as destination:
        writer = csv.writer(destination, quoting=csv.QUOTE_NOTNULL)
        # Re-read one cohort at a time so memory use stays independent of
        # the factor. Each file has one header and retains source row order
        # within each cohort. Cohort zero keeps the original IDs.
        for cohort in range(factor):
            with source.open(encoding="utf-8", newline="") as stream:
                header, rows = read_csv(stream, source)
                if cohort == 0:
                    writer.writerow(header)
                positions = column_positions(header, mapping, source)
                shifts = {index: cohort * strides.get(domain, 0) for index, domain in positions.items()}
                for row in rows:
                    if cohort:
                        for index, shift in shifts.items():
                            value = row[index]
                            if value is not None and value != "":
                                row[index] = str(int(value) + shift)
                    writer.writerow(row)


def scale_bundle(source: Path, output: Path, factor: int) -> dict[str, int]:
    source = source.resolve()
    output = output.resolve()
    if output.is_relative_to(source):
        raise ValueError("output must be outside the source bundle")
    if output.exists():
        raise FileExistsError(f"output already exists: {output}")

    data = source / "data"
    for name in ("schema.sql", "load.sql"):
        if not (source / name).is_file():
            raise FileNotFoundError(source / name)
    for table in (*FIXED_TABLES, *SCALED_COLUMNS):
        if not (data / f"{table}.csv").is_file():
            raise FileNotFoundError(data / f"{table}.csv")
    strides, counts = plan_expansion(data, factor)

    # Stage files beside the destination so the completed bundle can be
    # published with one rename. Failures leave no half-written load bundle.
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".scale-up-", dir=output.parent) as temp:
        bundle = Path(temp) / "bundle"
        expanded_data = bundle / "data"
        expanded_data.mkdir(parents=True)
        for name in ("schema.sql", "load.sql"):
            shutil.copyfile(source / name, bundle / name)
        for table in FIXED_TABLES:
            path = data / f"{table}.csv"
            shutil.copyfile(path, expanded_data / path.name)
        for table, mapping in SCALED_COLUMNS.items():
            name = f"{table}.csv"
            expand_table(data / name, expanded_data / name, mapping, strides, factor)
        if output.exists():
            raise FileExistsError(f"output already exists: {output}")
        bundle.rename(output)
    return {table: rows * factor for table, rows in counts.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("provided_resources"),
                        help="bundle containing schema.sql, load.sql and data/ (default: %(default)s)")
    parser.add_argument("--output", type=Path, required=True, help="new directory for the scaled bundle")
    parser.add_argument("--factor", type=int, default=DEFAULT_FACTOR,
                        help="total number of copies of each scalable table (default: %(default)s)")
    args = parser.parse_args()
    if sys.version_info < (3, 13):
        parser.error("Python 3.13 or later is required to preserve CSV nulls")
    if args.factor < 1:
        parser.error("--factor must be a positive integer")
    try:
        counts = scale_bundle(args.source, args.output, args.factor)
    except (OSError, csv.Error, ValueError) as error:
        parser.exit(1, f"scale_up: {error}\n")
    print(f"Wrote {args.output} (factor {args.factor})")
    for table, count in counts.items():
        print(f"  {table}: {count:,} rows")


if __name__ == "__main__":
    main()
