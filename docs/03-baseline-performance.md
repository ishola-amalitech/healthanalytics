# Clinical baseline performance

The [four baseline queries](../scripts/baseline/) ran against the supplied
clinical schema on disposable PostgreSQL 16 databases. Both datasets came
from the same extract and used the approved [reporting definitions](02-reporting-definitions.md).

## Results

Times are server execution seconds. The multiplier compares the 12× warm
median with the 4× warm median.

| Clinical report | 4× cold | 4× warm median | 12× cold | 12× warm median | Warm multiplier |
|---|---:|---:|---:|---:|---:|
| Monthly specialty activity | 1.013 | 1.151 | 3.397 | 3.315 | 2.88× |
| Diagnosis–procedure combinations | 3.352 | 3.378 | 7.389 | 7.303 | 2.16× |
| Thirty-day readmissions | 2.596 | 2.381 | 5.132 | 5.079 | 2.13× |
| Monthly specialty revenue | 0.553 | 0.368 | 1.347 | 1.350 | 3.67× |

### What the plans show

- **Diagnosis–procedure combinations was the slowest report at both scales.**
  At 12×, scans and disk-backed sorts deduplicated diagnoses and procedures
  by encounter and code. The join produced 2.82 million encounter-level
  pairs before aggregation returned 300 ranked pairs.
  [12× plan](evidence/baseline/scale-12/02_diagnosis_procedure_combinations.json)
- **The readmission query did substantial work to find return visits.**
  Its 12× median plan compared encounters for the same patient and rejected
  13.08 million candidate rows at the self-join filter. Its joins and sorts
  accounted for about 412 MiB of temporary block writes before the query
  returned 12 specialty rows and a network total.
  [12× plan](evidence/baseline/scale-12/03_thirty_day_readmissions.json)
- **Monthly activity sorted encounter detail before counting patients.**
  At 12×, the parallel sorts wrote about 94 MiB of temporary blocks before
  the grouped distinct patient counts were returned.
  [12× plan](evidence/baseline/scale-12/01_monthly_specialty_activity.json)
- **Monthly revenue remained the quickest report.** Its 12× median plan
  scanned bills and encounters in parallel and used a 16-batch hash for
  the encounter join before aggregating by month and specialty.
  [12× plan](evidence/baseline/scale-12/04_monthly_specialty_revenue.json)

## Measurement method

- Load fresh 4× and 12× bundles with the supplied PostgreSQL schema and loader.
  The 4× dataset contains 554,752 encounters and the 12× dataset contains
  1,664,256. The loader ran `ANALYZE` before measurement.
- Restart PostgreSQL before each query's first execution to clear shared
  buffers. The cold column measures a **PostgreSQL-cold** run. The Docker
  host's filesystem cache could still serve blocks.
- Run the same query five more times without a restart and take the median.
  The evidence records every run, including its output row count and buffer
  activity. The diagnosis–procedure exclusions check is a separate audit
  query, so the timed statement is the ranked-pair report.
- Record server execution time from
  `EXPLAIN (ANALYZE, BUFFERS, SETTINGS, TIMING OFF, SUMMARY ON, FORMAT JSON)`.
  Planning time is recorded separately. These are instrumented queries on
  a local database with one report running at a time. A meeting response-time
  budget would also need to account for result delivery, rendering, and
  concurrent use. The brief specifies meeting usability without a numeric
  latency target.
- Use PostgreSQL 16.16 with image defaults for both scales, including
  128 MiB shared buffers and 4 MiB work memory. Docker reported 8 CPUs
  and 15.5 GiB of memory, with no separate limits on the benchmark
  containers. The program's shared measurement template was unavailable.
  The evidence uses a local CSV with the requested cold and warm measurements.

## Evidence and reproduction

The baseline evidence was refreshed on 3 December 2026. The environment
file records SQL and scaler checksums and host settings. The evidence
records the loaded row counts at each scale. Raw extract fingerprints
stay outside the submission.

- [Per-run timings and buffer counts](evidence/baseline/timings.csv)
- [Image, Docker host, and input checksums](evidence/baseline/environment.json)
- [4× plans, database settings, and loaded row counts](evidence/baseline/scale-4/)
- [12× plans, database settings, and loaded row counts](evidence/baseline/scale-12/)

Each query plan file holds six executions in order, starting with the
PostgreSQL-cold run. To repeat the benchmark from the repository root with
Docker and Python 3.13.x or 3.14.x, pick a new evidence directory:

```sh
python3 scripts/benchmark_baseline.py --output /tmp/healthtech-baseline-repeat
```
