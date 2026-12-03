# ADR-001 Reporting table grains

- **Status** Accepted
- **Version** 1.0

## Context

Leadership needs four reports about specialty activity, common diagnosis and
procedure combinations, readmissions, and revenue. The clinical extract records
these at different levels of detail. An encounter can have several bills,
diagnoses, and procedures. Monthly activity uses admission dates, while monthly
revenue uses billing dates. [Reporting definitions](../02-reporting-definitions.md)

## Decision

Use a PostgreSQL dimensional model centered on encounters. Declare each grain
before defining columns, keys, or load logic.

| Reporting fact | Grain | How to identify one row |
|---|---|---|
| Encounter | Each row represents one encounter recorded in the clinical extract. | Encounter ID |
| Billing | Each row represents one billing record in the clinical extract. | Billing ID |
| Encounter diagnosis–procedure pair | Each row represents one distinct normalized diagnosis code and procedure code recorded together on one encounter. | Encounter ID, normalized diagnosis code, and normalized procedure code together |

The encounter fact supports visit counts, distinct patient counts, and
readmission rates. A readmission outcome belongs to the index encounter.
Keep visits with unresolved patient or provider links in the encounter fact
and apply the approved eligibility rules in the reports.

The billing fact keeps the recorded paid and charge amounts at billing-row
grain. Preserve unmatched bills and group them as unattributed when the
encounter or its specialty cannot be resolved.

The diagnosis–procedure pair table is an association fact. The row records
that the pair occurred, so the report can count occurrences without a
separate numeric measure. A pair can occur on many encounters. Several
different pairs can occur on a single encounter.

Share dimensions across facts where their meaning is consistent. For
example, both activity and billing use recorded encounter specialty, while
their date roles are admission date and billing date, respectively.

## Alternatives considered

- **One flattened row per visit, bill, diagnosis, and procedure combination.**
  This would expose all details in one table. A visit with one bill, two
  diagnoses, and three procedures would produce six rows and repeat the bill
  amount six times. Every report would need to account for that multiplication.
- **Monthly aggregate tables as the only reporting facts.** These would make
  the current monthly reports cheap to read but lose the encounter and billing
  detail needed to reconcile totals, recompute distinct-patient counts across
  groups, and evaluate readmission eligibility. Monthly summaries can be
  considered separately once the detailed facts are in place.

## Consequences and validation

- Load and reconcile each fact at its declared grain. Match encounter and
  billing counts to the source extract and pair counts to the normalized
  baseline query. A repeated diagnosis or procedure code on the same
  encounter must leave the pair count unchanged.
- Aggregate each fact at the desired reporting level before comparing
  measures across facts. For example, sum paid amounts from billing before
  combining them with encounter activity.
- See [pair handling](ADR-002-diagnosis-procedure-pairs.md),
  [refresh](ADR-003-refresh-reporting-from-complete-snapshots.md),
  [provider department history](ADR-004-provider-department-history.md),
  and [precomputation](ADR-005-precompute-reporting-values.md) for the
  decisions that build on these grains.

## Reporting ERD

The screenshot shows the core fact tables and dimensions. The editable
DBML also includes the refresh ledger, provider-history provenance links,
and the billing index added for replacement loads.
[Editable DBML](../../diagrams/reporting_erd.dbml) · [Refresh policy](ADR-003-refresh-reporting-from-complete-snapshots.md)

![HealthTech reporting ERD showing encounter, billing, and diagnosis–procedure pair facts and their related dimensions](../../diagrams/reporting-erd.png)
