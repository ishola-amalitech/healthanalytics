-- Initialize the local clinical fixture from the read-only resource mount.
-- Run from /lab/extract with psql --single-transaction. The supplied schema
-- file begins with DROP SCHEMA, so guard it before including either file.
\set ON_ERROR_STOP on
-- Serialize this bootstrap so a second run checks after the first commits.
SELECT pg_advisory_xact_lock(hashtextextended('healthanalytics.clinical.bootstrap', 0));

DO $guard$
BEGIN
    IF to_regnamespace('clinical') IS NOT NULL THEN
        RAISE EXCEPTION 'clinical already exists. Inspect the existing lab fixture before reloading.';
    END IF;
END;
$guard$;

\i schema.sql
\i load.sql
