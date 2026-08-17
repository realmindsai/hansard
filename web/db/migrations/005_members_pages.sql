-- 005_members_pages.sql
-- Members index + profile redesign (spec: 2026-08-18-members-pages-design.md).
-- Run as postgres (tables in this DB are postgres-owned, see 001 header):
--   sudo -n -u postgres psql -p 5433 -d hansard -f 005_members_pages.sql
-- AFTER running: re-audit tablespaces (CLAUDE.md "Storage" section) — expect
-- every public relation on nvme.

ALTER TABLE speakers ADD COLUMN IF NOT EXISTS is_current BOOLEAN;
ALTER TABLE speakers ADD COLUMN IF NOT EXISTS house_sitting_days INTEGER;
ALTER TABLE speakers ADD COLUMN IF NOT EXISTS portrait BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE speakers ADD COLUMN IF NOT EXISTS pov_url TEXT;

-- Observed role ranges: first/last speech delivered while holding the title.
CREATE TABLE IF NOT EXISTS speaker_roles (
    speaker_key  TEXT NOT NULL,
    role         TEXT NOT NULL,
    first_seen   TEXT NOT NULL,
    last_seen    TEXT NOT NULL,
    speech_count INTEGER NOT NULL,
    PRIMARY KEY (speaker_key, role)
);

-- One row per recorded interjection. interjector_key NULL = anonymous
-- ("Members interjecting") or unresolved name; kept for audit, excluded
-- from network aggregates.
CREATE TABLE IF NOT EXISTS interjections (
    id              BIGSERIAL PRIMARY KEY,
    speech_id       BIGINT NOT NULL REFERENCES speeches (id) ON DELETE CASCADE,
    target_key      TEXT NOT NULL,
    interjector_key TEXT,
    interjector_raw TEXT NOT NULL,
    date            TEXT NOT NULL,
    section_header  TEXT
);
CREATE INDEX IF NOT EXISTS idx_interjections_target ON interjections (target_key);
CREATE INDEX IF NOT EXISTS idx_interjections_interjector ON interjections (interjector_key);
CREATE INDEX IF NOT EXISTS idx_interjections_speech ON interjections (speech_id);

-- Precomputed per-year speech counts; replaces the per-request GROUP BY
-- over all speeches that the homepage sparklines used to run.
CREATE TABLE IF NOT EXISTS speaker_year_counts (
    speaker_key TEXT NOT NULL,
    year        INTEGER NOT NULL,
    n           INTEGER NOT NULL,
    PRIMARY KEY (speaker_key, year)
);

GRANT SELECT, INSERT, UPDATE, DELETE ON speaker_roles, interjections, speaker_year_counts TO hansard_svc;
GRANT USAGE, SELECT ON SEQUENCE interjections_id_seq TO hansard_svc;
