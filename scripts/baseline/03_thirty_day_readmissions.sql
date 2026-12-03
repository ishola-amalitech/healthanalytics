-- Question 3. Calculate 30-day readmission rates by the specialty of the
-- original visit. The network row pools counts across all specialties.

WITH observation_cutoff AS (
    -- The last admission date is a proxy for the extract's coverage.
    SELECT max(admission_date) AS last_admission_date
    FROM clinical.encounters
),
eligible_index_encounters AS (
    SELECT e.encounter_id, e.patient_id, e.specialty_id, e.discharge_date
    FROM clinical.encounters AS e
    JOIN clinical.patients AS p ON p.patient_id = e.patient_id
    CROSS JOIN observation_cutoff AS cutoff
    WHERE lower(btrim(e.visit_type)) IN ('outpatient', 'inpatient', 'emergency')
      AND e.discharge_date >= e.admission_date
      -- The date comparison above also excludes missing dates. Require
      -- the full follow-up window, even when an early return is visible.
      AND e.discharge_date + 30 <= cutoff.last_admission_date
),
observed_returns AS (
    SELECT
        i.encounter_id,
        -- The join includes days 0–30 so both measures use the same
        -- candidates. A qualifying day 1–30 return requires a later date.
        bool_or(r.admission_date > i.discharge_date) AS has_day_1_to_30_return
    FROM eligible_index_encounters AS i
    JOIN clinical.encounters AS r
        ON r.patient_id = i.patient_id
       AND r.encounter_id <> i.encounter_id
       AND r.admission_date BETWEEN i.discharge_date AND i.discharge_date + 30
    -- Collapse multiple returns to one row per index encounter. The
    -- presence of that row means at least one day 0–30 return exists.
    GROUP BY i.encounter_id
),
counts AS (
    SELECT
        grouping(s.specialty_id) = 1 AS network_total,
        s.specialty_id,
        s.specialty_name,
        count(*) AS eligible_encounters,
        count(*) FILTER (WHERE r.has_day_1_to_30_return) AS readmitted_encounters,
        count(r.encounter_id) AS readmitted_including_same_day
    FROM eligible_index_encounters AS i
    LEFT JOIN observed_returns AS r ON r.encounter_id = i.encounter_id
    LEFT JOIN clinical.specialties AS s ON s.specialty_id = i.specialty_id
    -- LEFT JOIN keeps eligible discharges with no return in the denominator.
    -- GROUPING distinguishes the network total from an unknown specialty.
    GROUP BY GROUPING SETS ((s.specialty_id, s.specialty_name), ())
)
SELECT
    network_total,
    specialty_id,
    CASE WHEN network_total THEN 'Network total'
         WHEN specialty_id IS NULL THEN 'Unknown specialty'
         ELSE coalesce(specialty_name, 'Specialty ' || specialty_id)
    END AS specialty,
    eligible_encounters,
    readmitted_encounters,
    round(100.0 * readmitted_encounters / nullif(eligible_encounters, 0), 2) AS readmission_pct_1_to_30,
    readmitted_including_same_day,
    round(100.0 * readmitted_including_same_day / nullif(eligible_encounters, 0), 2)
        AS readmission_pct_0_to_30
FROM counts
-- Rank specialty rows by the unrounded headline rate. Put the pooled
-- network result last so it cannot be mistaken for a specialty ranking.
ORDER BY
    network_total,
    readmitted_encounters::numeric / nullif(eligible_encounters, 0) DESC NULLS LAST,
    specialty_id NULLS LAST;
