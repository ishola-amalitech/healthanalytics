-- Apply once with psql --single-transaction and ON_ERROR_STOP.
-- A row in this ledger means the full refresh committed successfully.
CREATE TABLE reporting.refresh_batch (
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
    ADD COLUMN observed_in_batch_id text
        REFERENCES reporting.refresh_batch (batch_id) DEFERRABLE INITIALLY DEFERRED,
    ADD COLUMN closed_in_batch_id text
        REFERENCES reporting.refresh_batch (batch_id) DEFERRABLE INITIALLY DEFERRED;

-- PostgreSQL checks whether any bill still references a visit when that
-- visit is removed. Index the billing side so a full refresh does not scan
-- the billing table for every encounter it replaces. The pair table's
-- primary key already starts with encounter_id.
CREATE INDEX fact_billing_encounter_id_idx ON reporting.fact_billing (encounter_id);
