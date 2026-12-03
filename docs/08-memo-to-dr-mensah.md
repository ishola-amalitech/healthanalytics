# Memo to Dr. Efua Mensah

**To** Dr. Efua Mensah, Director of Clinical Informatics  
**Date** 3 December 2026  
**Subject** Leadership reporting pilot

**Recommendation.** Pilot the reporting dashboard for the next leadership
meeting. Assign an owner to publish a checked copy of the source data daily
and confirm that the dashboard is current before the meeting. Ask Clinical
Informatics to confirm the official readmission rules before using the
rate to estimate penalties.

## What we delivered

The dashboard answers four questions from a separate copy of the data:
how busy each specialty is, which diagnoses and procedures occur together,
how often patients return within 30 days, and what was billed and recorded
as paid. The reporting copy is designed to serve the last successful
update independently of the clinical system. If a new update fails its
checks, the previous figures remain available. [Refresh verification](04-reporting-refresh.md)

## What the tests showed

The four reports matched the answers calculated from the original data
at both test sizes. At the larger size, about 1.66 million visits, all four
reports took 2.23 seconds or less in typical repeat runs, within the proposed
three-second database target. The diagnosis and
procedure report went from 7.30 to 0.35 seconds, and readmissions from
5.08 to 0.62 seconds. At the smaller size, two reports ran slower than the
original queries, with both still under two seconds in repeat runs.
[Slowest 12× report and target](05-reporting-performance.md#activity-at-scale-12) · [Warm results](05-reporting-performance.md#warm-query-results)

- **Billing.** In the supplied extract, 311 bills had no matching visit. Together they recorded
  636,177.56 in charges and zero payments. Finance can see the amounts
  separately and investigate which specialty should receive credit.
- **Readmissions.** Of 132,249 visits with a full follow-up window in the
  supplied extract, 32,471 had a return on days 1–30 (24.55%). Including
  same-day visits added 1,267 cases, bringing the rate to 25.51%.
  The extract records dates without times, so the order of same-day
  events is uncertain.
- **Capacity planning.** Cardiology outpatient averaged 7.39 visits per
  day in August 2026, yet exceeded a scenario limit of eight visits on
  11 days. The planner shows those dates for scheduling review.

[Data findings](01-schema-audit-findings.md) · [Capacity planning example](07-specialty-demand-planner.md)

## What remains unverified

The extract could establish where care was recorded for about 59% of
visits. Historical provider department assignments remain unknown. Dated
rosters or future dated extracts can establish more history.

The tests used one report at a time in the lab. The pilot should check
response times with several users and confirm the daily delivery and
update process. [Provider history](adr/ADR-004-provider-department-history.md)
