# Reporting refresh verification

The refresh ran in disposable PostgreSQL 16 databases on the supplied
extract and the 4× and 12× bundles. The persistent lab was also refreshed
from the supplied extract. Each reporting query's ordered CSV output
matched its corresponding baseline output byte for byte.

## Report answers from the supplied extract

A clean setup reproduced all four report outputs, as did rerunning setup.
A deliberately failed refresh preserved those outputs and the published
batch. The files below contain report aggregates and their verification
record. [Batch and output checksums](evidence/report-answers/manifest.json)

| Report | Export |
|---|---|
| Monthly specialty activity | [864 rows](evidence/report-answers/01_monthly_specialty_activity.csv) |
| Diagnosis–procedure combinations | [300 rows](evidence/report-answers/02_diagnosis_procedure_combinations.csv) |
| Thirty-day readmissions | [13 rows, including the network total](evidence/report-answers/03_thirty_day_readmissions.csv) |
| Monthly specialty revenue | [312 rows](evidence/report-answers/04_monthly_specialty_revenue.csv) |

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
| 4× | 554,752 | 546,448 | 940,504 | 74.054 s | 4 of 4 |
| 12× | 1,664,256 | 1,639,344 | 2,821,512 | 287.470 s | 4 of 4 |

## Report output checksums

Each checksum below matched for the baseline and reporting outputs. The
checksums include the CSV header and every output row.

| Scale | Report | SHA-256 |
|---|---|---|
| 4× | `01_monthly_specialty_activity` | `37b93ed373b75d3b01d3e0287f2c6c9ad968ae17f1aba37b37bc4eb8eba0a2ff` |
| 4× | `02_diagnosis_procedure_combinations` | `a0439789df3b41b9197822db00dd143bc833093b8bc4ff3e2139276b108f3225` |
| 4× | `03_thirty_day_readmissions` | `c5acec6201363d48311b50144099e66a66a4529ab64126e268ca5405d8ba6ffc` |
| 4× | `04_monthly_specialty_revenue` | `a9138c7a6ffbcf00a29f698d00a36132f1e4f529adc860af7554fc9e2f7f6134` |
| 12× | `01_monthly_specialty_activity` | `9eabadd9c415cb4aa91d2c73f0f69092a53fd55a64752b3a50a370cdd43456fc` |
| 12× | `02_diagnosis_procedure_combinations` | `3a3041435aaaa9cbfc33fc54dc2b4378a431bda94c3c3972d6710b737d0c390f` |
| 12× | `03_thirty_day_readmissions` | `0dff8f27c0b2292a45727bdb17227a5b2a860984db936eb327a3e2ce90dfdfd7` |
| 12× | `04_monthly_specialty_revenue` | `06a5cd80eaa536260747b4322dc0f9e09b23a374cf3b295184a7fe71290675c2` |

## Failure and history checks

- A manifest with incorrect counts stopped publication.
- Replaying a successful batch kept the reporting facts and ledger unchanged.
- A forced billing insert failure after encounter replacement began restored
  the previous facts and kept the previous successful batch.
- Three synthetic dated observations recorded one change and one unchanged
  assignment. The encounter before the first observation kept an unknown
  assignment, and the location of care remained independent.
- An older successful batch replay left the latest facts in place. A new
  batch with a stale observation date was rejected.

[Refresh policy](adr/ADR-003-refresh-reporting-from-complete-snapshots.md)
