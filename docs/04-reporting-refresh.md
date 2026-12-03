# Reporting refresh verification

The refresh ran in disposable PostgreSQL 16 databases on the supplied
extract and the 4× and 12× bundles. Each reporting query's ordered CSV
output matched its corresponding baseline output byte for byte.

## Report answers from the supplied extract

A deliberately failed refresh preserved all four report outputs and the
published batch. A replay of the published batch kept its ledger entry
and outputs intact. The files below contain report aggregates and their
verification record. [Batch and output checksums](evidence/report-answers/manifest.json)

| Report | Export |
|---|---|
| Monthly specialty activity | [864 rows](evidence/report-answers/01_monthly_specialty_activity.csv) |
| Diagnosis–procedure combinations | [300 rows](evidence/report-answers/02_diagnosis_procedure_combinations.csv) |
| Thirty-day readmissions | [13 rows, including the network total](evidence/report-answers/03_thirty_day_readmissions.csv) |
| Monthly specialty revenue | [312 rows](evidence/report-answers/04_monthly_specialty_revenue.csv) |

## Quality counts and readmission reconciliation

| Check | Supplied batch `lab-extract-v1` | Scaled batch `scale-4-initial` |
|---|---:|---:|
| Encounters with unresolved patient | 95 | 380 |
| Bills with no matching encounter | 311 | 1,244 |
| Encounters with an unknown provider assignment | 138,688 of 138,688 | 554,752 of 554,752 |
| Eligible encounters with 30 days of observed follow-up | 132,249 | 528,996 |
| Returns on days 1–30 | 32,471 (24.55%) | 129,884 (24.55%) |
| Returns on days 0–30 | 33,738 (25.51%) | 134,952 (25.51%) |
| Additional cases when allowing same-day returns | 1,267 | 5,068 |

The scaler copies whole patient histories, so counts multiply by four
and the two rates stay the same. The additional cases amount to
0.96 percentage points on the shared denominator. Unresolved patients
stay in encounter totals and are excluded from distinct patient counts.
Their activity totals reconcile to the refresh ledger.
[Supplied batch](evidence/report-answers/manifest.json) · [4× initial batch](evidence/reporting/scale-4/initial_refresh.json)

The supplied extract is undated. It contains recorded care locations
for 81,254 visits and no trusted effective dates for provider assignments.
The refresh therefore leaves every historical assignment unknown in the
supplied and scaled batches. A staged synthetic fixture uses real date
boundaries and exercises the assignment join.
[Provider history decision](adr/ADR-004-provider-department-history.md#recoverability-and-confidence)

The independent clinical exclusions check and the refresh ledger both
counted zero blank diagnosis or procedure codes and zero unresolved
encounter links in those two source tables in the supplied extract.
Scaling preserves those links and codes. The exclusion audit counts
these two reasons. Duplicates and spelling variants are handled during
normalization and pairing. The synthetic fixture confirmed that a code
row with both exclusion reasons contributes once to the total.
[Clinical exclusions check](../scripts/baseline/checks/diagnosis_procedure_exclusions.sql) · [Synthetic dated evidence](evidence/report-answers/dated-fixture.json)

## Scaled initial loads

Wall time covers a single invocation of the refresh SQL through commit,
including validation and statistics updates. Each timed database started
with empty reporting facts. Times for generating the extract, importing
the source fixture, and applying DDL are outside this measurement.
Recurring replacement costs can include deleting the previous facts and
reclaiming old row versions. The baseline report timing protocol is
documented separately. [Baseline performance](03-baseline-performance.md)

| Scale | Encounters | Bills | Distinct pairs | Initial refresh wall time | Reports matched |
|---|---:|---:|---:|---:|---:|
| 4× | 554,752 | 546,448 | 940,504 | 79.804 s | 4 of 4 |
| 12× | 1,664,256 | 1,639,344 | 2,821,512 | 207.618 s | 4 of 4 |

## Report output checksums

Each checksum covers the aggregate CSV header and every output row.
Compare the clinical query and the reporting query at the same scale.
The files are expected to differ across scales. For example, 12× has
1,664,256 encounters compared with 554,752 at 4×, so report counts and
billing totals change even when ratios and the report grain stay the same.
[4× output checksums](evidence/reporting/scale-4/output_checksums.json) · [12× output checksums](evidence/reporting/scale-12/output_checksums.json)

## Failure and history checks

- A manifest with incorrect counts stopped publication.
- Replaying a successful batch kept the reporting facts and ledger unchanged.
- A forced billing insert failure after encounter replacement began restored
  the previous facts and kept the previous successful batch.
- Two synthetic dated observations verified a provider transfer. The
  visit before the first observation kept an unknown assignment, and the
  visit on the second observation date joined to the new assignment while
  keeping its original location of care.
  [Dated fixture evidence](evidence/report-answers/dated-fixture.json)
- An older successful batch replay left the latest facts in place. A new
  batch with a stale observation date was rejected.

The 4× replacement run used the same input under a new batch ID. Its
four report fingerprints stayed the same. The ledger retained both
successful entries and selected the replacement as current. Older fact
versions are reclaimed by vacuum once readers release them.
[Replacement verification](evidence/reporting/scale-4/replacement_verification.json)

Reproduce the report exports, quality checks, rollback, and dated
observations in a disposable PostgreSQL instance:

```sh
python3 scripts/check_refresh_contract.py --output /tmp/healthtech-refresh-repeat
```

[Refresh policy](adr/ADR-003-refresh-reporting-from-complete-snapshots.md)
