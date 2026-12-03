-- Fictional, deterministic input for the refresh contract check.
CREATE SCHEMA fixture;
CREATE TABLE fixture.specialties (LIKE clinical.specialties INCLUDING ALL);
CREATE TABLE fixture.departments (LIKE clinical.departments INCLUDING ALL);
CREATE TABLE fixture.providers (LIKE clinical.providers INCLUDING ALL);
CREATE TABLE fixture.patients (LIKE clinical.patients INCLUDING ALL);
CREATE TABLE fixture.encounters (LIKE clinical.encounters INCLUDING ALL);
CREATE TABLE fixture.diagnoses (LIKE clinical.diagnoses INCLUDING ALL);
CREATE TABLE fixture.procedures (LIKE clinical.procedures INCLUDING ALL);
CREATE TABLE fixture.billing (LIKE clinical.billing INCLUDING ALL);

INSERT INTO fixture.specialties (specialty_id) VALUES (1);
INSERT INTO fixture.departments (department_id) VALUES (1), (2);
INSERT INTO fixture.providers (provider_id, department_id) VALUES (1, 1);
INSERT INTO fixture.patients (patient_id) VALUES (1);

-- All care is recorded in department 1, including after the transfer.
INSERT INTO fixture.encounters
    (encounter_id, patient_id, provider_id, department_id, visit_type, admission_date, specialty_id)
VALUES
    (1, 1, 1, 1, 'outpatient', '2026-01-01', 1),
    (2, 1, 1, 1, 'outpatient', '2026-01-02', 1),
    (4, 1, 1, 1, 'invalid', '2026-01-02', 1),
    (5, 99, 1, 1, 'outpatient', '2026-01-02', 99);

INSERT INTO fixture.diagnoses (diagnosis_id, encounter_id, icd10_code)
VALUES (1, 1, 'A10'), (2, 1, '  '), (3, 99, 'A10'), (4, 99, NULL);
INSERT INTO fixture.procedures (procedure_id, encounter_id, cpt_code)
VALUES (1, 1, '00001'), (2, 1, NULL), (3, 99, '00001'), (4, 99, '  ');
