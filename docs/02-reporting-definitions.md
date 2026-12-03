# HealthTech Analytics reporting definitions

Apply these definitions to both the clinical-extract baseline and the reporting
layer. Compare counts and totals under the same rules before comparing query
performance. [Lab brief](../lab_brief.md) · [Extract audit](01-schema-audit-findings.md)

## 1. Monthly specialty activity

- **Month.** Use the calendar month of admission. A visit that starts in March
  and ends in April counts once in March. Group visits with a missing admission
  date under **Unknown month**.
- **Specialty.** Use the specialty recorded on the encounter. Group missing or
  unmatched specialty IDs under **Unknown specialty**. The provider's current
  specialty may differ from the specialty recorded on the visit.
- **Visit type.** Trim surrounding spaces and ignore case when matching
  outpatient, inpatient, and emergency. Group missing or unrecognized values
  under **Unknown visit type**.
- **Encounter count.** Count each encounter ID once, including open visits and
  visits with unresolved patient or provider links.
- **Distinct patient count.** Count each patient with a matching record once
  within each month, specialty, and visit type. Three outpatient Cardiology
  visits in March by one patient count as three encounters and one patient.
  Recompute distinct counts for broader totals because one patient can appear
  in multiple groups. Show the number of encounters with unresolved patient
  links alongside the patient count.

## 2. Common diagnosis and procedure combinations

- **Combination.** Pair each diagnosis code with each procedure code recorded
  on the same encounter. Use all diagnoses, including secondary diagnoses.
  A visit with diagnoses A and B and procedure X contributes A–X and B–X.
  The pairs show which codes occurred together. The extract does not identify
  which diagnosis prompted a procedure.
- **Code normalization.** Trim surrounding whitespace and uppercase both
  kinds of codes. Map the dotless ICD-10 spellings supported by a matching
  dotted spelling and description in the audit to their dotted forms, such
  as `E119` to `E11.9`. Keep raw codes for traceability and retain unresolved
  spellings as distinct codes. Exclude blank codes and rows without a matching
  encounter, and report those exclusions.
- **Count and rank.** Count each normalized pair once per encounter, even if
  either code appears several times in that visit. Count the pair again for
  every other encounter that contains it. Rank pairs across the network by
  the number of encounters containing the pair.

## 3. Thirty-day readmissions by specialty

- **Index encounter.** The original visit whose discharge starts the clock
  can be outpatient, inpatient, or emergency. It must have a matching patient
  record, an admission date, and a discharge date on or after admission.
- **Qualifying return.** A different encounter for the same patient must start
  on calendar days 1–30 after the index discharge, inclusive. Any visit type
  or specialty can qualify. Count the index encounter once if there are
  multiple returns. A returning encounter can itself qualify as an index
  encounter when it meets the same eligibility rules.
- **Denominator.** Count eligible index encounters whose discharge date plus
  30 days is on or before the last admission date in the extract. Use that
  last admission date as the observed follow-up cutoff. Exclude shorter
  windows from the headline rate even when a return is visible. The cutoff
  gives each included index encounter the same observation window, subject
  to the extract's coverage.
- **Numerator and rate.** Count denominator encounters with at least one
  qualifying return. Group by the index encounter's recorded specialty.
  Keep an **Unknown specialty** group for missing or unmatched specialty
  IDs. Show the numerator, denominator, and percentage together. Calculate
  any network-wide rate from the combined numerator and denominator.
- **Same-day sensitivity.** Show a separate rate that includes days 0–30,
  using the same denominator. The extract records dates, so the order of
  events on the same day is unknown. The headline lab measure includes
  planned returns and transfers if they meet the stated criteria. Verify
  the penalty program's eligibility and exclusions before using this measure
  to estimate penalties.

## 4. Monthly revenue by specialty

- **Headline amount.** Sum the recorded `paid_amount`. Show the sum of
  `charge_amount` separately. A bill with 1,000 charged and 600 paid
  contributes 1,000 to charges and 600 to recorded paid.
- **Month.** Use the calendar month of `billed_at`. The result shows paid
  amounts recorded on bills issued that month. Cash receipt dates are
  unavailable. Group missing billing dates under **Unknown billing month**.
- **Specialty.** Use the specialty recorded on the encounter linked to the
  bill. Keep bills with an unmatched encounter or missing or unmatched
  specialty under **Unattributed specialty**. Attributed and unattributed
  amounts together should reconcile to the billing extract.
- **Billing grain.** Count each billing row once. Keep multiple bills for
  the same encounter. Include recorded signed amounts and flag unusual
  values for review. A missing amount stays unknown, and a recorded zero
  contributes zero. Show missing-amount counts alongside the totals.
