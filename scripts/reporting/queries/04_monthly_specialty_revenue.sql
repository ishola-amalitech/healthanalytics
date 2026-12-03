-- One row per bill already carries its resolved specialty. Keep unmatched
-- bills in the total and preserve signed amounts and missing values.
SELECT
    d.month_start AS billing_month,
    s.specialty_id,
    CASE WHEN s.specialty_id IS NULL THEN 'Unattributed specialty'
         ELSE coalesce(s.specialty_name, 'Specialty ' || s.specialty_id)
    END AS specialty,
    count(*) AS billing_row_count,
    sum(b.paid_amount) AS recorded_paid_amount,
    sum(b.charge_amount) AS recorded_charge_amount,
    count(*) FILTER (WHERE b.paid_amount IS NULL) AS missing_paid_rows,
    count(*) FILTER (WHERE b.charge_amount IS NULL) AS missing_charge_rows,
    count(*) FILTER (WHERE b.encounter_id IS NULL) AS unmatched_encounter_rows,
    count(*) FILTER (WHERE b.charge_amount < 0) AS negative_charge_rows,
    count(*) FILTER (WHERE b.paid_amount < 0) AS negative_paid_rows,
    count(*) FILTER (WHERE b.paid_amount > b.charge_amount) AS paid_above_charge_rows
FROM reporting.fact_billing AS b
LEFT JOIN reporting.dim_date AS d ON d.calendar_date = b.billed_date
LEFT JOIN reporting.dim_specialty AS s USING (specialty_id)
GROUP BY d.month_start, s.specialty_id, s.specialty_name
ORDER BY billing_month NULLS LAST, specialty_id NULLS LAST;
