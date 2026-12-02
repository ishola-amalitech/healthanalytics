-- Question 2. Rank diagnosis–procedure pairs by the number of encounters
-- on which both codes appear. See checks/diagnosis_procedure_exclusions.sql
-- for the input-quality counts.

WITH diagnosis_labels AS (
    -- Work with distinct raw labels when looking up alternate spellings.
    -- The source rows retain their raw codes and descriptions for review.
    SELECT DISTINCT
        icd10_code AS raw_code,
        icd10_description AS raw_description
    FROM clinical.diagnoses
    WHERE icd10_code IS NOT NULL
),
normalized_labels AS (
    SELECT
        raw_code,
        raw_description,
        upper(regexp_replace(raw_code, '^[[:space:]]+|[[:space:]]+$', '', 'g')) AS code,
        nullif(btrim(raw_description), '') AS description
    FROM diagnosis_labels
),
dotted_spellings AS (
    -- A dotless spelling is supported when the extract also contains a
    -- dotted code with the same characters and a matching description.
    SELECT
        replace(code, '.', '') AS dotless_code,
        description,
        min(code) AS dotted_code
    FROM normalized_labels
    WHERE code ~ '^[A-Z][0-9][A-Z0-9][.][A-Z0-9]+$'
      AND description IS NOT NULL
    GROUP BY replace(code, '.', ''), description
    -- If several dotted spellings fit, leave that dotless code unresolved.
    HAVING count(DISTINCT code) = 1
),
diagnosis_code_map AS (
    SELECT
        n.raw_code,
        n.raw_description,
        coalesce(s.dotted_code, n.code) AS diagnosis_code
    FROM normalized_labels AS n
    LEFT JOIN dotted_spellings AS s
        ON s.dotless_code = n.code AND s.description = n.description
    WHERE n.code <> ''
),
encounter_diagnoses AS (
    -- Collapse duplicate codes at encounter grain before joining to
    -- procedures. Primary and secondary diagnoses use the same rules.
    SELECT DISTINCT d.encounter_id, m.diagnosis_code
    FROM clinical.diagnoses AS d
    JOIN diagnosis_code_map AS m
        ON m.raw_code = d.icd10_code
       AND m.raw_description IS NOT DISTINCT FROM d.icd10_description
),
normalized_procedures AS (
    SELECT
        encounter_id,
        upper(regexp_replace(cpt_code, '^[[:space:]]+|[[:space:]]+$', '', 'g')) AS procedure_code
    FROM clinical.procedures
),
encounter_procedures AS (
    SELECT DISTINCT encounter_id, procedure_code
    FROM normalized_procedures
    WHERE procedure_code <> ''
)
SELECT
    d.diagnosis_code,
    p.procedure_code,
    count(*) AS encounter_count
FROM encounter_diagnoses AS d
JOIN encounter_procedures AS p ON p.encounter_id = d.encounter_id
-- Require a real encounter even if both detail tables contain the same
-- orphaned ID. Each joined row now represents one pair on one encounter.
JOIN clinical.encounters AS e ON e.encounter_id = d.encounter_id
GROUP BY d.diagnosis_code, p.procedure_code
ORDER BY encounter_count DESC, d.diagnosis_code, p.procedure_code;
