-- Run as a fresh psql process without --single-transaction. This script
-- takes the refresh lock before opening its repeatable-read transaction.
\set ON_ERROR_STOP on
\if :{?source_schema}
\else
    \set source_schema clinical
\endif
\if :{?snapshot_date}
\else
    \set snapshot_date ''
\endif
\if :{?batch_id}
\else
    DO $$BEGIN RAISE EXCEPTION 'Pass -v batch_id=<immutable batch identifier>'; END$$;
\endif
\if :{?expected_counts}
\else
    DO $$BEGIN RAISE EXCEPTION 'Pass -v expected_counts=<eight-table JSON manifest>'; END$$;
\endif

-- A session lock makes the next refresh wait before taking its snapshot.
-- psql exits on error, releasing the lock even when the transaction fails.
SELECT pg_advisory_lock(hashtextextended('healthanalytics.reporting.refresh', 0));
BEGIN ISOLATION LEVEL REPEATABLE READ;
SET LOCAL search_path TO pg_catalog, pg_temp;

CREATE TEMP TABLE refresh_input ON COMMIT DROP AS
SELECT btrim(:'batch_id') AS batch_id, :'source_schema'::text AS source_schema,
       nullif(:'snapshot_date', '')::date AS snapshot_date, :'expected_counts'::jsonb AS expected_counts;

DO $validate$
DECLARE
    input refresh_input%ROWTYPE;
    previous reporting.refresh_batch%ROWTYPE;
    latest_dated_snapshot date;
BEGIN
    SELECT * INTO STRICT input FROM refresh_input;
    IF input.batch_id = '' THEN
        RAISE EXCEPTION 'Batch ID cannot be blank';
    END IF;
    SELECT * INTO previous FROM reporting.refresh_batch WHERE batch_id = input.batch_id;
    IF FOUND THEN
        IF (previous.source_schema, previous.snapshot_date, previous.source_counts)
           IS DISTINCT FROM (input.source_schema, input.snapshot_date, input.expected_counts)
        THEN
            RAISE EXCEPTION 'Batch % already published with different metadata', input.batch_id;
        END IF;
        RETURN;
    END IF;

    SELECT max(snapshot_date) INTO latest_dated_snapshot FROM reporting.refresh_batch;
    IF latest_dated_snapshot IS NOT NULL
       AND (input.snapshot_date IS NULL OR input.snapshot_date <= latest_dated_snapshot)
    THEN
        RAISE EXCEPTION 'New batch needs a snapshot date after %', latest_dated_snapshot;
    END IF;
END;
$validate$;

SELECT EXISTS (
    SELECT 1 FROM reporting.refresh_batch b JOIN refresh_input i USING (batch_id)
) AS already_published \gset
\if :already_published
    -- A replay of a successful batch is a no-op, even after a newer batch.
    \echo Batch :batch_id was already published.
    COMMIT;
\else

-- This schema holds an already imported, complete extract. These temporary
-- views use one database snapshot throughout the refresh and never write
-- to the input schema. The lab uses its local clinical fixture.
CREATE TEMP VIEW input_specialties AS SELECT * FROM :"source_schema".specialties;
CREATE TEMP VIEW input_departments AS SELECT * FROM :"source_schema".departments;
CREATE TEMP VIEW input_providers AS SELECT * FROM :"source_schema".providers;
CREATE TEMP VIEW input_patients AS SELECT * FROM :"source_schema".patients;
CREATE TEMP VIEW input_encounters AS SELECT * FROM :"source_schema".encounters;
CREATE TEMP VIEW input_diagnoses AS SELECT * FROM :"source_schema".diagnoses;
CREATE TEMP VIEW input_procedures AS SELECT * FROM :"source_schema".procedures;
CREATE TEMP VIEW input_billing AS SELECT * FROM :"source_schema".billing;

CREATE TEMP TABLE refresh_source ON COMMIT DROP AS
SELECT
    jsonb_build_object(
        'specialties', (SELECT count(*) FROM input_specialties),
        'departments', (SELECT count(*) FROM input_departments),
        'providers', (SELECT count(*) FROM input_providers),
        'patients', (SELECT count(*) FROM input_patients),
        'encounters', (SELECT count(*) FROM input_encounters),
        'diagnoses', (SELECT count(*) FROM input_diagnoses),
        'procedures', (SELECT count(*) FROM input_procedures),
        'billing', (SELECT count(*) FROM input_billing)
    ) AS source_counts,
    (SELECT max(admission_date) FROM input_encounters) AS readmission_cutoff;

DO $manifest$
DECLARE
    manifest jsonb;
    actual jsonb;
BEGIN
    SELECT expected_counts INTO STRICT manifest FROM refresh_input;
    SELECT source_counts INTO STRICT actual FROM refresh_source;
    IF manifest IS DISTINCT FROM actual THEN
        RAISE EXCEPTION 'Batch counts do not match the manifest. Expected %, found %', manifest, actual;
    END IF;
END;
$manifest$;

-- Replace facts in dependency order. DELETE keeps the prior committed rows
-- visible to readers while the new version is built. A failed refresh rolls
-- these deletes back. Assignment history stays across batches.
DELETE FROM reporting.fact_encounter_diagnosis_procedure;
DELETE FROM reporting.fact_billing;
DELETE FROM reporting.fact_encounter;

-- Keep dimension identities used by history. Resolve every fact against the
-- current input batch, so a stale dimension key cannot resolve an orphan.
INSERT INTO reporting.dim_patient (patient_id)
SELECT patient_id FROM input_patients
ON CONFLICT (patient_id) DO NOTHING;

INSERT INTO reporting.dim_provider (provider_id)
SELECT provider_id FROM input_providers
ON CONFLICT (provider_id) DO NOTHING;

INSERT INTO reporting.dim_department (department_id, department_name)
SELECT department_id, department_name FROM input_departments
ON CONFLICT (department_id) DO UPDATE SET department_name = excluded.department_name
WHERE dim_department.department_name IS DISTINCT FROM excluded.department_name;

INSERT INTO reporting.dim_specialty (specialty_id, specialty_name)
SELECT specialty_id, specialty_name FROM input_specialties
ON CONFLICT (specialty_id) DO UPDATE SET specialty_name = excluded.specialty_name
WHERE dim_specialty.specialty_name IS DISTINCT FROM excluded.specialty_name;

INSERT INTO reporting.dim_visit_type (visit_type_code, visit_type_name)
VALUES ('outpatient', 'Outpatient'), ('inpatient', 'Inpatient'), ('emergency', 'Emergency')
ON CONFLICT (visit_type_code) DO NOTHING;

INSERT INTO reporting.dim_date (calendar_date)
SELECT day
FROM (
    SELECT admission_date AS day FROM input_encounters
    UNION
    SELECT discharge_date FROM input_encounters
    UNION
    SELECT billed_at FROM input_billing
) AS dates
WHERE day IS NOT NULL
ON CONFLICT (calendar_date) DO NOTHING;

-- The observed snapshot day is the boundary for changes discovered here.
-- A complete dated snapshot with an absent provider or unresolved department
-- ends the open assignment. A later observation can start a new period.
-- Undated extracts cannot establish any assignment dates.
UPDATE reporting.dim_provider_department_assignment AS history
SET valid_to = i.snapshot_date, closed_in_batch_id = i.batch_id
FROM refresh_input AS i
WHERE i.snapshot_date IS NOT NULL AND history.valid_to IS NULL
  AND NOT EXISTS (
      SELECT 1
      FROM input_providers AS p
      JOIN input_departments AS d USING (department_id)
      WHERE p.provider_id = history.provider_id AND d.department_id = history.department_id
  );

INSERT INTO reporting.dim_provider_department_assignment
    (provider_id, department_id, valid_from, observed_in_batch_id)
SELECT p.provider_id, d.department_id, i.snapshot_date, i.batch_id
FROM input_providers AS p
JOIN input_departments AS d USING (department_id)
CROSS JOIN refresh_input AS i
WHERE i.snapshot_date IS NOT NULL
  AND NOT EXISTS (
      SELECT 1 FROM reporting.dim_provider_department_assignment AS history
      WHERE history.provider_id = p.provider_id AND history.valid_to IS NULL
  );

-- Resolve dimensions and compute index eligibility once per source visit.
-- Start with a left join for context so an unresolved link keeps its visit.
CREATE TEMP TABLE refresh_encounters ON COMMIT DROP AS
SELECT e.encounter_id, patient.patient_id, s.specialty_id, v.visit_type_code,
       e.admission_date, e.discharge_date, p.provider_id,
       d.department_id AS encounter_department_id,
       (patient.patient_id IS NOT NULL AND v.visit_type_code IS NOT NULL
        AND e.discharge_date >= e.admission_date
        AND e.discharge_date + 30 <= x.readmission_cutoff) IS TRUE AS readmission_eligible
FROM input_encounters AS e
LEFT JOIN input_patients AS patient USING (patient_id)
LEFT JOIN input_specialties AS s USING (specialty_id)
LEFT JOIN input_providers AS p USING (provider_id)
LEFT JOIN input_departments AS d ON d.department_id = e.department_id
LEFT JOIN reporting.dim_visit_type AS v ON v.visit_type_code = lower(btrim(e.visit_type))
CROSS JOIN refresh_source AS x;

ANALYZE refresh_encounters;

WITH observed_returns AS (
    -- Collapse to one row per index visit. A returning visit may have any
    -- visit type and the date comparison includes same-day sensitivity.
    SELECT i.encounter_id, bool_or(r.admission_date > i.discharge_date) AS later_return
    FROM refresh_encounters AS i
    JOIN input_encounters AS r
      ON r.patient_id = i.patient_id
     AND r.encounter_id <> i.encounter_id
     AND r.admission_date BETWEEN i.discharge_date AND i.discharge_date + 30
    WHERE i.readmission_eligible
    GROUP BY i.encounter_id
)
INSERT INTO reporting.fact_encounter (
    encounter_id, patient_id, specialty_id, visit_type_code, admission_date, discharge_date,
    provider_id, provider_department_assignment_id, encounter_department_id,
    readmission_eligible, has_return_day_1_to_30, has_return_day_0_to_30
)
SELECT e.encounter_id, e.patient_id, e.specialty_id, e.visit_type_code,
       e.admission_date, e.discharge_date, e.provider_id,
       h.provider_department_assignment_id, e.encounter_department_id, e.readmission_eligible,
       CASE WHEN e.readmission_eligible THEN coalesce(r.later_return, false) END,
       CASE WHEN e.readmission_eligible THEN r.encounter_id IS NOT NULL END
FROM refresh_encounters AS e
LEFT JOIN observed_returns AS r USING (encounter_id)
LEFT JOIN reporting.dim_provider_department_assignment AS h
  ON h.provider_id = e.provider_id
 AND daterange(h.valid_from, h.valid_to, '[)') @> e.admission_date;

INSERT INTO reporting.fact_billing (
    billing_id, source_encounter_id, encounter_id, specialty_id, billed_date, paid_amount, charge_amount
)
SELECT b.billing_id, b.encounter_id, e.encounter_id, e.specialty_id, b.billed_at,
       b.paid_amount, b.charge_amount
FROM input_billing AS b
LEFT JOIN reporting.fact_encounter AS e USING (encounter_id);

-- Match ADR-002 and the baseline. Normalize labels separately so any ICD-10
-- merge needs a unique dotted spelling with a matching description.
CREATE TEMP TABLE refresh_diagnosis_labels ON COMMIT DROP AS
WITH raw_labels AS (
    SELECT DISTINCT icd10_code AS raw_code, icd10_description AS raw_description
    FROM input_diagnoses
    WHERE icd10_code IS NOT NULL
),
normalized AS (
    SELECT raw_code, raw_description,
           upper(regexp_replace(raw_code, '^[[:space:]]+|[[:space:]]+$', '', 'g')) AS code,
           nullif(btrim(raw_description), '') AS description
    FROM raw_labels
),
dotted_spellings AS (
    SELECT replace(code, '.', '') AS dotless_code, description, min(code) AS dotted_code
    FROM normalized
    WHERE code ~ '^[A-Z][0-9][A-Z0-9][.][A-Z0-9]+$' AND description IS NOT NULL
    GROUP BY replace(code, '.', ''), description
    HAVING count(DISTINCT code) = 1
)
SELECT n.raw_code, n.raw_description, coalesce(d.dotted_code, n.code) AS diagnosis_code
FROM normalized AS n
LEFT JOIN dotted_spellings AS d ON d.dotless_code = n.code AND d.description = n.description
WHERE n.code <> '';

CREATE TEMP TABLE refresh_encounter_diagnoses ON COMMIT DROP AS
SELECT DISTINCT d.encounter_id, m.diagnosis_code
FROM input_diagnoses AS d
JOIN refresh_diagnosis_labels AS m
  ON m.raw_code = d.icd10_code AND m.raw_description IS NOT DISTINCT FROM d.icd10_description
JOIN input_encounters AS e USING (encounter_id);

CREATE TEMP TABLE refresh_encounter_procedures ON COMMIT DROP AS
WITH normalized AS (
    SELECT encounter_id,
           upper(regexp_replace(cpt_code, '^[[:space:]]+|[[:space:]]+$', '', 'g')) AS procedure_code
    FROM input_procedures
)
SELECT DISTINCT n.encounter_id, n.procedure_code
FROM normalized AS n
JOIN input_encounters AS e USING (encounter_id)
WHERE n.procedure_code <> '';

ANALYZE refresh_encounter_diagnoses;
ANALYZE refresh_encounter_procedures;

INSERT INTO reporting.dim_diagnosis (diagnosis_code)
SELECT DISTINCT diagnosis_code FROM refresh_encounter_diagnoses
ON CONFLICT (diagnosis_code) DO NOTHING;

INSERT INTO reporting.dim_procedure (procedure_code)
SELECT DISTINCT procedure_code FROM refresh_encounter_procedures
ON CONFLICT (procedure_code) DO NOTHING;

INSERT INTO reporting.fact_encounter_diagnosis_procedure (encounter_id, diagnosis_code, procedure_code)
SELECT d.encounter_id, d.diagnosis_code, p.procedure_code
FROM refresh_encounter_diagnoses AS d
JOIN refresh_encounter_procedures AS p USING (encounter_id);

-- Reconcile before publishing. For pair counts, the expected number for
-- each encounter is the product of its two deduplicated code counts.
DO $reconcile$
DECLARE
    expected record;
    actual record;
    pair_mismatches bigint;
BEGIN
    IF (SELECT count(*) FROM reporting.fact_encounter)
       <> (SELECT (source_counts ->> 'encounters')::bigint FROM refresh_source)
    THEN
        RAISE EXCEPTION 'Encounter totals do not reconcile';
    END IF;

    SELECT count(*) AS rows, count(paid_amount) AS known_paid, sum(paid_amount) AS paid,
           count(charge_amount) AS known_charges, sum(charge_amount) AS charged
    INTO STRICT expected FROM input_billing;
    SELECT count(*) AS rows, count(paid_amount) AS known_paid, sum(paid_amount) AS paid,
           count(charge_amount) AS known_charges, sum(charge_amount) AS charged
    INTO STRICT actual FROM reporting.fact_billing;
    IF actual IS DISTINCT FROM expected THEN
        RAISE EXCEPTION 'Billing totals do not reconcile. Expected %, found %', expected, actual;
    END IF;

    -- Count all mismatches. Reconcilable batches have to compare every
    -- encounter, so planning for an early match can be much slower.
    WITH diagnoses AS (
        SELECT encounter_id, count(*) AS codes FROM refresh_encounter_diagnoses GROUP BY encounter_id
    ),
    procedures AS (
        SELECT encounter_id, count(*) AS codes FROM refresh_encounter_procedures GROUP BY encounter_id
    ),
    expected_pairs AS (
        SELECT encounter_id, d.codes * p.codes AS pairs FROM diagnoses d JOIN procedures p USING (encounter_id)
    ),
    actual_pairs AS (
        SELECT encounter_id, count(*) AS pairs
        FROM reporting.fact_encounter_diagnosis_procedure GROUP BY encounter_id
    )
    SELECT count(*) INTO pair_mismatches
    FROM expected_pairs AS e FULL JOIN actual_pairs AS a USING (encounter_id)
    WHERE e.pairs IS DISTINCT FROM a.pairs;
    IF pair_mismatches <> 0 THEN
        RAISE EXCEPTION 'Pair totals do not reconcile for % encounters', pair_mismatches;
    END IF;
END;
$reconcile$;

-- Audit known exceptions without failing a complete, reconcilable batch.
-- Both exclusion flags can apply to a row. Count their union once.
WITH code_exclusions AS (
    SELECT 'diagnoses' AS source_table, encounter_id, icd10_code AS code FROM input_diagnoses
    UNION ALL
    SELECT 'procedures', encounter_id, cpt_code FROM input_procedures
),
exclusion_counts AS (
    SELECT c.source_table, count(*) FILTER (WHERE blank.code) AS blank_code_rows,
           count(*) FILTER (WHERE e.encounter_id IS NULL) AS unresolved_encounter_rows,
           count(*) FILTER (WHERE blank.code OR e.encounter_id IS NULL) AS excluded_rows
    FROM code_exclusions AS c
    LEFT JOIN input_encounters AS e USING (encounter_id)
    CROSS JOIN LATERAL (SELECT c.code IS NULL OR c.code ~ '^[[:space:]]*$' AS code) AS blank
    GROUP BY c.source_table
)
INSERT INTO reporting.refresh_batch (
    batch_id, source_schema, snapshot_date, readmission_cutoff, source_counts,
    reporting_counts, quality_counts, published_at
)
SELECT i.batch_id, i.source_schema, i.snapshot_date, s.readmission_cutoff, s.source_counts,
       jsonb_build_object(
           'encounters', (SELECT count(*) FROM reporting.fact_encounter),
           'billing', (SELECT count(*) FROM reporting.fact_billing),
           'pairs', (SELECT count(*) FROM reporting.fact_encounter_diagnosis_procedure),
           'readmission_eligible', (SELECT count(*) FROM reporting.fact_encounter WHERE readmission_eligible),
           'readmitted_day_1_to_30', (SELECT count(*) FROM reporting.fact_encounter WHERE has_return_day_1_to_30),
           'readmitted_day_0_to_30', (SELECT count(*) FROM reporting.fact_encounter WHERE has_return_day_0_to_30)
       ),
       jsonb_build_object(
           'unresolved_patient_encounters', (SELECT count(*) FROM reporting.fact_encounter WHERE patient_id IS NULL),
           'unknown_provider_assignments', (SELECT count(*) FROM reporting.fact_encounter WHERE provider_department_assignment_id IS NULL),
           'unmatched_bills', (SELECT count(*) FROM reporting.fact_billing WHERE encounter_id IS NULL),
           'code_exclusions', coalesce(
               (SELECT jsonb_object_agg(source_table, to_jsonb(exclusion_counts) - 'source_table') FROM exclusion_counts),
               '{}'::jsonb
           )
       ),
       clock_timestamp()
FROM refresh_input AS i CROSS JOIN refresh_source AS s;

-- Fresh statistics let the first report use the new table cardinalities.
ANALYZE reporting.fact_encounter;
ANALYZE reporting.fact_billing;
ANALYZE reporting.fact_encounter_diagnosis_procedure;
COMMIT;
\endif
SELECT pg_advisory_unlock(hashtextextended('healthanalytics.reporting.refresh', 0));
