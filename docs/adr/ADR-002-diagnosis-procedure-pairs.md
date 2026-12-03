# ADR-002 Diagnosis and procedure pairs

- **Status** Accepted
- **Version** 1.0

## Context

Leadership wants to know which diagnoses and procedures are commonly
recorded on the same visit. One encounter can have several diagnosis rows
and several procedure rows, including repeated codes. Both source tables
link to the encounter. The extract gives us enough information to identify
codes recorded together on a visit, but it cannot establish which diagnosis
prompted a procedure. [Reporting definitions](../02-reporting-definitions.md) · [Extract audit](../01-schema-audit-findings.md)

## Decision

The table, key, and refresh logic are implemented and verified.

Use `reporting.fact_encounter_diagnosis_procedure` as an association fact
with **one row per encounter, normalized diagnosis code, and normalized
procedure code**. Its primary key is all three fields together. Each row
references a valid reporting encounter, diagnosis code, and procedure code.
The pair count is the number of encounters containing that pair.
[ADR-001 on reporting grains](ADR-001-reporting-table-grains.md) · [Reporting DDL](../../scripts/reporting/01_create_schema.sql)

Build the pair rows during refresh from the staged extract:

1. **Normalize the codes.** Trim surrounding whitespace and uppercase the
   diagnosis and procedure codes. Map a dotless ICD-10 spelling to a dotted
   code when the extract contains exactly one matching dotted spelling with
   the same nonblank, trimmed description. Keep unresolved spellings
   distinct and keep the raw source records available for review.
2. **Deduplicate each side by encounter and normalized code.** Include
   primary and secondary diagnoses. Count blank codes and unresolved
   encounter links as exclusions. A row with both issues counts once in
   the total excluded rows.
3. **Pair the remaining codes within each encounter.** Combine each distinct
   diagnosis with each distinct procedure from that same encounter.
   Encounters with codes on only one side contribute zero pairs. Rank pairs
   by encounter count across the network.

For example, a visit with diagnoses **A, A, B** and procedures **X, Y**
produces **A–X, A–Y, B–X, and B–Y**. A second visit with A and X contributes
another A–X row, so A–X has a count of two. The first visit still counts
once in the encounter fact. [Baseline pair query](../../scripts/baseline/02_diagnosis_procedure_combinations.sql) · [Exclusion counts](../../scripts/baseline/checks/diagnosis_procedure_exclusions.sql)

## Alternatives considered

- **Keep separate encounter–diagnosis and encounter–procedure bridges and
  form the pairs at query time.** This stores fewer rows and suits reports
  that primarily use diagnoses or procedures independently. The combination
  report would still have to join and deduplicate the two sides on demand.
  At 12×, the baseline pair report had an 8.64-second warm median. Storing
  the pairs moves that work into refresh. Measure the resulting query and
  refresh costs before judging the benefit.
- **Keep only network-wide totals per pair.** This would make the ranking
  cheap to read. It would also lose the encounter link needed to reconcile
  the totals or filter combinations by encounter attributes later.

[Baseline performance](../03-baseline-performance.md)

## Consequences and validation

- Pair volume grows with the number of distinct codes on each encounter.
  A visit with three diagnoses and four procedures yields twelve pair rows.
  Track the number of stored pairs and how long it takes to refresh them.
- Count and sum each fact at its own grain. For a visit count filtered by
  one or more pairs, use the pair table to test whether a visit qualifies,
  then count the visit once. For revenue, aggregate billing rows separately
  so several pairs on one visit cannot repeat a bill amount.
- Verify that repeated or mapped-equivalent codes on one visit produce
  one row per pair, that the same pair can occur on two different visits,
  and that blank codes and orphaned links are excluded with counts.
- Compare every pair's encounter count and the exclusion counts with
  the baseline at 4× and 12×. Run the refresh twice against the same extract
  and verify that it produces the same pair keys and counts.
