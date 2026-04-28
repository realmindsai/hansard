-- web/db/migrations/001_api_extraction_schema.sql
-- Idempotent additive schema for API-extraction pipeline.
-- Phase 1a step 1 of docs/superpowers/specs/2026-04-28-api-extraction-pipeline-design.md
--
-- OPERATIONAL NOTE: speeches and speakers on totoro production are owned by
-- the postgres superuser, NOT the hansard_svc service role. Run migrations as:
--     sudo -n -u postgres psql -p 5433 -d hansard -f <this-file>
-- Day-to-day app DML continues to use hansard_svc. Discovered during the
-- first migration run; future migrations targeting these tables need the same.
BEGIN;

-- speeches: enrich with API-derived fields
ALTER TABLE speeches
    ADD COLUMN IF NOT EXISTS api_uuid           TEXT,
    ADD COLUMN IF NOT EXISTS api_doc_index      INTEGER,
    ADD COLUMN IF NOT EXISTS speaker_formal     TEXT,
    ADD COLUMN IF NOT EXISTS speaker_party      TEXT,
    ADD COLUMN IF NOT EXISTS speaker_electorate TEXT,
    ADD COLUMN IF NOT EXISTS house              TEXT,
    ADD COLUMN IF NOT EXISTS time_of_day        TEXT,
    ADD COLUMN IF NOT EXISTS activity_type      TEXT,
    ADD COLUMN IF NOT EXISTS debate_title       TEXT,
    ADD COLUMN IF NOT EXISTS external_url       TEXT,
    ADD COLUMN IF NOT EXISTS pdf_url            TEXT,
    ADD COLUMN IF NOT EXISTS raw_html_path      TEXT,
    ADD COLUMN IF NOT EXISTS fetched_at         TIMESTAMPTZ;

-- speeches.source_method: mark legacy rows BEFORE setting the new default
ALTER TABLE speeches ADD COLUMN IF NOT EXISTS source_method TEXT;
UPDATE speeches SET source_method = 'sqlite_migration_legacy' WHERE source_method IS NULL;
ALTER TABLE speeches ALTER COLUMN source_method SET DEFAULT 'api';

-- stable identity for idempotent upsert (only api-sourced rows)
CREATE UNIQUE INDEX IF NOT EXISTS uq_speeches_date_position
    ON speeches (date, sequence_id) WHERE source_method = 'api';

-- speakers: enrich
ALTER TABLE speakers
    ADD COLUMN IF NOT EXISTS formal_name TEXT,
    ADD COLUMN IF NOT EXISTS party       TEXT,
    ADD COLUMN IF NOT EXISTS electorate  TEXT,
    ADD COLUMN IF NOT EXISTS houses      TEXT[];

-- resume + audit table
CREATE TABLE IF NOT EXISTS extraction_log (
    sitting_date     DATE PRIMARY KEY,
    enumerated_at    TIMESTAMPTZ,
    pages_total      INTEGER,
    speech_count     INTEGER,
    detail_fetched   INTEGER,
    completed        BOOLEAN DEFAULT FALSE,
    last_error       TEXT,
    last_attempt_at  TIMESTAMPTZ,
    attempt_count    INTEGER DEFAULT 0
);

COMMIT;
