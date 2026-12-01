\set ON_ERROR_STOP on
\pset pager off
-- Run with psql -X against a disposable database loaded with the supplied extract.
-- One snapshot keeps denominators, findings and report comparisons consistent.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;

\echo === Extract inventory ===
SELECT 'patients' AS source_table, count(*) AS rows FROM clinical.patients
 
ORDER BY 1;

\echo === References: missing and orphaned rows by relationship ===
WITH references_to_check AS (
    SELECT 'encounters.patient_id' AS relationship, e.patient_id AS source_id,
           p.patient_id AS matched_id, e.encounter_id
    FROM clinical.encounters e LEFT JOIN clinical.patients p USING (patient_id)
    UNION ALL
    SELECT 'encounters.provider_id', e.provider_id, p.provider_id, e.encounter_id
    FROM clinical.encounters e LEFT JOIN clinical.providers p USING (provider_id)
    UNION ALL
    SELECT 'encounters.department_id', e.department_id, d.department_id, e.encounter_id
    FROM clinical.encounters e LEFT JOIN clinical.departments d USING (department_id)
    UNION ALL
    SELECT 'encounters.specialty_id', e.specialty_id, s.specialty_id, e.encounter_id
    FROM clinical.encounters e LEFT JOIN clinical.specialties s USING (specialty_id)
    UNION ALL
    SELECT 'providers.specialty_id', p.specialty_id, s.specialty_id, NULL
    FROM clinical.providers p LEFT JOIN clinical.specialties s USING (specialty_id)
    UNION ALL
    SELECT 'providers.department_id', p.department_id, d.department_id, NULL
    FROM clinical.providers p LEFT JOIN clinical.departments d USING (department_id)
    UNION ALL
    SELECT 'diagnoses.encounter_id', d.encounter_id, e.encounter_id, e.encounter_id
    FROM clinical.diagnoses d LEFT JOIN clinical.encounters e USING (encounter_id)
    UNION ALL
    SELECT 'procedures.encounter_id', p.encounter_id, e.encounter_id, e.encounter_id
    FROM clinical.procedures p LEFT JOIN clinical.encounters e USING (encounter_id)
    UNION ALL
    SELECT 'procedures.provider_id', p.provider_id, v.provider_id, e.encounter_id
    FROM clinical.procedures p
    LEFT JOIN clinical.providers v USING (provider_id)
    LEFT JOIN clinical.encounters e USING (encounter_id)
    UNION ALL
    SELECT 'billing.encounter_id', b.encounter_id, e.encounter_id, e.encounter_id
    FROM clinical.billing b LEFT JOIN clinical.encounters e USING (encounter_id)
)
SELECT relationship, count(*) AS source_rows, count(source_id) AS populated_rows,
       count(*) FILTER (WHERE source_id IS NULL) AS missing,
       round(100.0 * count(*) FILTER (WHERE source_id IS NULL) / NULLIF(count(*), 0), 2) AS missing_pct,
       count(*) FILTER (WHERE source_id IS NOT NULL AND matched_id IS NULL) AS orphaned,
       round(100.0 * count(*) FILTER (WHERE source_id IS NOT NULL AND matched_id IS NULL)
             / NULLIF(count(source_id), 0), 2) AS orphaned_pct_of_populated,
       count(DISTINCT encounter_id) FILTER (WHERE matched_id IS NULL) AS linked_encounters_affected
FROM references_to_check
GROUP BY relationship
ORDER BY relationship;

\echo === Field and cross-field checks ===
WITH checks AS (
    SELECT check_name, affected
    FROM clinical.encounters e
    LEFT JOIN clinical.providers p USING (provider_id)
    CROSS JOIN LATERAL (VALUES
        ('encounters: missing admission', e.admission_date IS NULL),
        ('encounters: missing discharge', e.discharge_date IS NULL),
        ('encounters: discharge before admission', e.discharge_date < e.admission_date),
        ('encounters: missing visit type', NULLIF(btrim(e.visit_type), '') IS NULL),
        ('encounters: noncanonical visit type', NULLIF(btrim(e.visit_type), '') IS NOT NULL
            AND e.visit_type NOT IN ('outpatient', 'emergency', 'inpatient')),
        ('encounters: differs from current provider specialty', p.specialty_id <> e.specialty_id)
    ) AS rule(check_name, affected)
    UNION ALL
    SELECT check_name, affected FROM clinical.patients p
    CROSS JOIN LATERAL (VALUES
        ('patients: missing birth date', p.date_of_birth IS NULL),
        ('patients: missing sex', NULLIF(btrim(p.sex), '') IS NULL),
        ('patients: birth after registration', p.date_of_birth > p.registered_at)
    ) AS rule(check_name, affected)
    UNION ALL
    SELECT check_name, affected FROM clinical.diagnoses d
    CROSS JOIN LATERAL (VALUES
        ('diagnoses: missing code', NULLIF(btrim(d.icd10_code), '') IS NULL),
        ('diagnoses: code changes with trim or case', NULLIF(btrim(d.icd10_code), '') IS NOT NULL
            AND d.icd10_code <> upper(btrim(d.icd10_code)))
    ) AS rule(check_name, affected)
    UNION ALL
    SELECT check_name, affected FROM clinical.procedures p
    CROSS JOIN LATERAL (VALUES
        ('procedures: missing code', NULLIF(btrim(p.cpt_code), '') IS NULL),
        ('procedures: code changes with trim or case', NULLIF(btrim(p.cpt_code), '') IS NOT NULL
            AND p.cpt_code <> upper(btrim(p.cpt_code)))
    ) AS rule(check_name, affected)
    UNION ALL
    SELECT check_name, affected FROM clinical.billing b
    CROSS JOIN LATERAL (VALUES
        ('billing: missing billing date', b.billed_at IS NULL),
        ('billing: missing charge', b.charge_amount IS NULL),
        ('billing: missing payment amount', b.paid_amount IS NULL),
        ('billing: negative charge', b.charge_amount < 0),
        ('billing: negative payment', b.paid_amount < 0),
        ('billing: paid above charge', b.paid_amount > b.charge_amount)
    ) AS rule(check_name, affected)
)
SELECT check_name, count(*) FILTER (WHERE affected) AS affected_rows,
       count(affected) AS eligible_rows,
       round(100.0 * count(*) FILTER (WHERE affected) / NULLIF(count(affected), 0), 2) AS affected_pct,
       count(*) FILTER (WHERE affected IS NULL) AS unevaluable_rows
FROM checks GROUP BY check_name ORDER BY check_name;

\echo === Provider and hospital identifiers ===
-- A reused NPI or hospital name mismatch is a review candidate.
WITH provider_ids AS (
    SELECT btrim(npi) AS npi, count(*) AS rows
    FROM clinical.providers WHERE NULLIF(btrim(npi), '') IS NOT NULL GROUP BY 1
), hospitals AS (
    SELECT hospital_id, count(*) AS rows, count(DISTINCT NULLIF(btrim(hospital_name), '')) AS names
    FROM clinical.departments WHERE hospital_id IS NOT NULL GROUP BY hospital_id
)
SELECT 'reused NPI' AS check_name, count(*) AS eligible_groups,
       count(*) FILTER (WHERE rows > 1) AS affected_groups,
       coalesce(sum(rows) FILTER (WHERE rows > 1), 0) AS affected_rows,
       coalesce(sum(rows), 0) AS eligible_rows
FROM provider_ids
UNION ALL
SELECT 'multiple hospital names per ID', count(*), count(*) FILTER (WHERE names > 1),
       coalesce(sum(rows) FILTER (WHERE names > 1), 0), coalesce(sum(rows), 0)
FROM hospitals;

\echo === Recorded category values ===
SELECT 'visit_type' AS field, visit_type AS recorded_value, count(*) AS rows
FROM clinical.encounters GROUP BY visit_type
UNION ALL
SELECT 'sex', sex, count(*) FROM clinical.patients GROUP BY sex
UNION ALL
SELECT 'payment_status', payment_status, count(*) FROM clinical.billing GROUP BY payment_status
ORDER BY 1, 3 DESC, 2;

\echo === Specialty activity: equivalent of joining to required dimensions ===
SELECT date_trunc('month', e.admission_date)::date AS month, e.specialty_id, e.visit_type,
       count(*) AS encounters,
       count(p.patient_id) AS encounters_with_known_patient,
       count(*) FILTER (WHERE e.visit_type IN ('outpatient', 'emergency', 'inpatient'))
           AS encounters_in_canonical_visit_types,
       count(*) FILTER (WHERE p.patient_id IS NULL OR s.specialty_id IS NULL) AS encounters_excluded_by_inner_joins,
       count(DISTINCT e.patient_id) AS distinct_recorded_patient_ids,
       count(DISTINCT p.patient_id) AS distinct_matched_patients
FROM clinical.encounters e
LEFT JOIN clinical.patients p USING (patient_id)
LEFT JOIN clinical.specialties s USING (specialty_id)
GROUP BY 1, 2, 3 ORDER BY 1, 2, 3;

\echo === Department evidence by encounter month ===
SELECT date_trunc('month', e.admission_date)::date AS month, count(*) AS encounters,
       count(*) FILTER (WHERE e.department_id IS NULL) AS no_recorded_department,
       count(d.department_id) AS valid_recorded_location,
       count(*) FILTER (WHERE d.department_id IS NULL) AS no_valid_recorded_location,
       count(*) FILTER (WHERE d.department_id IS NOT NULL AND p.provider_id IS NOT NULL)
           AS location_linked_to_known_provider,
       count(*) FILTER (WHERE d.department_id <> p.department_id) AS differs_from_current_department
FROM clinical.encounters e
LEFT JOIN clinical.departments d USING (department_id)
LEFT JOIN clinical.providers p USING (provider_id)
GROUP BY 1 ORDER BY 1;

\echo === Provider history evidence coverage ===
-- A matched encounter department establishes encounter context only.
WITH evidence AS (
    SELECT e.provider_id, count(DISTINCT e.department_id) AS observed_departments
    FROM clinical.encounters e JOIN clinical.departments d USING (department_id)
    GROUP BY e.provider_id
)
SELECT count(*) AS providers,
       count(*) FILTER (WHERE evidence.provider_id IS NULL) AS no_location_evidence,
       count(*) FILTER (WHERE observed_departments = 1) AS one_observed_department,
       count(*) FILTER (WHERE observed_departments > 1) AS multiple_observed_departments
FROM clinical.providers p LEFT JOIN evidence USING (provider_id);

\echo === Diagnosis and procedure code groups ===
WITH codes AS (
    SELECT 'diagnoses' AS source_table, e.encounter_id, d.icd10_code AS raw_code,
           d.icd10_description AS description
    FROM clinical.diagnoses d LEFT JOIN clinical.encounters e USING (encounter_id)
    WHERE NULLIF(btrim(d.icd10_code), '') IS NOT NULL
    UNION ALL
    SELECT 'procedures', e.encounter_id, p.cpt_code, p.cpt_description
    FROM clinical.procedures p LEFT JOIN clinical.encounters e USING (encounter_id)
    WHERE NULLIF(btrim(p.cpt_code), '') IS NOT NULL
), code_groups AS (
    SELECT source_table, upper(btrim(raw_code)) AS normalized_code,
           count(*) AS rows, count(DISTINCT raw_code) AS spellings,
           count(DISTINCT NULLIF(btrim(description), '')) AS descriptions
    FROM codes GROUP BY 1, 2
), encounter_codes AS (
    SELECT source_table, encounter_id, upper(btrim(raw_code)) AS normalized_code, count(*) AS rows
    FROM codes WHERE encounter_id IS NOT NULL GROUP BY 1, 2, 3
), repeated AS (
    SELECT source_table, count(*) FILTER (WHERE rows > 1) AS repeated_encounter_code_groups,
           sum(rows) FILTER (WHERE rows > 1) AS rows_in_repeated_groups,
           count(DISTINCT encounter_id) FILTER (WHERE rows > 1) AS encounters_with_repeats
    FROM encounter_codes GROUP BY 1
)
SELECT cg.source_table, count(*) AS normalized_codes,
       count(*) FILTER (WHERE spellings > 1) AS codes_with_variants,
       coalesce(sum(rows) FILTER (WHERE spellings > 1), 0) AS rows_for_codes_with_variants,
       count(*) FILTER (WHERE descriptions > 1) AS codes_with_multiple_descriptions,
       coalesce(sum(rows) FILTER (WHERE descriptions > 1), 0) AS rows_for_codes_with_multiple_descriptions,
       coalesce(r.repeated_encounter_code_groups, 0) AS repeated_encounter_code_groups,
       coalesce(r.rows_in_repeated_groups, 0) AS rows_in_repeated_groups,
       coalesce(r.encounters_with_repeats, 0) AS encounters_with_repeats
FROM code_groups cg LEFT JOIN repeated r USING (source_table)
GROUP BY cg.source_table, r.repeated_encounter_code_groups, r.rows_in_repeated_groups, r.encounters_with_repeats
ORDER BY 1;

\echo === ICD-10 punctuation variants ===
-- Require an observed dotted spelling with matching description before
-- counting a dotless spelling as supported by the extract.
WITH dotted_codes AS (
    SELECT DISTINCT replace(upper(btrim(icd10_code)), '.', '') AS dotless_code,
           NULLIF(btrim(icd10_description), '') AS description
    FROM clinical.diagnoses
    WHERE upper(btrim(icd10_code)) ~ '^[A-Z][0-9][A-Z0-9]\.[A-Z0-9]+$'
), variants AS (
    SELECT btrim(d.icd10_code) AS code, d.encounter_id,
           dotted.dotless_code IS NOT NULL AS matching_dotted_description
    FROM clinical.diagnoses d
    LEFT JOIN dotted_codes dotted ON dotted.dotless_code = upper(btrim(d.icd10_code))
        AND dotted.description = NULLIF(btrim(d.icd10_description), '')
    WHERE upper(btrim(d.icd10_code)) ~ '^[A-Z][0-9][A-Z0-9]{2,6}$'
)
SELECT count(*) AS long_dotless_rows,
       count(*) FILTER (WHERE matching_dotted_description) AS supported_variant_rows,
       count(DISTINCT code) FILTER (WHERE matching_dotted_description) AS supported_spellings,
       count(DISTINCT encounter_id) FILTER (WHERE matching_dotted_description) AS affected_encounters,
       count(*) FILTER (WHERE NOT matching_dotted_description) AS unresolved_rows
FROM variants;

\echo === Encounter primary diagnosis coverage ===
WITH primary_counts AS (
    SELECT e.encounter_id, count(d.diagnosis_id) AS diagnosis_rows,
           count(*) FILTER (WHERE d.is_primary) AS primary_rows
    FROM clinical.encounters e LEFT JOIN clinical.diagnoses d USING (encounter_id)
    GROUP BY e.encounter_id
)
SELECT count(*) AS encounters,
       count(*) FILTER (WHERE diagnosis_rows = 0) AS no_diagnoses,
       count(*) FILTER (WHERE diagnosis_rows > 0 AND primary_rows = 0) AS diagnoses_without_primary,
       count(*) FILTER (WHERE primary_rows > 1) AS multiple_primary,
       coalesce(sum(primary_rows) FILTER (WHERE primary_rows > 1), 0) AS primary_rows_in_multiple_groups
FROM primary_counts;

\echo === Combinations: raw joined rows versus presence of each normalized pair per encounter ===
WITH diagnoses AS (
    -- Dot removal models punctuation-only normalization. Review the
    -- supporting evidence above before adopting a production mapping.
    SELECT encounter_id, count(*) AS raw_rows,
           count(DISTINCT upper(btrim(icd10_code))) AS trim_case_count,
           count(DISTINCT replace(upper(btrim(icd10_code)), '.', '')) AS code_count
    FROM clinical.diagnoses WHERE NULLIF(btrim(icd10_code), '') IS NOT NULL GROUP BY encounter_id
), procedures AS (
    SELECT encounter_id, count(*) AS raw_rows, count(DISTINCT upper(btrim(cpt_code))) AS code_count
    FROM clinical.procedures WHERE NULLIF(btrim(cpt_code), '') IS NOT NULL GROUP BY encounter_id
)
SELECT count(*) AS encounters_with_both,
       sum(d.raw_rows * p.raw_rows) AS raw_pair_rows,
       sum(d.trim_case_count * p.code_count) AS pair_occurrences_trim_case,
       sum(d.code_count * p.code_count) AS pair_occurrences_without_diagnosis_dots,
       count(DISTINCT d.encounter_id) FILTER (WHERE d.trim_case_count > d.code_count)
           AS encounters_within_which_dot_removal_merges_pairs,
       count(*) FILTER (WHERE d.raw_rows * p.raw_rows > d.code_count * p.code_count)
           AS encounters_with_repeated_pairs,
       sum(d.raw_rows * p.raw_rows - d.code_count * p.code_count) AS excess_raw_pair_rows
FROM clinical.encounters e JOIN diagnoses d USING (encounter_id) JOIN procedures p USING (encounter_id);

\echo === Observed admission and discharge date ranges ===
SELECT min(admission_date) AS first_admission, max(admission_date) AS last_admission,
       min(discharge_date) AS first_discharge, max(discharge_date) AS last_discharge
FROM clinical.encounters;

\echo === Readmission: eligibility and definition sensitivity by index specialty ===
-- Treat max admission date as an observed extract boundary, with no claim
-- that every visit before it was captured. Use dates and count each index once.
WITH boundary AS (
    SELECT max(admission_date) AS last_admission FROM clinical.encounters
), index_encounters AS (
    SELECT e.encounter_id, e.specialty_id, p.patient_id, e.discharge_date,
           e.admission_date IS NOT NULL AND e.discharge_date >= e.admission_date AS valid_dates,
           e.discharge_date + 30 <= b.last_admission AS complete_window
    FROM clinical.encounters e LEFT JOIN clinical.patients p USING (patient_id)
    CROSS JOIN boundary b
), candidates AS (
    SELECT i.encounter_id, bool_or(n.admission_date > i.discharge_date) AS day_1_to_30,
           bool_or(n.admission_date = i.discharge_date) AS same_day
    FROM index_encounters i
    JOIN clinical.encounters n ON n.patient_id = i.patient_id
        AND n.encounter_id <> i.encounter_id
        AND n.admission_date BETWEEN i.discharge_date AND i.discharge_date + 30
    WHERE i.valid_dates
    GROUP BY i.encounter_id
), summary AS (
    SELECT i.specialty_id, count(*) AS encounters,
           count(*) FILTER (WHERE i.patient_id IS NULL) AS missing_patient_link,
           count(*) FILTER (WHERE i.discharge_date IS NULL) AS missing_discharge,
           count(*) FILTER (WHERE i.patient_id IS NOT NULL AND i.valid_dates) AS all_eligible,
           count(*) FILTER (WHERE i.patient_id IS NOT NULL AND i.valid_dates AND NOT i.complete_window)
               AS incomplete_window,
           count(*) FILTER (WHERE i.patient_id IS NOT NULL AND i.valid_dates AND i.complete_window)
               AS complete_window,
           count(*) FILTER (WHERE c.day_1_to_30) AS returns_all_windows,
           count(*) FILTER (WHERE i.complete_window AND c.day_1_to_30) AS returns_complete_windows,
           count(*) FILTER (WHERE i.complete_window AND (c.day_1_to_30 OR c.same_day))
               AS returns_including_same_day
    FROM index_encounters i LEFT JOIN candidates c USING (encounter_id)
    GROUP BY i.specialty_id
)
SELECT *,
       round(100.0 * returns_all_windows / NULLIF(all_eligible, 0), 2) AS all_windows_pct,
       round(100.0 * returns_complete_windows / NULLIF(complete_window, 0), 2) AS complete_window_pct,
       round(100.0 * returns_including_same_day / NULLIF(complete_window, 0), 2) AS including_same_day_pct
FROM summary ORDER BY specialty_id;

\echo === Billing: row and recorded amount exposure (rules can overlap) ===
WITH affected AS (
    SELECT rule.check_name, rule.applies, b.charge_amount, b.paid_amount, e.encounter_id
    FROM clinical.billing b
    LEFT JOIN clinical.encounters e USING (encounter_id)
    LEFT JOIN clinical.specialties s USING (specialty_id)
    CROSS JOIN LATERAL (VALUES
        ('all billing rows', true),
        ('no matched encounter', e.encounter_id IS NULL),
        ('matched encounter without matched specialty', e.encounter_id IS NOT NULL AND s.specialty_id IS NULL),
        ('missing billing date', b.billed_at IS NULL),
        ('missing month or specialty (union)', b.billed_at IS NULL OR s.specialty_id IS NULL),
        ('missing charge', b.charge_amount IS NULL),
        ('missing paid amount', b.paid_amount IS NULL),
        ('negative charge', b.charge_amount < 0),
        ('negative payment', b.paid_amount < 0),
        ('paid above charge', b.paid_amount > b.charge_amount)
    ) AS rule(check_name, applies)
)
SELECT check_name, count(*) FILTER (WHERE applies) AS affected_rows,
       count(applies) AS eligible_rows,
       round(100.0 * count(*) FILTER (WHERE applies) / NULLIF(count(applies), 0), 2) AS affected_pct,
       count(DISTINCT encounter_id) FILTER (WHERE applies) AS matched_encounters,
       count(charge_amount) FILTER (WHERE applies) AS known_charges,
       sum(charge_amount) FILTER (WHERE applies) AS recorded_charges,
       count(paid_amount) FILTER (WHERE applies) AS known_payments,
       sum(paid_amount) FILTER (WHERE applies) AS recorded_paid
FROM affected GROUP BY check_name ORDER BY check_name;

\echo === Billing multiplicity among linked encounters ===
WITH per_encounter AS (
    SELECT e.encounter_id, count(*) AS billing_rows, sum(b.charge_amount) AS charges, sum(b.paid_amount) AS paid
    FROM clinical.billing b JOIN clinical.encounters e USING (encounter_id)
    GROUP BY e.encounter_id
)
SELECT count(*) AS encounters_with_billing,
       count(*) FILTER (WHERE billing_rows > 1) AS encounters_with_multiple_rows,
       coalesce(sum(billing_rows) FILTER (WHERE billing_rows > 1), 0) AS rows_in_multiple_groups,
       sum(charges) FILTER (WHERE billing_rows > 1) AS recorded_charges_in_multiple_groups,
       sum(paid) FILTER (WHERE billing_rows > 1) AS recorded_paid_in_multiple_groups
FROM per_encounter;

\echo === Billing: exposure from joining encounter detail before summing ===
-- Model LEFT JOINs from linked bills to diagnosis and procedure rows.
-- Missing detail leaves one row. Multiple details multiply each bill.
WITH diagnosis_counts AS (
    SELECT encounter_id, count(*) AS rows FROM clinical.diagnoses GROUP BY encounter_id
), procedure_counts AS (
    SELECT encounter_id, count(*) AS rows FROM clinical.procedures GROUP BY encounter_id
), bill_fanout AS (
    SELECT b.charge_amount, b.paid_amount,
           greatest(d.rows, 1) * greatest(p.rows, 1) AS joined_rows
    FROM clinical.billing b JOIN clinical.encounters e USING (encounter_id)
    LEFT JOIN diagnosis_counts d USING (encounter_id)
    LEFT JOIN procedure_counts p USING (encounter_id)
)
SELECT count(*) AS linked_bills,
       count(*) FILTER (WHERE joined_rows > 1) AS bills_repeated_in_join,
       sum(joined_rows - 1) AS excess_joined_rows,
       sum(charge_amount) AS linked_charges,
       sum(paid_amount) AS linked_paid,
       sum(charge_amount * (joined_rows - 1)) AS charge_difference,
       sum(paid_amount * (joined_rows - 1)) AS paid_difference
FROM bill_fanout;

COMMIT;
