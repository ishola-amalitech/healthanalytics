-- The refresh calculated eligibility and both return flags. Count at the
-- index-encounter grain and pool numerators and denominators for the network.
WITH counts AS (
    SELECT
        grouping(s.specialty_id) = 1 AS network_total,
        s.specialty_id,
        s.specialty_name,
        count(*) AS eligible_encounters,
        count(*) FILTER (WHERE e.has_return_day_1_to_30) AS readmitted_encounters,
        count(*) FILTER (WHERE e.has_return_day_0_to_30) AS readmitted_including_same_day
    FROM reporting.fact_encounter AS e
    LEFT JOIN reporting.dim_specialty AS s USING (specialty_id)
    WHERE e.readmission_eligible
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
ORDER BY
    network_total,
    readmitted_encounters::numeric / nullif(eligible_encounters, 0) DESC NULLS LAST,
    specialty_id NULLS LAST;
