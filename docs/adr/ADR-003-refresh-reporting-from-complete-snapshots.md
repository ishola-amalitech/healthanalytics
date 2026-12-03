# ADR-003 Refresh reporting from complete snapshots

- **Status** Accepted
- **Version** 1.0

## Decision

Rebuild the three reporting facts from each complete extract and retain
provider department history across extracts. A published batch records its
immutable ID, staging schema, source and reporting counts, validation
exceptions, observed follow-up cutoff, and when the refresh was ready to
publish. The initial lab source is the imported `clinical` fixture. A
delivered extract can use another schema with the same eight source tables
and column definitions. The manifest contains the expected row counts
from the delivered batch.

The refresh takes the same database snapshot of all eight inputs. It
serializes refreshes, validates the manifest before replacing the facts, and
checks encounter counts, bill counts and amounts, and pair counts before
committing. A failed transaction preserves the previous facts and successful
batch record. Replaying a published ID with the same metadata is a no-op.
If the extract contents change, the corrected extract must receive a new ID.
The manifest verifies row counts. Batch custody supplies the guarantee that
an ID identifies immutable contents.

The latest successful ledger entry identifies the current batch. When a
replacement commits, the earlier facts are superseded in the same
transaction. PostgreSQL reclaims old row versions through vacuum after
readers release them. Keep older ledger entries for provenance, including
the entries referenced by provider assignment history.
[Replacement verification](../04-reporting-refresh.md#failure-and-history-checks)

## What we precompute and how it is updated

The stored reporting values, their update rules, and the calculations
made when a report runs are documented in a separate decision.
[ADR-005 on precomputed reporting values](ADR-005-precompute-reporting-values.md)

## How provider observations are dated

A trusted snapshot date means that the source showed an assignment on that
day. Track an observed assignment from that date forward until a later
dated snapshot changes it. If a transfer occurs between two observations,
the later snapshot marks the reporting boundary. Its date is evidence of
the observation date, and the exact transfer date remains unknown.

A complete dated snapshot that omits a provider or has an unresolved
department closes the previous open assignment at the observation date.
Encounters before the first dated observation, or in an unknown period,
keep a null assignment link. The independently recorded encounter location
remains available. Store the batch IDs that opened and closed each observed
assignment. An undated snapshot can load facts before dated history begins.
Once dated batches start, require each new batch to have a strictly later
snapshot date. A successful batch can still be replayed by its ID.

## Alternatives and operating cost

An incremental refresh would write fewer rows, but it would need reliable
change tracking for source corrections and deletions, affected code pairs,
and earlier encounters whose readmission windows have matured. A full
refresh makes those cases easier to reconcile against the baseline. Its
cost is rebuilding all facts, generating write-ahead log traffic, and
leaving old row versions for PostgreSQL to reclaim after readers release
them. Measure that cost before changing the strategy.

For the pilot, the reporting operator runs a daily refresh after data
delivery and checks that the expected batch is published before the
leadership meeting. If delivery is late or a refresh fails, keep the
previous successful batch available and tell reviewers which batch and date
they are seeing. The ledger records the source date and publication time.
Use the refresh error output to correct the input before retrying. Confirm
the delivery window and ownership before scheduling the job.
[Refresh operations](../../README.md#refresh-operations)

[Reporting refresh SQL](../../scripts/reporting/03_refresh_from_snapshot.sql) · [Refresh verification and timings](../04-reporting-refresh.md)
