# HealthTech Analytics Lab Brief

## Instructions

HealthTech Analytics provides analytics to a network of hospitals. Its clinical system is a normalized transactional database: excellent at recording care, but unsuitable for the monthly reports leadership demands.

Dr. Efua Mensah, Director of Clinical Informatics, has approved a separate reporting layer and needs someone to design and build it. The work is not merely to write four SQL queries. It requires:

- Deciding what a reporting layer should look like when the source system was not designed to answer these questions quickly.
- Proving that the design remains usable during a leadership meeting.

## Background

The clinical system records patients, providers, encounters, diagnoses, procedures, and billing. It records care accurately, one transaction at a time, but it does not efficiently answer questions such as, "How busy was Cardiology in March?"

### System Scale

- Approximately 500,000 encounters over two years.
- Approximately 40,000 patients.
- A few hundred providers.

### Growth

The system grows by roughly 20% per year. The design must remain usable at next year's scale.

### Technology Stack

- PostgreSQL for both the clinical system and the reporting layer.

### Team Considerations

- Some team members want to add indexes to the clinical database.
- Others want to move everything to MongoDB.
- Dr. Mensah wants a professional assessment of both approaches.

## Problem Statement

Every report requested by leadership places significant load on the clinical database, creating a patient-care risk. The DBA therefore blocks analyst access during business hours. Leadership has approved a separate reporting layer on the condition that the clinical database is never touched.

A previous contractor delivered an unreadable stored-procedure-based solution. Dr. Mensah cancelled the contract rather than approve it. The budget for this engagement was established after that decision reached the board.

A readmission penalty begins in the next fiscal year, and the team currently cannot calculate a readmission rate in under an hour.

### Required Questions

Leadership needs answers quickly enough to retrieve them during a meeting:

1. **Specialty activity**
   - How busy is each specialty, month by month?
   - Report encounter volumes and distinct patient counts by visit type: outpatient, inpatient, and emergency.

2. **Condition and treatment combinations**
   - What are the common diagnosis-and-procedure combinations across the network?

3. **Patient readmissions**
   - Which specialties have the highest readmission rates?
   - Define a readmission as a discharge followed by a new encounter for the same patient within 30 days.
   - Identify any weaknesses or ambiguities in this definition.

4. **Revenue**
   - What revenue comes from each specialty by month?
   - Source the answer from billing data.

The reporting layer must also support a documented refresh schedule and be understandable from a diagram and rationale. It must not depend on one analyst as an undocumented "black box."

## Resources Provided

The clinical extract includes:

- A PostgreSQL schema and CSV data.
- Patients, providers, specialties, departments, encounters, diagnoses, procedures, and billing.
- A load script.

Efua has been told that the extract is "fine," but she distrusts that claim. The data is deliberately messy, with undocumented problems. Finding these issues is part of the assessment; not every apparent problem is a real problem.

The bundle also includes:

- `docker-compose.yml`, which starts PostgreSQL 16 on modest hardware with default settings.
- `.env.example`, which documents the password configuration required in your own `.env` file.
- `README.md`, which explains how to load the data.
- `scale_up.py`, which expands the CSVs while preserving their structure and types of data problems. Use it to create a scale at which slow designs become observable.

### Measurement Requirements

- Report every timing at the scaled size.
- Use the shared measurement template provided by the program.
- For each measurement, report the median of several warm runs plus one cold run.
- Time all four questions at the script's default scale factor.
- Repeat the measurements at three times the default scale factor to evaluate both next year's growth and beyond.

## Constraints

- Everything must run in PostgreSQL. No new products may be introduced this year.
- The reporting layer must use a separate schema or database on existing infrastructure.
- The clinical database must never be modified or used for analyst reporting.
- The reporting layer must operate independently of bedside systems and clinical database availability.
- Provider department history must be tracked from the beginning of the reporting implementation.
  - Reports for earlier periods must reflect the provider's department at that time, not their current department.
  - The source system currently stores only a provider's current department.
- State how much of the historical provider-department information is recoverable and how much is lost.
  - Explain the recovery method and provide a confidence level.
  - Do not substitute an unsupported guess.

## Deliverables

### 1. Written Diagnosis

- Answer all four questions against the current clinical schema.
- Record timings and compare them at both required scales.
- Produce a findings memo that:
  - Lists every identified problem.
  - Describes how it was detected.
  - Explains its impact.
  - Ranks findings by risk.

### 2. Working Reporting Layer

Provide:

- An ERD of the source system and the proposed reporting design.
- PostgreSQL DDL.
- Load logic and refresh behavior.
- Re-answers to all four questions using the reporting layer.
- Timings at both required scales.
- Explanations suitable for a smart reader who is not a database administrator.

### 3. Decision Notes

Produce 3–6 architecture decision records (ADRs) covering:

- What each row in the central reporting table represents.
- How diagnosis-procedure many-to-many relationships are handled.
- What values or aggregates are pre-computed.
- How provider department history is tracked.

Also provide a NoSQL memo that explains:

- Which workloads are suitable for a document or key-value store.
- Why the remaining workloads should stay relational.

### 4. One-Page Memo to Dr. Mensah

Write in plain business language, without jargon. Include:

- What was built.
- Whether success criteria were met.
- Significant findings.
- A clear recommendation.
- What could not be verified.

### 5. Improvement Beyond the Brief

Design and implement one additional improvement that is not specified in the brief.

- Explain how it benefits Efua or her team.
- Estimate or demonstrate its value in operational or clinical terms.

## Rubric

| Criterion | Assessment | Weight |
| --- | --- | ---: |
| **Analyze** | Assess data diagnosis. Good work proves schema limitations with real timings and identifies misleading or unresolved problems, ranked by risk. | 20% |
| **Apply / Create** | Assess the reporting layer. Good work defends alternatives, answers all four questions within the latency budget, measures both required scales, leaves the source untouched, and implements working refreshes. | 20% |
| **Evaluate** | Assess reasoning. Good work names and defends every major decision, provides an honest provider-history recoverability assessment, and includes a defensible NoSQL memo. | 20% |
| **Evaluate / Create** | Assess the client memo. Good work is actionable without a follow-up meeting, uses Dr. Mensah's language, and clearly states the relevant caveats. | 20% |
| **Evaluate / Create** | Assess the improvement beyond the brief. Good work solves a real problem for Efua or her team and demonstrates that the improvement has measurable value in their terms. | 20% |