# ADR-003 Refresh reporting from complete snapshots

**Status** Accepted for the initial reporting load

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

## What is calculated during refresh

- Resolve dimension links using the current batch. Encounters and bills with
  missing references stay in their respective fact tables.
- Calculate readmission eligibility and both return flags for each index
  encounter. Use the last observed admission date as the follow-up cutoff.
  Each new full snapshot can capture revised encounters and newly completed
  eligibility windows.
- Normalize and deduplicate diagnosis and procedure codes and build the pair
  facts. Carry billing amounts and resolved encounter specialty at billing
  grain. [Pair design](ADR-002-diagnosis-procedure-pairs.md) · [Reporting definitions](../reporting_definitions.md)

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

Start with a proposed daily refresh after a complete extract arrives.
Confirm the delivery schedule and load time before setting an unattended
job. A missing or failed batch leaves the most recent successful data
available. The batch ledger supplies its source date and publication time.

[Reporting refresh SQL](../../scripts/reporting/03_refresh_from_snapshot.sql) · [Refresh verification and timings](../evidence/reporting_refresh.md)
