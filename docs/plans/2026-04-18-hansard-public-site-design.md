# Hansard Public Site — Design

**Date**: 2026-04-18  
**Status**: Approved

## Overview

A public-facing website over the Victorian Hansard database. Primary entry point is browsing by MP (speaker-first), with a hybrid search overlay and RAG synthesis panel for natural language queries.

## Architecture

```
Browser
  ↕ HTMX (partial page swaps)
FastAPI + Jinja2
  ├── Postgres + pgvector  (structured data + embeddings)
  ├── BGE embedding service (port 8080, already running)
  └── qwen3:4b via ollama  (RAG synthesis, already running)
```

FastAPI owns all concerns: structured browsing, hybrid search, and RAG synthesis. Nginx sits in front as reverse proxy and static file server. No additional services beyond what is already running.

The existing `hansard` Python package continues to handle parsing and processing. An embed step is added at the end of the pipeline to push chunks into pgvector.

## Data Model

### `speeches` (migrated from SQLite `texts`)
```
id, speaker, text, date, section_header, page_header,
filename, page_no, sequence_id, label, external_page
```

### `speakers` (normalized, derived on ingest)
```
id, name (canonical), aliases[], first_seen, last_seen, speech_count
```
Speaker names normalized on ingest (lowercase + strip) to enable reliable lookup without manual curation.

### `chunks` (pgvector)
```
id, speech_id (FK → speeches), chunk_index, chunk_text,
embedding vector(1024), tsv tsvector, metadata JSONB
```
Each speech chunked at ~512 tokens with 50-token overlap. `metadata` carries `speaker`, `date`, `section_header`, `filename` for filtered search. Hybrid search runs against this table; results resolve to parent `speeches` rows.

Existing `processed_files` and `llm_decisions` tables carry over unchanged.

## Pages

### Home
Searchable MP grid. Cards show name, active date range, speech count. Live HTMX name filter, sortable by activity. Search overlay accessible from top-right.

### MP Profile
Stats bar: total speeches, date range, top sections. Chronological paginated speech list with section labels and dates. "Ask about [MP]" opens RAG panel scoped to that speaker.

### Debate View
Single `section_header` + date. All speakers in sequence, turns collapsible. Linked from speech items on MP profile and search results.

### Search Overlay (any page)
Hybrid search box. Results show speaker + section + date + snippet. Click navigates to debate view at that position.

### RAG Panel (slide-in)
Natural language question → synthesised answer from qwen3:4b + cited speech excerpts with links to debate view. Optionally scoped to one MP.

## RAG Pipeline

**Ingest** (runs after `hansard process`):
```
speech → chunk (512 tok, 50 overlap)
  → BGE embed (port 8080, batch 32)
  → INSERT into chunks (embedding + tsv)
```
Idempotent: DELETE existing chunks for `speech_id` before INSERT.

**Query**:
```
question [+ optional speaker filter]
  → embed question (BGE)
  → parallel:
      vector search  (pgvector <=>, top 40)
      FTS search     (plainto_tsquery on tsv, top 40)
  → RRF merge (k=60) → top 10 chunks
  → fetch parent speeches (full text)
  → qwen3:4b: answer with citations, stream via SSE
```

Speaker filter: `WHERE metadata->>'speaker' ILIKE %name%` before RRF.

**Rate limiting**: token bucket, 1 RAG request per 5s per IP (in-memory).

## Hybrid Search Implementation

Lifted directly from kb-mcp. RRF formula: `score = sum(1 / (60 + rank))` across vector and FTS result lists. Results appearing in both lists are boosted. Avoids score-scale incompatibility between cosine similarity and ts_rank.

## Out of Scope

- Authentication / user accounts
- Speaker photo or external profile data
- Bill/legislation linking
- Mobile-native app
