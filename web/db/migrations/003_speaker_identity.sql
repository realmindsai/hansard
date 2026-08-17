-- 003_speaker_identity.sql — canonical speaker identity + party timeline (hansard-ggo)
--
-- NOTE: tables here are owned by `postgres`, not `hansard_svc`, so run this as:
--   sudo -n -u postgres psql -p 5433 -d hansard -f 003_speaker_identity.sql
-- (see the header of 001_api_extraction_schema.sql).
--
-- Background: speakers.name was lower(trim(speeches.speaker)), so every spelling
-- variant became its own person — "David Limbrick" vs "David Limbrick
-- (Libertarian)", straight vs curly apostrophes — and the suffixed variants
-- carried a NULL party, which is why those rows also showed a blank party.
-- Display casing was then reconstructed with Jinja's `title` filter, producing
-- "Bev Mcarthur" from a source that already said "Bev McArthur".
--
-- speakers.name stays the lowercase canonical key (it is the join key used by
-- the search and speaker routes); display_name carries the verbatim spelling.

ALTER TABLE speakers ADD COLUMN IF NOT EXISTS display_name text;

-- Comparable activity metric (hansard-ws5). Ranking members by raw speech count
-- mostly ranks longevity and whether they held a speaking-heavy office, so store
-- the number of sitting days the member actually spoke on and the rate, and let
-- the UI lead with the rate.
ALTER TABLE speakers ADD COLUMN IF NOT EXISTS sitting_days integer;
ALTER TABLE speakers ADD COLUMN IF NOT EXISTS speeches_per_sitting_day numeric(10,2);

-- Canonical join key on speeches. Every query previously joined
-- `lower(s.speaker) = sp.name`, which only worked while speakers.name WAS
-- lower(speaker); now that speakers.name is canonical, a raw-lowercase join
-- would silently return NULL party/electorate for every spelling variant.
-- Populated by hansard.names.canonical_key (not a generated column, because the
-- canonicalisation includes an explicit name-alias map that SQL cannot express).
ALTER TABLE speeches ADD COLUMN IF NOT EXISTS speaker_key text;
CREATE INDEX IF NOT EXISTS idx_speeches_speaker_key ON speeches (speaker_key);
ALTER INDEX idx_speeches_speaker_key SET TABLESPACE nvme;

-- Party history per person. A member who genuinely changed party (Somyurek:
-- ALP -> IND -> DLP; Fowles, Cheeseman, Vaghela: ALP -> IND; Finn: LIB -> IND
-- -> DLP) gets one row per party, so the record keeps the change instead of
-- flattening it to a single "current party" value.
CREATE TABLE IF NOT EXISTS speaker_parties (
    name         text    NOT NULL,
    party        text    NOT NULL,
    first_seen   text,
    last_seen    text,
    speech_count integer NOT NULL DEFAULT 0,
    PRIMARY KEY (name, party)
);

CREATE INDEX IF NOT EXISTS idx_speaker_parties_name  ON speaker_parties (name);
CREATE INDEX IF NOT EXISTS idx_speaker_parties_party ON speaker_parties (party);

-- Keep new objects off the spinning tank mirror (see CLAUDE.md storage note).
ALTER TABLE speaker_parties SET TABLESPACE nvme;
ALTER INDEX speaker_parties_pkey SET TABLESPACE nvme;
ALTER INDEX idx_speaker_parties_name SET TABLESPACE nvme;
ALTER INDEX idx_speaker_parties_party SET TABLESPACE nvme;

GRANT SELECT, INSERT, UPDATE, DELETE ON speaker_parties TO hansard_svc;
