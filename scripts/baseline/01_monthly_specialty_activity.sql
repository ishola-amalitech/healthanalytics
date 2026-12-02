-- Question 1. Count encounters and distinct known patients by admission
-- month, recorded specialty and visit type.
--
-- Grain: one output row per month, specialty and visit type with activity.
-- A NULL admission_month is the Unknown month bucket. Keep the date type
-- so callers can order and filter months without parsing a label.

WITH encounter_activity AS (
    SELECT
        date_trunc('month', e.admission_date)::date AS admission_month,
        s.specialty_id,
        coalesce(s.specialty_name, 'Specialty ' || s.specialty_id, 'Unknown specialty') AS specialty,
        CASE lower(btrim(e.visit_type))
            WHEN 'outpatient' THEN 'outpatient'
            WHEN 'inpatient' THEN 'inpatient'
            WHEN 'emergency' THEN 'emergency'
            ELSE 'Unknown visit type'
        END AS visit_type,
        p.patient_id
    FROM clinical.encounters AS e
    -- Both dimensions have unique IDs, so these joins preserve one row per
    -- encounter. Unresolved references stay visible in the encounter count.
    LEFT JOIN clinical.specialties AS s ON s.specialty_id = e.specialty_id
    LEFT JOIN clinical.patients AS p ON p.patient_id = e.patient_id
)
SELECT
    admission_month,
    specialty_id,
    specialty,
    visit_type,
    count(*) AS encounter_count,
    -- COUNT(DISTINCT) ignores NULL. A recorded ID with no matching patient
    -- therefore contributes to encounters and unresolved links only.
    count(DISTINCT patient_id) AS distinct_patient_count,
    count(*) FILTER (WHERE patient_id IS NULL) AS unresolved_patient_encounters
FROM encounter_activity
GROUP BY admission_month, specialty_id, specialty, visit_type
ORDER BY admission_month NULLS LAST, specialty_id NULLS LAST, visit_type;
