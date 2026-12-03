# HealthTech Analytics lab

## Lab overview

HealthTech Analytics needs reliable hospital reports without sending
analyst queries to the live clinical database. This lab uses a supplied
clinical extract to audit data quality, measure the original query
performance, and build a separate reporting layer in PostgreSQL 16.
The four required reports cover monthly specialty activity, common
diagnosis–procedure combinations, 30-day readmissions, and specialty
revenue.

The local Compose database holds the extract in `clinical` and the
validated reporting tables in `reporting`. The refresh rebuilds the
report tables from a complete extract and tracks dated provider department
assignments as evidence arrives. The Streamlit review app shows the live
reports, the 4× and 12× benchmark comparisons, and the Specialty Demand
Planner implemented as the lab's extra improvement. [Lab brief](lab_brief.md)

## Table of contents

- [Lab overview](#lab-overview)
- [Set up the project](#set-up-the-project)
  - [Prepare the local environment](#prepare-the-local-environment)
  - [Initialize the persistent local lab database](#initialize-the-persistent-local-lab-database)
  - [Refresh reporting from a snapshot](#refresh-reporting-from-a-snapshot)
  - [Open the Streamlit review app](#open-the-streamlit-review-app)
- [Refresh operations](#refresh-operations)
- [Verify the submission](#verify-the-submission)
- [Key files and directories](#key-files-and-directories)
- [Technical review order](#technical-review-order)
- [Generate the benchmark extracts](#generate-the-benchmark-extracts)
- [Load a scaled bundle into a disposable database](#load-a-scaled-bundle-into-a-disposable-database)
- [Run the clinical baseline reports](#run-the-clinical-baseline-reports)

## Set up the project

Run the commands from the repository root. For a fresh checkout, prepare
the environment, initialize PostgreSQL, publish the first reporting batch,
and then launch Streamlit. If your lab database already contains a
published batch, you can go straight to [opening the app](#open-the-streamlit-review-app).

### Prepare the local environment

You need Docker with Docker Compose v2 and Python **3.13.x or 3.14.x**
for the extract tooling. Use `uv` and Python **3.14.10** for the
Streamlit app. Its installation command pins that interpreter and uses
`requirements-review.lock` as the sole dependency list. The database
benchmarks used PostgreSQL **16.16**.
[Benchmark environment](docs/evidence/baseline/environment.json)

1. Place the eight supplied CSV files in `provided_resources/data/`. The
   repo includes the schema and loader, and Git ignores the data directory.
2. If you need a local `.env`, copy the template and open the new file to
   set `POSTGRES_PASSWORD` to a unique local password.

   ```sh
   test -f .env || cp .env.example .env
   ```

The default database and user are both `healthanalytics`. PostgreSQL
exposes the configured port on `127.0.0.1`. The Compose service uses
these credentials when it first initializes the database volume.

### Initialize the persistent local lab database

Run the ordered setup once from the repository root:

```sh
./setup-lab
```

It starts PostgreSQL, checks the eight CSV headers against the loader,
applies the reporting schema, refresh metadata, and indexes, and publishes
the supplied batch.
Re-running setup resumes from completed steps and keeps an existing
published batch. The named volume persists across service restarts.

The equivalent manual initialization is listed here for review:

```sh
docker compose up -d --wait postgres

docker compose exec -T -w /lab/extract postgres sh -c \
  'psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB" --single-transaction -v ON_ERROR_STOP=1 -f -' \
  < scripts/load_clinical_extract.sql

docker compose exec -T postgres sh -c \
  'psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB" --single-transaction -v ON_ERROR_STOP=1 -f -' \
  < scripts/reporting/01_create_schema.sql
```

These are first-time setup steps. The source loader refuses to run if a
`clinical` schema exists because the supplied source SQL starts by dropping
that schema. The initial reporting migration also stops if `reporting`
already exists. Each step runs in its own transaction so a failed statement
rolls back that step.

The `clinical` schema holds the supplied extract for baseline queries. The
`reporting` schema has the tables and constraints for the three grains in
[ADR-001](docs/adr/ADR-001-reporting-table-grains.md).

### Refresh reporting from a snapshot

For manual setup, apply the refresh metadata and index migrations before
publishing the first batch. Both migrations are safe to reapply.

```sh
(
  set -e
  for migration in scripts/reporting/02_refresh_metadata.sql scripts/reporting/create_indexes.sql; do
    docker compose exec -T postgres sh -c \
      'psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB" --single-transaction -v ON_ERROR_STOP=1 -f -' \
      < "$migration"
  done
)
```

Run the refresh in a fresh psql process. This example uses the supplied
undated clinical fixture. Use a new batch ID for a new extract. Pass
`-v source_schema=SCHEMA` for another staged snapshot and
`-v snapshot_date=YYYY-MM-DD` when the snapshot's observation date is known.
For a delivered batch, import its eight tables into a staging schema in the
reporting database before calling the refresh. Use the eight expected row
counts from that batch's delivery manifest.

```sh
counts='{"specialties":12,"departments":33,"providers":318,"patients":40520,"encounters":138688,"diagnoses":255612,"procedures":126377,"billing":136612}'
batch_id=lab-extract-v1
source_schema=clinical
snapshot_date='' # The supplied extract has no trusted provider observation date.
docker compose exec -T postgres sh -c \
  'psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB" "$@"' sh \
  -v "batch_id=$batch_id" -v "source_schema=$source_schema" \
  -v "snapshot_date=$snapshot_date" -v "expected_counts=$counts" -f - \
  < scripts/reporting/03_refresh_from_snapshot.sql
```

The refresh script manages its own transaction. It includes one success
record per published batch in `reporting.refresh_batch`. Query that ledger
by `refresh_number DESC` to see which batch the reports serve and its
validation counts. The [refresh policy](docs/adr/ADR-003-refresh-reporting-from-complete-snapshots.md)
explains dated provider observations, replay, failure, and scheduling.

Run the four SQL reports in `scripts/reporting/queries/` against the local
database after refresh. See the [reporting benchmark](docs/05-reporting-performance.md)
for the scaled comparison and saved plans. For example:

```sh
docker compose exec -T postgres sh -c \
  'psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -f -' \
  < scripts/reporting/queries/03_thirty_day_readmissions.sql
```

### Open the Streamlit review app

The app runs locally and uses the same `.env` and loopback database port as
Docker Compose. Start the database and confirm a batch is published using
the setup and refresh steps above. Install the app dependencies once from
the repository root:

```sh
uv venv --python 3.14.10 .venv-review
uv pip install --python .venv-review/bin/python -r requirements-review.lock
```

Start the database and app for the review:

```sh
docker compose up -d --wait postgres
./review
```

Open [the local review app](http://127.0.0.1:8501). **Overview** shows the
published batch, encounter trend, and quality counts. **Live reports**
runs the four existing reporting queries, with filters and aggregate CSV
downloads. **Demand planner** compares historical weekday demand with
planned daily capacity. Try Cardiology outpatient in August 2026 to see
the [demonstrated planning example](docs/07-specialty-demand-planner.md).
**Benchmarks** compares the recorded cold and warm results
at both scales. **Architecture** shows the ERDs and decision records.

The app reads the reporting schema in read-only transactions. It caches
aggregate results by published batch and does not trigger a refresh.
Benchmarks and architecture can be opened while PostgreSQL is offline.

For strict Pylance checking, select `.venv-review/bin/python` as the VS Code
Python interpreter and install the pandas type stubs in that environment:

```sh
uv pip install --python .venv-review/bin/python pandas-stubs
```

## Refresh operations

The pilot cadence is one refresh per day after the complete extract arrives.
Before the leadership meeting, compare the expected batch ID with the latest
published record:

```sql
WITH current_batch AS (
    SELECT batch_id, snapshot_date, published_at, reporting_counts, quality_counts
    FROM reporting.refresh_batch
    ORDER BY refresh_number DESC
    LIMIT 1
)
SELECT batch_id, snapshot_date, published_at, quality_counts,
       (reporting_counts ->> 'encounters')::bigint = (SELECT count(*) FROM reporting.fact_encounter)
       AND (reporting_counts ->> 'billing')::bigint = (SELECT count(*) FROM reporting.fact_billing)
       AND (reporting_counts ->> 'pairs')::bigint = (
           SELECT count(*) FROM reporting.fact_encounter_diagnosis_procedure
       ) AS fact_counts_match
FROM current_batch;
```

The facts and success row commit together. If the previous batch is still
current and `fact_counts_match` is true, that batch is intact. A false
result indicates a discrepancy to investigate before serving reports.
Check the refresh error, fix the staging or manifest problem, and retry
with the variables from [the refresh example](#refresh-reporting-from-a-snapshot)
set to the intended delivery:

```sh
docker compose exec -T postgres sh -c \
  'psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB" "$@"' sh \
  -v "batch_id=$batch_id" -v "source_schema=$source_schema" \
  -v "snapshot_date=$snapshot_date" -v "expected_counts=$counts" -f - \
  < scripts/reporting/03_refresh_from_snapshot.sql
```

Run the verification query again and confirm that the intended batch is
current. If the delivery is late, tell reviewers which batch is available.
Streamlit displays the published batch ID and time. The live delivery
schedule and concurrent response time still need pilot verification.
[Refresh policy](docs/adr/ADR-003-refresh-reporting-from-complete-snapshots.md) · [Refresh measurements](docs/05-reporting-performance.md#cost-of-refresh)

## Verify the submission

Run the checks from the repository root:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests
python3 scripts/check_submission.py
```

The submission check validates local links, aggregate report fingerprints,
benchmark run counts and timings, and the Git paths that may contain local
data or credentials. The eight supplied CSVs and generated copies stay local.
Commit code, diagrams, documents, and the reviewed aggregate evidence.
Keep patient-level identifiers, row-level clinical data, and checksums of
raw extract files out of documentation and committed evidence. Use
`.env.example` as the settings template.
[Four verified report outputs](docs/evidence/report-answers/)

## Key files and directories

| Path | What it contains |
|---|---|
| [`lab_brief.md`](lab_brief.md) | The four reporting questions, constraints, and submission requirements. |
| [`setup-lab`](setup-lab), [`docker-compose.yml`](docker-compose.yml), and [`.env.example`](.env.example) | Ordered lab setup, the local PostgreSQL service, and the settings template. |
| [`provided_resources/`](provided_resources) | The supplied clinical schema and loader. Put the CSV files in the ignored `data/` subdirectory. |
| [`scripts/schema_audit.sql`](scripts/schema_audit.sql) and [`scripts/baseline/`](scripts/baseline) | The source data checks and the original four reporting queries. |
| [`scripts/reporting/`](scripts/reporting) | Reporting tables, refresh SQL, and the queries used by the reporting layer. |
| [`scripts/scale_up.py`](scripts/scale_up.py), [`scripts/benchmark_baseline.py`](scripts/benchmark_baseline.py), and [`scripts/check_reporting_slowdowns.py`](scripts/check_reporting_slowdowns.py) | Scale the input extract, benchmark the clinical baseline or reporting queries, and reproduce the follow-up on date and specialty statistics. |
| [`docs/`](docs), [`docs/adr/`](docs/adr), and [`docs/evidence/`](docs/evidence) | Numbered presentation documents, architecture decisions, and saved measurements and plans. |
| [`diagrams/`](diagrams) | Source and reporting ERD images and their editable DBML files. |
| [`review`](review), [`review_app.py`](review_app.py), and [`review_styles.css`](review_styles.css) | The Streamlit launcher, application, and dashboard styles. |
| [`requirements-review.lock`](requirements-review.lock), [`scripts/check_submission.py`](scripts/check_submission.py), and [`scripts/check_refresh_contract.py`](scripts/check_refresh_contract.py) | The pinned app environment, offline submission checks, and disposable database verification. |
| [`demand_planner.py`](demand_planner.py) and [`tests/`](tests) | Historical capacity calculations and the tests that check them. |

## Technical review order

1. [Source audit](docs/01-schema-audit-findings.md) and [clinical source ERD](diagrams/source-erd.png)
2. [Reporting definitions](docs/02-reporting-definitions.md)
3. [Clinical baseline performance](docs/03-baseline-performance.md)
4. [Reporting design and ERD](docs/adr/ADR-001-reporting-table-grains.md), [refresh policy](docs/adr/ADR-003-refresh-reporting-from-complete-snapshots.md), and [refresh verification](docs/04-reporting-refresh.md)
5. [Reporting layer performance](docs/05-reporting-performance.md)
6. [Storage assessment and NoSQL memo](docs/06-nosql-memo.md)
7. [Specialty Demand Planner](docs/07-specialty-demand-planner.md)
8. [One-page memo to Dr. Mensah](docs/08-memo-to-dr-mensah.md)

The source ERD's dashed lines show inferred joins. The source schema declares
primary keys and has no foreign keys. [Editable source DBML](diagrams/source_erd.dbml) · [Editable reporting DBML](diagrams/reporting_erd.dbml)

## Generate the benchmark extracts

Run these commands from the repository root with Python 3.13.x or 3.14.x. The
scaler uses the standard library. It expects the eight supplied CSVs in
`provided_resources/data/`, alongside the supplied `schema.sql` and `load.sql`.

```sh
python3 scripts/scale_up.py --output generated/scale-4
python3 scripts/scale_up.py --factor 12 --output generated/scale-12
```

The default factor is **4 total copies**, chosen to bring the 138,688-encounter
extract close to the brief's roughly 500,000-encounter system. The second
benchmark uses three times the default factor. Factors apply to row volumes
within the existing two-year window. They model a busier network, with the
same providers, departments, and specialties. On the supplied extract, both
output bundles together occupy about 940 MiB on disk.

| Table | Supplied | Default (4×) | Higher scale (12×) |
|---|---:|---:|---:|
| Patients | 40,520 | 162,080 | 486,240 |
| Encounters | 138,688 | 554,752 | 1,664,256 |
| Diagnoses | 255,612 | 1,022,448 | 3,067,344 |
| Procedures | 126,377 | 505,508 | 1,516,524 |
| Billing | 136,612 | 546,448 | 1,639,344 |
| Providers | 318 | 318 | 318 |
| Departments | 33 | 33 | 33 |
| Specialties | 12 | 12 | 12 |

Each output directory contains its own `schema.sql`, `load.sql`, and
`data/`. The scaler requires a new output path and leaves the input bundle
untouched. Use `--source PATH` to select a different input bundle of the same
shape. The suggested `generated/` directory is Git-ignored because the files
include patient records. Keep generated bundles local.

### What scaling preserves

- Each copied patient has an independent visit history with fresh IDs. Visits,
  diagnoses, procedures, and bills keep their original links within each copy.
  References that were missing or orphaned remain missing or orphaned.
- Dates, amounts, codes, and other non-key values are carried over. The
  pre-upgrade department gap, invalid date pairs, code variants, repeated
  diagnosis rows, and unusual billing amounts grow with the extract. The provider table is copied
  once, so scaling adds no duplicate provider identifiers.
- Scaling is deterministic. Factor 12 includes the same first four cohorts
  as factor 4. Repeated distributions preserve the audit cases and make a
  controlled benchmark possible. They cannot predict changes in patient mix,
  staffing, or seasonal patterns.

## Load a scaled bundle into a disposable database

After generating the bundles, run this example from the repository root.
Use `generated/scale-12` in place of `generated/scale-4` for the higher scale.
The supplied loader prints counts for all eight tables. Compare them with
the table above before running benchmarks.

```sh
bundle="$PWD/generated/scale-4"
container=healthtech-scale-4
docker run -d --rm --name "$container" --network none \
  -e POSTGRES_HOST_AUTH_METHOD=trust \
  --mount "type=bind,source=$bundle,target=/lab/extract,readonly" postgres:16

# Wait until PostgreSQL is accepting TCP connections inside the container.
# During initialization, the temporary server only accepts Unix sockets.
docker exec "$container" pg_isready -h 127.0.0.1 -U postgres

docker exec -w /lab/extract "$container" \
  psql -X -U postgres -d postgres -v ON_ERROR_STOP=1 \
  --single-transaction -f schema.sql -f load.sql
```

Run the readiness command again if it reports that the server is still
starting. PostgreSQL is accessible via `docker exec`. The container publishes
no port. The load script uses paths relative to its working directory, and
`schema.sql` recreates the `clinical` schema. Use the command only in the
disposable database. When finished, run `docker stop "$container"` to remove it.

## Run the clinical baseline reports

See the [scaled baseline measurements](docs/03-baseline-performance.md) for
execution times and saved PostgreSQL plans.

The SQL files in `scripts/baseline/` run directly against the clinical extract.
Once the disposable database is loaded, run from the repository root:

```sh
(
  set -e
  for query in scripts/baseline/*.sql; do
    printf '\n%s\n' "$query"
    docker exec -i "$container" psql -X -U postgres -d postgres \
      -v ON_ERROR_STOP=1 -f - < "$query"
  done
)
```

A blank month in the activity or billing output represents the corresponding
unknown-month group. The [diagnosis–procedure exclusions check](scripts/baseline/checks/diagnosis_procedure_exclusions.sql) reports input rows
excluded from the pair count. Run it separately from the ranked-pair query.
