# ADR-004 Provider department history

**Status** Accepted for the current reporting layer

## Context

The lab asks which department a provider was assigned to at the time of a
visit. The source provider table stores one current department per provider
without a dated assignment history. The encounter's department describes
where care was recorded. A provider can deliver care in another department
without changing their official assignment. [Lab brief](../../lab_brief.md) · [Extract audit](../01-schema-audit-findings.md)

## Decision

Store encounter location and provider assignment separately. Keep a history
row for each dated provider assignment observation that begins a new period.
Each row records the provider, department, inclusive start date, exclusive
end date, and the batch IDs that opened and closed the period. An encounter
links to the assignment for that provider whose period contains its
admission date. When no period covers the date, keep the assignment unknown.

| What arrives in a complete snapshot | What the refresh does |
|---|---|
| First trusted dated observation with a valid department | Opens a period on the snapshot's observation date. Earlier assignments stay unknown. |
| Same provider and department on a later dated snapshot | Leaves the current period open. |
| Different valid department on a later dated snapshot | Closes the previous period on the new observation date and opens the new period on that date. |
| Provider absent or department unresolved in a later complete, dated snapshot | Closes the previous period and leaves an unknown period until a valid dated observation arrives. |
| Undated extract before dated history begins | Loads reporting facts and provider identities. Assignment history stays empty. |

For example, suppose a February 1 snapshot shows a provider assigned to
Cardiology and a March 1 snapshot shows Internal Medicine. Reporting uses
Cardiology from February 1 through the end of February and Internal
Medicine from March 1. March 1 is the date we observed the change. The
actual transfer could have occurred between snapshots. A January encounter
can still show who saw the patient and where care occurred if those fields
are known.

PostgreSQL rejects overlapping periods for the same provider. The encounter
foreign key also checks that an assignment belongs to the provider on that
visit. The refresh matches the admission date to the period and keeps the
location field independent. [Reporting DDL](../../scripts/reporting/01_create_schema.sql) · [Refresh policy](ADR-003-refresh-reporting-from-complete-snapshots.md)

## Recoverability and confidence

| Evidence in the supplied extract | What we can recover | Confidence |
|---|---|---|
| 81,254 of 138,688 encounters (58.59%) have a department ID that matches the department table. All are from July 2025 through August 2026. | The recorded location of care for those visits. | High for the location recorded in the extract. Official provider assignment at the time remains unverified. |
| 57,434 encounters (41.41%) have no department recorded. All are from September 2024 through June 2025. | No encounter location from the supplied extract for those visits. | Unknown location. |
| All 318 providers have a current department that matches the department table. The provider extract has no trusted assignment observation date. | The department shown on each provider's extract record. | High for the value present in the file. The date when the assignment applied is unknown. |
| The supplied extract contains no effective-dated assignments or trusted dates for the current assignments. | **Zero historical provider assignments independently established.** The first local load linked **0 of 138,688 encounters** to assignment history. | Historical assignment unknown for every encounter in this batch. |

The recovery check compared encounter department IDs with the department
table, checked coverage by admission month, and grouped valid locations by
provider. Of the 318 providers with recorded encounter locations, 29 appear
in more than one department. Among the 81,106 encounters with a known
provider and valid recorded location, 3,649 have a location different from
that provider's current department in the extract. These are useful leads
for review. They establish neither a transfer nor the date of one.

Future trusted snapshots give direct evidence for the provider's assignment
on the observation date. Using that value between snapshots is a
last-observed estimate, with lower confidence about the exact timing of
changes. A dated roster or transfer record could support additional
historical periods after reconciliation. The last encounter date is the
readmission follow-up cutoff and gives no date for the provider snapshot.
[Extract audit](../01-schema-audit-findings.md)

## Alternatives and validation

Using the provider's current department for earlier visits would give
complete-looking history and could retroactively move visits after each
transfer. Inferring assignments from the most frequently recorded
encounter location would give some providers a plausible department, but
cross-department care and the ten-month location gap make that method
unreliable for official assignment history.

The disposable refresh tests verified a dated department change, an
unchanged later observation, and an encounter before the first observation
that kept its assignment unknown. They also confirmed that an older batch
replay left the latest history in place. The four baseline reports continue
to use their approved definitions, including encounter specialty for
activity and readmissions. [Refresh verification](../04-reporting-refresh.md) · [Reporting definitions](../02-reporting-definitions.md)
