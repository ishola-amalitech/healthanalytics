# ADR-005 Precompute reporting values

- **Status** Accepted
- **Version** 1.0

## Context

The clinical baseline rebuilds diagnosis–procedure combinations and searches
for return visits each time someone runs those reports. At 12× scale, these
were the two slowest reports, with warm medians of 8.64 seconds and 7.46
seconds respectively. We can do that work when a complete extract arrives
and store the results at the level of individual visits and bills.
[Baseline measurements](../03-baseline-performance.md)

## What we precompute and how it is updated

| Stored value | Where and at what grain | How it is updated |
|---|---|---|
| Readmission eligibility and return flags for days 1–30 and 0–30 | Encounter fact, one row per visit | Recalculate for every encounter on each refresh. Use the last admission date in the new extract as the observed follow-up cutoff. This picks up corrected records, new returns, and newly complete 30-day windows. |
| Normalized diagnosis–procedure combinations | Pair fact, one row per distinct pair per encounter | Normalize codes, deduplicate each side within the encounter, and rebuild the pairs from the new extract. |
| Resolved encounter links and specialty on bills | Encounter fact and billing fact, at their existing grains | Resolve links against the current batch. Copy the resolved encounter specialty onto each linked bill. An unmatched bill stays in the billing fact and appears under **Unattributed specialty**. |
| Month start | Date dimension, one row per calendar date | PostgreSQL derives the month start when a date row is written. The refresh inserts dates found in the batch that are new to the dimension. |

Each new complete batch rebuilds the fact rows. The refresh checks the
results before publishing them in a single transaction. A failure leaves
the previous batch available, and replaying a published batch ID skips
the rebuild. Provider department history follows its own dated update
rules. [Refresh policy](ADR-003-refresh-reporting-from-complete-snapshots.md) · [Provider history](ADR-004-provider-department-history.md) · [Refresh SQL](../../scripts/reporting/03_refresh_from_snapshot.sql)

## What the reports calculate

The four reports calculate their final totals when they run. Activity
counts distinct patients within each requested group. A patient who visited
in March and April would appear in both monthly patient counts, so adding
the monthly counts would overstate the number of people seen across both
months. Revenue sums the recorded amounts at billing grain. Readmissions
count eligible encounters and returns, then divide those counts to produce
the rate. The combinations report counts the stored pair rows by code pair.
[Reporting definitions](../02-reporting-definitions.md)

## Alternatives and consequences

- **Calculate everything when the report runs.** This keeps the load
  simpler, but every request repeats expensive code normalization, pairing,
  and return-visit searches.
- **Store only final monthly totals and rates.** This makes those fixed
  reports cheap to read. We would lose the detail needed to reconcile a
  visit or bill and to recalculate distinct counts or rates for other
  groups.
- **Store the reusable values at visit, bill, and pair grain.** This is the
  chosen approach. It adds refresh work and storage for the pair rows
  while preserving the detail needed to reconcile the reports.

All four reporting outputs matched the baseline at 4× and 12×. At 12×,
the warm median fell to 0.51 seconds for combinations and 1.13 seconds
for readmissions. The measured 4× replacement refresh took 112.5 seconds
through validation and commit. The refresh time covers replacing all
facts and includes the work of recalculating these values.
[Reporting benchmark and evidence](../05-reporting-performance.md)
