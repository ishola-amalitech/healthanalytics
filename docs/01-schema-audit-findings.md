# HealthTech extract audit

The supplied extract contains 138,688 encounters and 40,520 patients, with
admissions from 1 September 2024 through 31 August 2026. All counts below
come from [the PostgreSQL audit](../scripts/schema_audit.sql). The findings
describe this extract. Affected groups can overlap.

| Priority | Finding and evidence | Reporting impact |
|---|---|---|
| 1 | **Readmission eligibility.** 180 encounters have a discharge before admission, 565 have no discharge, and 95 have an unmatched patient ID. Excluding unusable dates or patient links leaves 137,848 eligible index encounters. Of these, 5,599 have fewer than 30 days of observed follow-up. | With days 1–30, the observed rate is 33,179 / 137,848 (24.07%) using all eligible windows and 32,471 / 132,249 (24.55%) using complete windows. Including same-day visits raises the complete-window result to 33,738 / 132,249 (25.51%). Dates alone cannot establish whether a same-day visit occurred after discharge or distinguish a transfer from a return. The extract end date is a proxy for observation coverage. This scenario uses all visit types. |
| 1 | **Billing attribution and join multiplication.** 311 of 136,612 bills have unmatched encounter IDs, representing 636,177.56 in recorded charges and zero in recorded payments. Joining linked bills to both diagnosis and procedure detail before summing repeats 90,764 of 136,301 bills. | Orphan bills lack a defensible specialty. In the tested detail-join scenario, recorded charges would increase by 389,481,265.87 through repeated rows. Aggregate billing at its own grain and reconcile unmatched totals separately. |
| 2 | **Historical provider department.** 57,434 encounters (41.41%) have no recorded department. All are dated September 2024 through June 2025. Every encounter from July 2025 onward has a matched department, yielding 81,254 encounter locations. All 318 providers have some location evidence, and 29 appear in multiple observed departments. | The extract supports high-confidence encounter location for 58.59% of encounters. It establishes zero effective-dated historical provider assignments independently. Encounter locations and current assignments are clues for investigation, so keep earlier assignment periods unknown unless corroborated. |
| 2 | **Encounter attribution.** 95 encounters have unmatched patient IDs and 240 have unmatched provider IDs. All encounter specialties resolve. Among the 138,448 visits with a known provider, 1,397 have an encounter specialty different from that provider's current specialty. | Inner patient and specialty joins lose 95 encounters. An inner provider join excludes 240. Preserve encounter counts, disclose exclusions from distinct-patient counts, and preserve the encounter's recorded specialty unless evidence supports a correction. A specialty mismatch may reflect care delivered across specialties or a change in assignment. |
| 2 | **Repeated and competing diagnoses.** At trim-and-case normalization, there are 2,100 repeated encounter-code groups involving 4,200 diagnosis rows across 2,089 encounters. There are 1,515 encounters with multiple primary diagnoses and 2,806 with no diagnosis rows. | For the 84,536 encounters with both kinds of code, a raw join yields 237,018 rows versus 235,126 occurrences when each trim-and-case-normalized diagnosis–procedure pair counts once per encounter. This measures report inflation under that counting rule. Repeated clinical events may be legitimate. |
| 2 | **ICD-10 punctuation variants.** 15,114 of 255,612 diagnosis rows across 14,445 encounters use one of 17 dotless spellings with a matching dotted code and description in the extract. | These spellings split frequencies across labels. Removing diagnosis dots changed the grouping labels and left the number of distinct pair occurrences per encounter unchanged in this extract. Keep the raw code and validate any mapping against the source coding standard before deploying it. |
| 3 | **Billing values that need review.** 141 bills have negative charges, 577 have payments above their charges, and 419 matched encounters have multiple billing rows involving 838 bills. | Credits, adjustments, and separate bills may be valid. Confirm payment and charge semantics before filtering rows or defining a revenue measure. |
| 3 | **Patient demographics.** 1,645 patient records show a birth date after registration. Sex is missing in 3,372 records, and recorded values include lowercase, spelled-out, and numeric codes. | Profile these fields before demographic segmentation. Numeric codes require a source mapping. The four required reports can avoid using sex and birth date. |

All encounter visit types match the three documented categories, and every
encounter has an admission date. The checked diagnosis and procedure links
resolve, including procedure-to-provider links. All bills have a billing date
and populated charge and payment amounts. These checks remain in the audit
so subsequent runs can detect changes.

## Reproduce

Load the extract into a fresh disposable PostgreSQL 16 instance. Run from
this repository's root using a connection string for that instance:

```sh
psql -X "$AUDIT_DATABASE_URL" -f scripts/schema_audit.sql
```

The audit runs in one read-only snapshot and prints aggregate results. The
priority table weighs the effect on leadership decisions and the strength of
the evidence. The controlled benchmark for missing reporting indexes and the
performance comparison at both required sizes are separate from this audit.
The project now includes a scaler and measured results at 4× and 12×.
The program's shared measurement template was unavailable, so the evidence
uses a local timing CSV with the required measurements.
[Clinical baseline measurements](03-baseline-performance.md)
