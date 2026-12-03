-- Demand planner. Count observed encounters by admission date, specialty,
-- and visit type. Keep every dated encounter group so the planner can
-- distinguish a day with no matching specialty activity from a day with
-- no network activity in the extract. Patient identifiers stay in PostgreSQL.
SELECT
    e.admission_date,
    s.specialty_id,
    CASE WHEN s.specialty_id IS NOT NULL
        THEN coalesce(s.specialty_name, 'Specialty ' || s.specialty_id)
    END AS specialty,
    coalesce(e.visit_type_code, 'Unknown visit type') AS visit_type,
    count(*) AS encounter_count
FROM reporting.fact_encounter AS e
LEFT JOIN reporting.dim_specialty AS s USING (specialty_id)
WHERE e.admission_date IS NOT NULL
GROUP BY e.admission_date, s.specialty_id, s.specialty_name, e.visit_type_code
ORDER BY e.admission_date, specialty NULLS LAST, visit_type;
