-- Apply with psql --single-transaction and ON_ERROR_STOP. Safe to reapply.
-- A row in this ledger means the full refresh committed successfully.
CREATE TABLE IF NOT EXISTS reporting.refresh_batch (
    refresh_number bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
    batch_id text PRIMARY KEY CHECK (btrim(batch_id) <> ''),
    source_schema text NOT NULL,
    snapshot_date date,
    readmission_cutoff date,
    source_counts jsonb NOT NULL,
    reporting_counts jsonb NOT NULL,
    quality_counts jsonb NOT NULL,
    published_at timestamptz NOT NULL
);

-- Keep the provenance of each observed assignment. References are deferred
-- because the success record is written after reconciliation in the same
-- transaction. Existing or independently sourced history can leave them NULL.
ALTER TABLE reporting.dim_provider_department_assignment
    ADD COLUMN IF NOT EXISTS observed_in_batch_id text
        REFERENCES reporting.refresh_batch (batch_id) DEFERRABLE INITIALLY DEFERRED,
    ADD COLUMN IF NOT EXISTS closed_in_batch_id text
        REFERENCES reporting.refresh_batch (batch_id) DEFERRABLE INITIALLY DEFERRED;
