-- Apply before refreshing reporting. Safe to reapply on an existing lab.
-- PostgreSQL checks whether any bill still references each visit being
-- replaced. Index the billing side for those checks. The pair table's
-- primary key already starts with encounter_id.
CREATE INDEX IF NOT EXISTS fact_billing_encounter_id_idx
    ON reporting.fact_billing (encounter_id);
