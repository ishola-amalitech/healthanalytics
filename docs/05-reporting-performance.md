# Reporting layer performance

The four reporting queries ran in disposable PostgreSQL 16 databases on
the same 4× and 12× extracts as the clinical baseline. The reporting tables
were populated before timing the queries on 2 December 2026. The benchmark
used PostgreSQL 16.16 on Docker Desktop, which reported eight CPUs and
15.5 GiB RAM.
Timings depend on the host, cache state, and workload.
[Clinical baseline](03-baseline-performance.md) · [Recorded environment](evidence/reporting/environment.json)

## Warm query results

Times are server execution seconds. Speedup is clinical baseline time
divided by reporting time. A value below 1.00× means the reporting
query took longer.

| Report | 4× baseline | 4× reporting | 4× speedup | 12× baseline | 12× reporting | 12× speedup |
|---|---:|---:|---:|---:|---:|---:|
| Monthly specialty activity | 1.199 | 1.786 | 0.67× | 3.676 | 2.476 | 1.48× |
| Diagnosis–procedure combinations | 3.223 | 0.170 | 18.96× | 8.644 | 0.507 | 17.04× |
| Thirty-day readmissions | 2.620 | 0.323 | 8.10× | 7.462 | 1.134 | 6.58× |
| Monthly specialty revenue | 0.412 | 0.910 | 0.45× | 1.585 | 1.262 | 1.26× |

## PostgreSQL-cold results

| Report | 4× baseline | 4× reporting | 12× baseline | 12× reporting |
|---|---:|---:|---:|---:|
| Monthly specialty activity | 1.225 | 2.129 | 4.182 | 2.661 |
| Diagnosis–procedure combinations | 3.531 | 0.175 | 9.144 | 0.456 |
| Thirty-day readmissions | 2.465 | 0.348 | 7.419 | 1.131 |
| Monthly specialty revenue | 0.392 | 0.918 | 1.603 | 1.556 |

## Cost of refresh

| Scale | Initial refresh | Replacement refresh |
|---|---:|---:|
| 4× | 102.309 s | 112.505 s |
| 12× | 234.819 s | — |

These are individual wall-clock measurements. The replacement sample
covers the 4× scale, where both the initial and replacement runs used
the same source rows.

## What changed in the plans

- **Diagnosis–procedure combinations and readmissions got the biggest
  gains.** At 12×, the pair report groups already normalized, deduplicated
  pair rows. The readmission report counts stored eligibility and return
  flags. The median plans for both queries showed zero temporary block
  writes. The baseline plans wrote about 148 MiB for pairs and 285 MiB
  for readmissions.
  [Pair plan](evidence/reporting/scale-12/02_diagnosis_procedure_combinations.json) · [Readmission plan](evidence/reporting/scale-12/03_thirty_day_readmissions.json)
- **Monthly activity still sorts encounters to count distinct patients.**
  Its reporting plan at 4× uses a serial external sort, while the clinical
  baseline sorts in parallel. At 12× the reporting sort is parallel and
  still writes about 77 MiB of temporary blocks.
  [4× activity plan](evidence/reporting/scale-4/01_monthly_specialty_activity.json) · [12× activity plan](evidence/reporting/scale-12/01_monthly_specialty_activity.json)
- **Revenue had mixed results.** At 4×, the reporting plan sorts all bills
  to aggregate them and it spills to disk. The plan estimated 254,000
  groups and returned 312. The clinical plan used partial hash aggregates.
  At 12×, reporting was faster even with a disk-backed sort. The refresh
  explicitly analyzes the fact tables. The follow-up below tests the
  additional effect of analyzing the date and specialty dimensions.
  [4× revenue plan](evidence/reporting/scale-4/04_monthly_specialty_revenue.json) · [12× revenue plan](evidence/reporting/scale-12/04_monthly_specialty_revenue.json)

## Follow-up on the two 4× slowdowns

A fresh disposable 4× reporting database ran both reports before and
after `ANALYZE reporting.dim_date, reporting.dim_specialty`. Automatic
statistics collection was disabled for those two dimensions in this test
so the control started with no dimension statistics. Each condition used
one PostgreSQL-cold run and five warm runs. Both reports returned the same
output as the clinical baseline before and after the change.

| Report | Before cold | Before warm median | After cold | After warm median |
|---|---:|---:|---:|---:|
| Monthly specialty activity | 2.250 | 2.212 | 1.673 | 1.703 |
| Monthly specialty revenue | 1.079 | 0.891 | 0.364 | 0.315 |

Times are server execution seconds. The test isolates a statistics change
in the same database. Host filesystem caching and timing variation still
apply.

- **Revenue improved.** The estimated output fell from 254,000 groups to
  300, close to the actual 312. PostgreSQL switched from a serial disk sort
  of the input to partial hash aggregation, eliminating temporary block
  writes in the median run. The warm median fell by about 65%, from 891 ms
  to 315 ms.
  [Before plan](evidence/reporting/scale-4/dimension-stats/before/04_monthly_specialty_revenue.json) · [After plan](evidence/reporting/scale-4/dimension-stats/after/04_monthly_specialty_revenue.json)
- **Activity still has a disk sort.** Its estimate improved from 554,752
  groups to 900, close to the actual 864. Both median plans still sorted
  encounter rows serially and wrote 3,275 temporary blocks. The warm median
  fell from 2.212 s to 1.703 s in this run. The after median remains above
  the original clinical baseline of 1.199 s, and the test does not
  establish that statistics fixed the activity slowdown.
  [Before plan](evidence/reporting/scale-4/dimension-stats/before/01_monthly_specialty_activity.json) · [After plan](evidence/reporting/scale-4/dimension-stats/after/01_monthly_specialty_activity.json)

Reproduce from the repository root:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 scripts/check_reporting_slowdowns.py --output /tmp/healthtech-dimension-stats-repeat
```

[Dimension statistics and execution plans](evidence/reporting/scale-4/dimension-stats/)

## Measurement method

At each scale, the runner restarted PostgreSQL before the first execution
of each query and then ran it five more times without restarting. The
first run had cold PostgreSQL shared buffers. The Docker host's filesystem
cache could still be warm. The warm results use the median of five
executions.

All timings use PostgreSQL server execution time from
`EXPLAIN (ANALYZE, BUFFERS, SETTINGS, TIMING OFF, SUMMARY ON, FORMAT JSON)`.
Planning time, buffer counts, and result row counts are in the raw evidence.
The brief asks for meeting-time usability and gives no numeric target.
Use **3 seconds of database execution per report** as a provisional pilot
budget. The largest observed median at 12× was 2.476 seconds. The slowest
measured first execution after a PostgreSQL restart was 2.661 seconds at
12×, which leaves 0.339 seconds against the proposed database budget. These
measurements cover one query at a time. Confirm the budget and measure
the full browser response with concurrent reviewers during the pilot.

At each scale we compared each reporting result to the corresponding
baseline result after timing. The 4× replacement test used a new batch ID
with the same source rows so we could measure replacing existing facts.
Its wall time includes validation and commit. The initial-load measurement
starts with empty reporting facts. Both exclude source CSV import and DDL.

## Reproduce the benchmark

Run from the repository root with Docker and Python 3.13 or later. Use a new
output directory for each run.

```sh
python3 scripts/benchmark_baseline.py --layer reporting --output /tmp/healthtech-reporting-repeat
```

- [Reporting timings and buffer counts](evidence/reporting/timings.csv)
- [Host, PostgreSQL image, and input checksums](evidence/reporting/environment.json)
- [4× plans, refresh timings, and report checksums](evidence/reporting/scale-4/)
- [12× plans, refresh timing, and report checksums](evidence/reporting/scale-12/)
