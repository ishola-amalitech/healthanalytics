-- Companion check for question 2. Run separately from the ranked-pair query.
-- A row may have both a blank code and an unresolved encounter link.
-- Count the union once in excluded_rows so inputs can be reconciled.
WITH input_rows AS (
    SELECT 'diagnoses' AS source_table, encounter_id, icd10_code AS code
    FROM clinical.diagnoses
    UNION ALL
    SELECT 'procedures', encounter_id, cpt_code
    FROM clinical.procedures
),
exclusion_flags AS (
    SELECT
        r.source_table,
        r.code IS NULL OR r.code ~ '^[[:space:]]*$' AS blank_code,
        e.encounter_id IS NULL AS unresolved_encounter
    FROM input_rows AS r
    LEFT JOIN clinical.encounters AS e ON e.encounter_id = r.encounter_id
)
SELECT
    source_table,
    count(*) AS input_rows,
    count(*) FILTER (WHERE blank_code) AS blank_code_rows,
    count(*) FILTER (WHERE unresolved_encounter) AS unresolved_encounter_rows,
    count(*) FILTER (WHERE blank_code OR unresolved_encounter) AS excluded_rows
FROM exclusion_flags
GROUP BY source_table
ORDER BY source_table;
