-- Question 4. Report recorded paid amounts and charges by billing month
-- and encounter specialty. A NULL billing_month is the Unknown billing
-- month bucket. The billed date can differ from the cash receipt date.

WITH attributed_bills AS (
    SELECT
        date_trunc('month', b.billed_at)::date AS billing_month,
        s.specialty_id,
        CASE WHEN s.specialty_id IS NULL THEN 'Unattributed specialty'
             ELSE coalesce(s.specialty_name, 'Specialty ' || s.specialty_id)
        END AS specialty,
        b.charge_amount,
        b.paid_amount,
        e.encounter_id IS NULL AS unmatched_encounter
    FROM clinical.billing AS b
    -- Join only to unique encounter and specialty keys so each billing
    -- row contributes once, even when an encounter has multiple bills.
    -- Unresolved links remain in the output for reconciliation.
    LEFT JOIN clinical.encounters AS e ON e.encounter_id = b.encounter_id
    LEFT JOIN clinical.specialties AS s ON s.specialty_id = e.specialty_id
)
SELECT
    billing_month,
    specialty_id,
    specialty,
    count(*) AS billing_row_count,
    -- SUM preserves signed amounts and yields NULL when every amount in
    -- the group is missing. The counts show where a sum may be incomplete.
    sum(paid_amount) AS recorded_paid_amount,
    sum(charge_amount) AS recorded_charge_amount,
    count(*) FILTER (WHERE paid_amount IS NULL) AS missing_paid_rows,
    count(*) FILTER (WHERE charge_amount IS NULL) AS missing_charge_rows,
    count(*) FILTER (WHERE unmatched_encounter) AS unmatched_encounter_rows,
    -- Review flags can overlap and leave the recorded amounts in the totals.
    count(*) FILTER (WHERE charge_amount < 0) AS negative_charge_rows,
    count(*) FILTER (WHERE paid_amount < 0) AS negative_paid_rows,
    count(*) FILTER (WHERE paid_amount > charge_amount) AS paid_above_charge_rows
FROM attributed_bills
GROUP BY billing_month, specialty_id, specialty
ORDER BY billing_month NULLS LAST, specialty_id NULLS LAST;
