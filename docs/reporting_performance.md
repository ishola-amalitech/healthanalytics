# Reporting layer performance

The four reporting queries ran in disposable PostgreSQL 16 databases on
the same 4× and 12× extracts as the clinical baseline. The reporting tables
were populated before timing the queries. The persistent lab database was
outside the benchmark. [Clinical baseline](baseline_performance.md)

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
  explicitly analyzes the fact tables. Testing a refresh that also analyzes
  the date and specialty dimensions would help establish whether their
  statistics explain the plan choice.
  [4× revenue plan](evidence/reporting/scale-4/04_monthly_specialty_revenue.json) · [12× revenue plan](evidence/reporting/scale-12/04_monthly_specialty_revenue.json)

## Measurement method

At each scale, the runner restarted PostgreSQL before the first execution
of each query and then ran it five more times without restarting. The
first run had cold PostgreSQL shared buffers. The Docker host's filesystem
cache could still be warm. The warm results use the median of five
executions.

All timings use PostgreSQL server execution time from
`EXPLAIN (ANALYZE, BUFFERS, SETTINGS, TIMING OFF, SUMMARY ON, FORMAT JSON)`.
Planning time, buffer counts, and result row counts are in the raw evidence.
The measurements represent one query at a time on the lab host. The brief
does not specify a numeric meeting response-time target.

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
