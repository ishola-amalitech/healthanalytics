-- Initial reporting migration for PostgreSQL 16.
-- Run with psql --single-transaction and ON_ERROR_STOP so a failed statement
-- rolls back the whole migration. An existing reporting schema makes the
-- migration stop at CREATE SCHEMA. Apply later changes as new migrations.

CREATE SCHEMA reporting;

-- PostgreSQL's bundled btree_gist extension lets the range constraint test
-- provider equality and date overlap in the same index. Use an existing
-- installation if the database already has the extension.
CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA reporting;

-- Dimensions come first because foreign keys in the history and fact
-- tables reference these keys. Use validated source IDs where available.
-- Patient and provider dimensions keep identity only for this first model.
CREATE TABLE reporting.dim_patient (
    patient_id integer PRIMARY KEY
);

CREATE TABLE reporting.dim_provider (
    provider_id integer PRIMARY KEY
);

CREATE TABLE reporting.dim_specialty (
    specialty_id integer PRIMARY KEY,
    specialty_name text
);

CREATE TABLE reporting.dim_department (
    department_id integer PRIMARY KEY,
    department_name text
);

CREATE TABLE reporting.dim_visit_type (
    visit_type_code text PRIMARY KEY,
    visit_type_name text NOT NULL,
    CONSTRAINT visit_type_known_code
        CHECK (visit_type_code IN ('outpatient', 'inpatient', 'emergency'))
);

CREATE TABLE reporting.dim_date (
    calendar_date date PRIMARY KEY,
    -- Generate month_start from the day so a load cannot create a mismatch.
    month_start date GENERATED ALWAYS AS (
        date_trunc('month', calendar_date::timestamp)::date
    ) STORED
);

CREATE TABLE reporting.dim_diagnosis (
    diagnosis_code text PRIMARY KEY
);

CREATE TABLE reporting.dim_procedure (
    procedure_code text PRIMARY KEY
);

CREATE TABLE reporting.dim_provider_department_assignment (
    provider_department_assignment_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    provider_id integer NOT NULL REFERENCES reporting.dim_provider (provider_id),
    department_id integer NOT NULL REFERENCES reporting.dim_department (department_id),
    valid_from date NOT NULL,
    valid_to date,

    CONSTRAINT provider_assignment_valid_period
        CHECK (valid_to IS NULL OR valid_to > valid_from),
    -- Use [start, end) dates. A transfer can close one assignment and open
    -- the next on the same day. A NULL end keeps the period open.
    CONSTRAINT provider_assignment_no_overlap
        EXCLUDE USING gist (provider_id WITH =, daterange(valid_from, valid_to, '[)') WITH &&),
    -- The encounter's composite foreign key checks that a selected
    -- assignment belongs to the same provider as the encounter.
    CONSTRAINT provider_assignment_provider_key
        UNIQUE (provider_id, provider_department_assignment_id)
);

CREATE TABLE reporting.fact_encounter (
    -- One row per encounter, including visits with unresolved dimensions.
    encounter_id integer PRIMARY KEY,
    patient_id integer REFERENCES reporting.dim_patient (patient_id),
    specialty_id integer REFERENCES reporting.dim_specialty (specialty_id),
    visit_type_code text REFERENCES reporting.dim_visit_type (visit_type_code),
    admission_date date REFERENCES reporting.dim_date (calendar_date),
    discharge_date date REFERENCES reporting.dim_date (calendar_date),
    provider_id integer REFERENCES reporting.dim_provider (provider_id),
    provider_department_assignment_id bigint,
    encounter_department_id integer REFERENCES reporting.dim_department (department_id),
    readmission_eligible boolean NOT NULL,
    has_return_day_1_to_30 boolean,
    has_return_day_0_to_30 boolean,

    -- The encounter department describes the location of care. The
    -- assignment is a separate, optional historical link. The refresh must
    -- select an assignment in effect on the admission date.
    CONSTRAINT encounter_provider_assignment_fk
        FOREIGN KEY (provider_id, provider_department_assignment_id)
        REFERENCES reporting.dim_provider_department_assignment
            (provider_id, provider_department_assignment_id),
    CONSTRAINT encounter_assignment_requires_provider_and_date
        CHECK (provider_department_assignment_id IS NULL
            OR (provider_id IS NOT NULL AND admission_date IS NOT NULL)),
    -- Keep source date anomalies for activity reports. Eligibility alone
    -- requires valid dates, a known patient, and a recognized visit type.
    -- The extract-wide 30-day cutoff is evaluated during the refresh.
    CONSTRAINT encounter_readmission_eligibility_inputs
        CHECK (NOT readmission_eligible
            OR (patient_id IS NOT NULL AND visit_type_code IS NOT NULL
                AND admission_date IS NOT NULL AND discharge_date IS NOT NULL
                AND discharge_date >= admission_date)),
    -- NULL flags mean the index encounter was ineligible. FALSE means
    -- eligibility was established and no qualifying return was observed.
    CONSTRAINT encounter_readmission_flags_match_eligibility
        CHECK (
            (readmission_eligible AND has_return_day_1_to_30 IS NOT NULL
                AND has_return_day_0_to_30 IS NOT NULL)
            OR
            (NOT readmission_eligible AND has_return_day_1_to_30 IS NULL
                AND has_return_day_0_to_30 IS NULL)
        ),
    CONSTRAINT encounter_readmission_windows_consistent
        CHECK (has_return_day_1_to_30 IS NOT TRUE OR has_return_day_0_to_30 IS TRUE)
);

CREATE TABLE reporting.fact_billing (
    -- One row per bill. Keep the raw encounter ID so unmatched bills can
    -- be reconciled. The resolved link is NULL when the encounter is missing.
    billing_id integer PRIMARY KEY,
    source_encounter_id integer,
    encounter_id integer REFERENCES reporting.fact_encounter (encounter_id),
    specialty_id integer REFERENCES reporting.dim_specialty (specialty_id),
    billed_date date REFERENCES reporting.dim_date (calendar_date),
    paid_amount numeric(12,2),
    charge_amount numeric(12,2),

    CONSTRAINT billing_resolved_encounter_matches_source
        CHECK (encounter_id IS NULL OR source_encounter_id IS NOT DISTINCT FROM encounter_id),
    CONSTRAINT billing_specialty_requires_encounter
        CHECK (specialty_id IS NULL OR encounter_id IS NOT NULL)
    -- The refresh resolves specialty from the encounter. Amounts may be
    -- missing or signed, as allowed by the approved revenue definition.
);

CREATE TABLE reporting.fact_encounter_diagnosis_procedure (
    encounter_id integer REFERENCES reporting.fact_encounter (encounter_id),
    diagnosis_code text REFERENCES reporting.dim_diagnosis (diagnosis_code),
    procedure_code text REFERENCES reporting.dim_procedure (procedure_code),
    -- Deduplication is enforced at the declared grain. The same pair can
    -- occur again on another encounter, but only once on each encounter.
    PRIMARY KEY (encounter_id, diagnosis_code, procedure_code)
);
