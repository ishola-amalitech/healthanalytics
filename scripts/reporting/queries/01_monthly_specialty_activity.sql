-- Count each encounter once and count known patients within each group.
-- Resolved IDs and the admission month come from reporting tables.
SELECT
    d.month_start AS admission_month,
    s.specialty_id,
    coalesce(s.specialty_name, 'Specialty ' || s.specialty_id, 'Unknown specialty') AS specialty,
    coalesce(e.visit_type_code, 'Unknown visit type') AS visit_type,
    count(*) AS encounter_count,
    count(DISTINCT e.patient_id) AS distinct_patient_count,
    count(*) FILTER (WHERE e.patient_id IS NULL) AS unresolved_patient_encounters
FROM reporting.fact_encounter AS e
LEFT JOIN reporting.dim_date AS d ON d.calendar_date = e.admission_date
LEFT JOIN reporting.dim_specialty AS s USING (specialty_id)
GROUP BY d.month_start, s.specialty_id, s.specialty_name, e.visit_type_code
ORDER BY admission_month NULLS LAST, specialty_id NULLS LAST, visit_type;
