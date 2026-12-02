-- Each stored row is already one distinct occurrence of a pair on a visit.
-- Count the rows by code pair without joining to encounter or billing detail.
SELECT diagnosis_code, procedure_code, count(*) AS encounter_count
FROM reporting.fact_encounter_diagnosis_procedure
GROUP BY diagnosis_code, procedure_code
ORDER BY encounter_count DESC, diagnosis_code, procedure_code;
