-- 004_ask_answer_cache.sql — cache /ask answers (hansard-rv9)
--
-- Run as:  sudo -n -u postgres psql -p 5433 -d hansard -f 004_ask_answer_cache.sql
--
-- The Ask page regenerated on every load, so the back button, a refresh, or two
-- people opening the same shared link each bought a separate LLM answer — and
-- each could get different wording for the same question.
--
-- Keyed on (question_key, corpus_fingerprint) so answers retire automatically
-- when new speeches land, rather than outliving the evidence they cite.

CREATE TABLE IF NOT EXISTS ask_answers (
    id                 bigserial PRIMARY KEY,
    question_key       text NOT NULL,   -- normalised: trimmed, collapsed, casefolded
    question           text NOT NULL,   -- as the user typed it, for display/debugging
    corpus_fingerprint text NOT NULL,   -- speech count + max date at generation time
    answer             text NOT NULL,   -- plain text; markup is applied at render
    citations_html     text,
    created_at         timestamptz NOT NULL DEFAULT now(),
    UNIQUE (question_key, corpus_fingerprint)
);

CREATE INDEX IF NOT EXISTS idx_ask_answers_lookup
    ON ask_answers (question_key, corpus_fingerprint);

-- Keep it off the spinning tank mirror (see CLAUDE.md storage note).
ALTER TABLE ask_answers SET TABLESPACE nvme;
ALTER INDEX ask_answers_pkey SET TABLESPACE nvme;
ALTER INDEX ask_answers_question_key_corpus_fingerprint_key SET TABLESPACE nvme;
ALTER INDEX idx_ask_answers_lookup SET TABLESPACE nvme;

GRANT SELECT, INSERT, UPDATE, DELETE ON ask_answers TO hansard_svc;
GRANT USAGE, SELECT ON SEQUENCE ask_answers_id_seq TO hansard_svc;
