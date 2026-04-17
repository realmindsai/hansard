-- Hansard public site schema
-- Requires pgvector extension

CREATE EXTENSION IF NOT EXISTS vector;

-- ---------------------------------------------------------------------------
-- speeches
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS speeches (
    id             BIGSERIAL PRIMARY KEY,
    speaker        TEXT,
    text           TEXT NOT NULL,
    date           TEXT,
    section_header TEXT,
    page_header    TEXT,
    filename       TEXT,
    page_no        INTEGER,
    sequence_id    INTEGER,
    label          TEXT,
    external_page  TEXT
);

CREATE INDEX IF NOT EXISTS idx_speeches_speaker  ON speeches (speaker);
CREATE INDEX IF NOT EXISTS idx_speeches_date     ON speeches (date);
CREATE INDEX IF NOT EXISTS idx_speeches_filename ON speeches (filename);

-- ---------------------------------------------------------------------------
-- speakers
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS speakers (
    id           BIGSERIAL PRIMARY KEY,
    name         TEXT UNIQUE NOT NULL,
    first_seen   TEXT,
    last_seen    TEXT,
    speech_count INTEGER DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_speakers_name ON speakers (name text_pattern_ops);

-- ---------------------------------------------------------------------------
-- chunks  (speech text split for embedding + full-text search)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS chunks (
    id          BIGSERIAL PRIMARY KEY,
    speech_id   BIGINT NOT NULL REFERENCES speeches (id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    chunk_text  TEXT NOT NULL,
    embedding   vector(1024),
    tsv         tsvector GENERATED ALWAYS AS (to_tsvector('english', chunk_text)) STORED,
    metadata    JSONB DEFAULT '{}',
    UNIQUE (speech_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS idx_chunks_speech_id ON chunks (speech_id);

-- HNSW index for fast approximate nearest-neighbour on embeddings
CREATE INDEX IF NOT EXISTS idx_chunks_embedding
    ON chunks USING hnsw (embedding vector_cosine_ops) WHERE embedding IS NOT NULL;

-- GIN index for full-text search
CREATE INDEX IF NOT EXISTS idx_chunks_tsv
    ON chunks USING gin (tsv);
