# Hansard Public Site Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Public FastAPI + HTMX website over Victorian Hansard data with speaker-first browsing, hybrid search, and RAG synthesis.

**Architecture:** FastAPI + Jinja2/HTMX frontend; Postgres 17 + pgvector on localhost:5433 for structured data and embeddings; BGE embedding service on localhost:8080; qwen3:4b via ollama for RAG synthesis.

**Tech Stack:** Python/uv, FastAPI, Jinja2, HTMX (CDN), psycopg2, pgvector, tiktoken, httpx, llm + llm-ollama

**Conventions:**
- All code lives in `site/` subdirectory of the hansard repo
- Postgres: db=`hansard`, user=`hansard_svc`, port=5433
- BGE model: `bge-large-en-v1.5`, 1024 dims, endpoint `http://localhost:8080/v1/embeddings`
- LLM model name in llm library: `qwen3:4b`
- Run all commands from `/tank/code/hansard`
- Use `uv run` prefix for all python/pytest commands

---

### Task 1: Database + Schema

**Goal:** Create `hansard` Postgres database with `speeches`, `speakers`, and `chunks` tables.

**Files:**
- Create: `site/db/schema.sql`
- Create: `site/db/setup_db.sh`

**Step 1: Write schema.sql**

```sql
-- site/db/schema.sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS speeches (
    id              BIGSERIAL PRIMARY KEY,
    speaker         TEXT,
    text            TEXT NOT NULL,
    date            TEXT,
    section_header  TEXT,
    page_header     TEXT,
    filename        TEXT,
    page_no         INTEGER,
    sequence_id     INTEGER,
    label           TEXT,
    external_page   TEXT
);

CREATE INDEX IF NOT EXISTS idx_speeches_speaker  ON speeches (speaker);
CREATE INDEX IF NOT EXISTS idx_speeches_date     ON speeches (date);
CREATE INDEX IF NOT EXISTS idx_speeches_filename ON speeches (filename);

CREATE TABLE IF NOT EXISTS speakers (
    id           BIGSERIAL PRIMARY KEY,
    name         TEXT UNIQUE NOT NULL,
    first_seen   TEXT,
    last_seen    TEXT,
    speech_count INTEGER DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_speakers_name ON speakers (name text_pattern_ops);

CREATE TABLE IF NOT EXISTS chunks (
    id          BIGSERIAL PRIMARY KEY,
    speech_id   BIGINT REFERENCES speeches(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    chunk_text  TEXT NOT NULL,
    embedding   vector(1024),
    tsv         tsvector GENERATED ALWAYS AS (to_tsvector('english', chunk_text)) STORED,
    metadata    JSONB DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_chunks_speech_id ON chunks (speech_id);
CREATE INDEX IF NOT EXISTS idx_chunks_embedding ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS idx_chunks_tsv       ON chunks USING gin (tsv);
```

**Step 2: Write setup_db.sh**

```bash
#!/usr/bin/env bash
# site/db/setup_db.sh
set -e
PGPORT=5433

sudo -u postgres psql -p $PGPORT <<'SQL'
DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'hansard_svc') THEN
    CREATE ROLE hansard_svc LOGIN PASSWORD 'hansard_dev';
  END IF;
END$$;

SELECT 'CREATE DATABASE hansard OWNER hansard_svc'
  WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'hansard')\gexec
SQL

sudo -u postgres psql -p $PGPORT -d hansard -f site/db/schema.sql
sudo -u postgres psql -p $PGPORT -d hansard -c "GRANT ALL ON ALL TABLES IN SCHEMA public TO hansard_svc;"
sudo -u postgres psql -p $PGPORT -d hansard -c "GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO hansard_svc;"
echo "Done."
```

**Step 3: Run setup**

```bash
chmod +x site/db/setup_db.sh && bash site/db/setup_db.sh
```

Expected: `Done.` with no errors.

**Step 4: Verify**

```bash
sudo -u postgres psql -p 5433 -d hansard -c '\dt'
```

Expected: tables `speeches`, `speakers`, `chunks` listed.

**Step 5: Commit**

```bash
git add site/db/
git commit -m "feat: add hansard postgres schema"
```

---

### Task 2: SQLite → Postgres Migration

**Goal:** Migrate all records from existing SQLite `texts` table into `speeches` and populate `speakers`.

**Files:**
- Create: `site/db/migrate.py`

**Step 1: Write migration script**

```python
#!/usr/bin/env python3
# site/db/migrate.py
"""Migrate hansard SQLite -> Postgres speeches + speakers tables."""
import sqlite3
import psycopg2
from psycopg2.extras import execute_values

SQLITE_PATH = "parliament_hansard.db"
PG_DSN = "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev"
BATCH = 5000


def migrate():
    sq = sqlite3.connect(SQLITE_PATH)
    sq.row_factory = sqlite3.Row
    pg = psycopg2.connect(PG_DSN)

    rows = sq.execute("""
        SELECT text, current_speaker, date, section_header, page_header,
               filename, page_no, sequence_id, label, external_page
        FROM texts ORDER BY rowid
    """).fetchall()

    print(f"Migrating {len(rows):,} rows...")

    with pg.cursor() as cur:
        cur.execute("TRUNCATE speeches, speakers, chunks RESTART IDENTITY CASCADE")

        for i in range(0, len(rows), BATCH):
            batch = rows[i:i + BATCH]
            execute_values(cur, """
                INSERT INTO speeches
                  (text, speaker, date, section_header, page_header,
                   filename, page_no, sequence_id, label, external_page)
                VALUES %s
            """, [
                (r["text"], r["current_speaker"], r["date"], r["section_header"],
                 r["page_header"], r["filename"], r["page_no"], r["sequence_id"],
                 r["label"], r["external_page"])
                for r in batch
            ])
            print(f"  {min(i + BATCH, len(rows)):,}/{len(rows):,}", end="\r")

        print("\nBuilding speakers...")
        cur.execute("""
            INSERT INTO speakers (name, first_seen, last_seen, speech_count)
            SELECT
                lower(trim(speaker)),
                min(date),
                max(date),
                count(*)
            FROM speeches
            WHERE speaker IS NOT NULL AND trim(speaker) != ''
            GROUP BY lower(trim(speaker))
        """)

    pg.commit()
    sq.close()
    pg.close()
    print("Migration complete.")


if __name__ == "__main__":
    migrate()
```

**Step 2: Install psycopg2**

```bash
uv add psycopg2-binary --optional site
```

Or add to `pyproject.toml` under a `[project.optional-dependencies]` `site` group and run `uv sync --extra site`.

**Step 3: Run migration** (needs the SQLite db to exist)

```bash
uv run python site/db/migrate.py
```

Expected: `Migration complete.` — takes 30-120s depending on db size.

**Step 4: Verify counts match**

```bash
# SQLite count
uv run python -c "import sqlite3; c=sqlite3.connect('parliament_hansard.db'); print(c.execute('SELECT count(*) FROM texts').fetchone())"

# Postgres count
sudo -u postgres psql -p 5433 -d hansard -c "SELECT count(*) FROM speeches; SELECT count(*) FROM speakers;"
```

Expected: speech count matches SQLite; speakers count is the number of unique speakers.

**Step 5: Commit**

```bash
git add site/db/migrate.py
git commit -m "feat: sqlite to postgres migration script"
```

---

### Task 3: Embedding Pipeline

**Goal:** Chunk each speech and store embeddings in `chunks` table.

**Files:**
- Create: `site/db/embed.py`

**Step 1: Add dependencies**

Add to `pyproject.toml` site extras:
```toml
[project.optional-dependencies]
site = [
    "psycopg2-binary",
    "tiktoken",
    "httpx",
    "fastapi",
    "jinja2",
    "uvicorn",
    "python-dotenv",
]
```

Run: `uv sync --extra site`

**Step 2: Write embed.py**

```python
#!/usr/bin/env python3
# site/db/embed.py
"""Chunk speeches and store embeddings in chunks table."""
import httpx
import psycopg2
from psycopg2.extras import execute_values
import tiktoken
from typing import Iterator

PG_DSN = "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev"
EMBED_URL = "http://localhost:8080/v1/embeddings"
EMBED_MODEL = "bge-large-en-v1.5"
MAX_TOKENS = 512
OVERLAP = 50
BATCH_SIZE = 32


def chunk_text(text: str, enc) -> list[str]:
    tokens = enc.encode(text)
    chunks = []
    start = 0
    while start < len(tokens):
        end = min(start + MAX_TOKENS, len(tokens))
        chunks.append(enc.decode(tokens[start:end]))
        if end == len(tokens):
            break
        start = end - OVERLAP
    return chunks or [text]


def embed_batch(texts: list[str], client: httpx.Client) -> list[list[float]]:
    resp = client.post(EMBED_URL, json={"model": EMBED_MODEL, "input": texts}, timeout=60)
    resp.raise_for_status()
    return [item["embedding"] for item in resp.json()["data"]]


def embed_all():
    pg = psycopg2.connect(PG_DSN)
    enc = tiktoken.get_encoding("cl100k_base")

    with pg.cursor() as cur:
        cur.execute("SELECT id, text, speaker, date, section_header, filename FROM speeches")
        rows = cur.fetchall()

    print(f"Embedding {len(rows):,} speeches...")
    pending = []  # (speech_id, chunk_index, chunk_text, metadata)

    for speech_id, text, speaker, date, section, filename in rows:
        if not text:
            continue
        for i, chunk in enumerate(chunk_text(text or "", enc)):
            pending.append((speech_id, i, chunk, {
                "speaker": speaker, "date": date,
                "section_header": section, "filename": filename
            }))

    print(f"  {len(pending):,} chunks total")

    with psycopg2.connect(PG_DSN) as pg2:
        with pg2.cursor() as cur:
            cur.execute("TRUNCATE chunks RESTART IDENTITY")
            with httpx.Client() as client:
                for i in range(0, len(pending), BATCH_SIZE):
                    batch = pending[i:i + BATCH_SIZE]
                    texts = [c[2] for c in batch]
                    embeddings = embed_batch(texts, client)
                    execute_values(cur, """
                        INSERT INTO chunks (speech_id, chunk_index, chunk_text, embedding, metadata)
                        VALUES %s
                    """, [
                        (b[0], b[1], b[2], str(emb), b[3])
                        for b, emb in zip(batch, embeddings)
                    ])
                    if i % (BATCH_SIZE * 10) == 0:
                        print(f"  {i:,}/{len(pending):,}", end="\r")
                        pg2.commit()
        pg2.commit()

    print("\nEmbedding complete.")


if __name__ == "__main__":
    embed_all()
```

**Step 3: Run embed pipeline** (slow — ~30min for large db at 6.5 embeds/sec)

```bash
uv run python site/db/embed.py
```

Expected: `Embedding complete.`

**Step 4: Verify**

```bash
sudo -u postgres psql -p 5433 -d hansard -c "SELECT count(*) FROM chunks WHERE embedding IS NOT NULL;"
```

Expected: non-zero count.

**Step 5: Commit**

```bash
git add site/db/embed.py
git commit -m "feat: speech chunking and BGE embedding pipeline"
```

---

### Task 4: Hybrid Search Module

**Goal:** Implement vector + FTS hybrid search with RRF merge, speaker filter support.

**Files:**
- Create: `site/app/search.py`
- Create: `tests/site/test_search.py`

**Step 1: Write failing test**

```python
# tests/site/test_search.py
import pytest
from site.app.search import hybrid_search, embed_query

def test_embed_query_returns_vector():
    vec = embed_query("housing affordability")
    assert isinstance(vec, list)
    assert len(vec) == 1024
    assert all(isinstance(v, float) for v in vec)

def test_hybrid_search_returns_results(pg_conn):
    results = hybrid_search(pg_conn, "housing affordability", limit=5)
    assert isinstance(results, list)
    assert len(results) <= 5
    for r in results:
        assert "chunk_text" in r
        assert "speech_id" in r
        assert "rrf_score" in r

def test_hybrid_search_speaker_filter(pg_conn):
    results = hybrid_search(pg_conn, "budget", speaker="smith", limit=10)
    for r in results:
        assert "smith" in (r.get("speaker") or "").lower()
```

Add conftest:
```python
# tests/site/conftest.py
import pytest, psycopg2

PG_DSN = "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev"

@pytest.fixture(scope="session")
def pg_conn():
    conn = psycopg2.connect(PG_DSN)
    yield conn
    conn.close()
```

**Step 2: Run to confirm failure**

```bash
uv run pytest tests/site/test_search.py -v
```

Expected: `ModuleNotFoundError: site.app.search`

**Step 3: Implement search.py**

```python
# site/app/search.py
import httpx
import psycopg2.extras

EMBED_URL = "http://localhost:8080/v1/embeddings"
EMBED_MODEL = "bge-large-en-v1.5"
RRF_K = 60


def embed_query(text: str) -> list[float]:
    with httpx.Client() as client:
        resp = client.post(EMBED_URL, json={"model": EMBED_MODEL, "input": [text]}, timeout=30)
        resp.raise_for_status()
        return resp.json()["data"][0]["embedding"]


def hybrid_search(
    conn,
    query: str,
    speaker: str | None = None,
    limit: int = 10,
) -> list[dict]:
    vec = embed_query(query)
    vec_str = "[" + ",".join(str(v) for v in vec) + "]"
    fetch = limit * 4

    speaker_filter = ""
    params_extra = []
    if speaker:
        speaker_filter = "AND metadata->>'speaker' ILIKE %s"
        params_extra = [f"%{speaker}%"]

    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(f"""
            WITH vec AS (
                SELECT id, speech_id, chunk_text, metadata,
                       row_number() OVER (ORDER BY embedding <=> %s::vector) AS rank
                FROM chunks
                WHERE embedding IS NOT NULL {speaker_filter}
                LIMIT %s
            ),
            fts AS (
                SELECT id, speech_id, chunk_text, metadata,
                       row_number() OVER (ORDER BY ts_rank(tsv, plainto_tsquery('english', %s)) DESC) AS rank
                FROM chunks
                WHERE tsv @@ plainto_tsquery('english', %s) {speaker_filter}
                LIMIT %s
            ),
            rrf AS (
                SELECT
                    coalesce(v.speech_id, f.speech_id) AS speech_id,
                    coalesce(v.chunk_text, f.chunk_text) AS chunk_text,
                    coalesce(v.metadata, f.metadata) AS metadata,
                    (CASE WHEN v.rank IS NOT NULL THEN 1.0/(%s + v.rank) ELSE 0 END +
                     CASE WHEN f.rank IS NOT NULL THEN 1.0/(%s + f.rank) ELSE 0 END) AS rrf_score
                FROM vec v
                FULL OUTER JOIN fts f ON v.id = f.id
            )
            SELECT speech_id, chunk_text, metadata,
                   metadata->>'speaker' AS speaker,
                   rrf_score
            FROM rrf
            ORDER BY rrf_score DESC
            LIMIT %s
        """, [vec_str] + params_extra + [fetch, query, query] + params_extra + [fetch, RRF_K, RRF_K, limit])

        return [dict(r) for r in cur.fetchall()]
```

**Step 4: Run tests**

```bash
uv run pytest tests/site/test_search.py -v
```

Expected: all pass (requires chunks table populated from Task 3).

**Step 5: Commit**

```bash
git add site/app/search.py tests/site/
git commit -m "feat: hybrid vector+FTS search with RRF"
```

---

### Task 5: FastAPI App Skeleton

**Goal:** Working FastAPI app with config, DB connection pool, health endpoint, base template.

**Files:**
- Create: `site/app/main.py`
- Create: `site/app/config.py`
- Create: `site/app/db.py`
- Create: `site/app/templates/base.html`
- Create: `site/.env`

**Step 1: Write config.py**

```python
# site/app/config.py
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    pg_dsn: str = "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev"
    embed_url: str = "http://localhost:8080/v1/embeddings"
    embed_model: str = "bge-large-en-v1.5"
    llm_model: str = "qwen3:4b"
    rag_rate_limit_seconds: float = 5.0
    debug: bool = False

    class Config:
        env_file = "site/.env"

settings = Settings()
```

**Step 2: Write db.py**

```python
# site/app/db.py
from contextlib import contextmanager
import psycopg2
import psycopg2.extras
import psycopg2.pool
from .config import settings

_pool = psycopg2.pool.ThreadedConnectionPool(2, 10, settings.pg_dsn)

@contextmanager
def get_conn():
    conn = _pool.getconn()
    try:
        yield conn
    finally:
        _pool.putconn(conn)
```

**Step 3: Write base.html**

```html
<!-- site/app/templates/base.html -->
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{% block title %}Victorian Hansard{% endblock %}</title>
  <script src="https://unpkg.com/htmx.org@1.9.12"></script>
  <link rel="stylesheet" href="/static/style.css">
</head>
<body>
  <nav>
    <a href="/">Victorian Hansard</a>
    <button hx-get="/search/overlay"
            hx-target="#overlay"
            hx-swap="innerHTML">Search</button>
  </nav>
  <div id="overlay"></div>
  <main>{% block content %}{% endblock %}</main>
</body>
</html>
```

**Step 4: Write main.py**

```python
# site/app/main.py
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
from .routers import speakers, debates, search, rag

app = FastAPI(title="Victorian Hansard")
app.mount("/static", StaticFiles(directory="site/app/static"), name="static")

for router in [speakers.router, debates.router, search.router, rag.router]:
    app.include_router(router)

@app.get("/health")
def health():
    return JSONResponse({"status": "ok"})
```

**Step 5: Write failing test**

```python
# tests/site/test_app.py
from fastapi.testclient import TestClient
from site.app.main import app

client = TestClient(app)

def test_health():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
```

**Step 6: Run test**

```bash
uv run pytest tests/site/test_app.py -v
```

Expected: PASS.

**Step 7: Commit**

```bash
git add site/app/ tests/site/test_app.py
git commit -m "feat: fastapi app skeleton with health endpoint"
```

---

### Task 6: Home Page — MP Grid

**Goal:** `/` renders searchable speaker grid; `/speakers` HTMX partial filters live.

**Files:**
- Create: `site/app/routers/speakers.py`
- Create: `site/app/templates/home.html`
- Create: `site/app/templates/partials/speaker_cards.html`

**Step 1: Write router**

```python
# site/app/routers/speakers.py
from fastapi import APIRouter, Request, Query
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from ..db import get_conn
import psycopg2.extras

router = APIRouter()
templates = Jinja2Templates(directory="site/app/templates")


def _fetch_speakers(q: str = "", limit: int = 100) -> list[dict]:
    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT name, first_seen, last_seen, speech_count
                FROM speakers
                WHERE (%s = '' OR name ILIKE %s)
                ORDER BY speech_count DESC
                LIMIT %s
            """, [q, f"%{q}%", limit])
            return [dict(r) for r in cur.fetchall()]


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    speakers = _fetch_speakers()
    return templates.TemplateResponse("home.html", {"request": request, "speakers": speakers})


@router.get("/speakers", response_class=HTMLResponse)
def speakers_partial(request: Request, q: str = Query(default="")):
    speakers = _fetch_speakers(q)
    return templates.TemplateResponse(
        "partials/speaker_cards.html", {"request": request, "speakers": speakers}
    )
```

**Step 2: Write home.html**

```html
<!-- site/app/templates/home.html -->
{% extends "base.html" %}
{% block title %}Victorian Hansard — MPs{% endblock %}
{% block content %}
<h1>Victorian Parliament — Speaker Record</h1>
<input type="search" name="q" placeholder="Filter by name…"
       hx-get="/speakers" hx-trigger="input changed delay:300ms"
       hx-target="#speaker-grid" hx-swap="innerHTML">
<div id="speaker-grid">
  {% include "partials/speaker_cards.html" %}
</div>
{% endblock %}
```

**Step 3: Write speaker_cards.html partial**

```html
<!-- site/app/templates/partials/speaker_cards.html -->
{% for s in speakers %}
<a class="speaker-card" href="/speaker/{{ s.name | urlencode }}">
  <strong>{{ s.name | title }}</strong>
  <span>{{ s.speech_count }} speeches</span>
  <span>{{ s.first_seen }} – {{ s.last_seen }}</span>
</a>
{% else %}
<p>No speakers found.</p>
{% endfor %}
```

**Step 4: Run test**

```bash
uv run pytest tests/site/test_app.py::test_home -v
```

(Add `test_home` that GETs `/` and checks `200` and `speaker-grid` in body.)

**Step 5: Commit**

```bash
git add site/app/routers/speakers.py site/app/templates/
git commit -m "feat: home page with HTMX speaker filter"
```

---

### Task 7: MP Profile Page

**Goal:** `/speaker/{name}` shows stats + paginated speech list + "Ask about [MP]" button.

**Files:**
- Modify: `site/app/routers/speakers.py`
- Create: `site/app/templates/speaker.html`

**Step 1: Add profile route to speakers.py**

```python
@router.get("/speaker/{name}", response_class=HTMLResponse)
def speaker_profile(request: Request, name: str, page: int = Query(default=1)):
    page_size = 50
    offset = (page - 1) * page_size
    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("SELECT * FROM speakers WHERE name = %s", [name.lower()])
            speaker = cur.fetchone()
            if not speaker:
                from fastapi import HTTPException
                raise HTTPException(404, "Speaker not found")

            cur.execute("""
                SELECT id, text, date, section_header, filename, page_no
                FROM speeches
                WHERE lower(speaker) = %s
                ORDER BY date DESC, sequence_id
                LIMIT %s OFFSET %s
            """, [name.lower(), page_size, offset])
            speeches = [dict(r) for r in cur.fetchall()]

    return templates.TemplateResponse("speaker.html", {
        "request": request,
        "speaker": dict(speaker),
        "speeches": speeches,
        "page": page,
        "page_size": page_size,
    })
```

**Step 2: Write speaker.html**

```html
<!-- site/app/templates/speaker.html -->
{% extends "base.html" %}
{% block title %}{{ speaker.name | title }} — Hansard{% endblock %}
{% block content %}
<h1>{{ speaker.name | title }}</h1>
<div class="stats-bar">
  <span>{{ speaker.speech_count }} speeches</span>
  <span>{{ speaker.first_seen }} – {{ speaker.last_seen }}</span>
</div>

<button hx-get="/ask/panel?speaker={{ speaker.name | urlencode }}"
        hx-target="#overlay" hx-swap="innerHTML">
  Ask about {{ speaker.name | title }}
</button>

<ul class="speech-list">
{% for s in speeches %}
  <li>
    <a href="/debate/{{ s.filename | urlencode }}/{{ s.section_header | urlencode }}">
      {{ s.date }} — {{ s.section_header }}
    </a>
    <p>{{ s.text[:200] }}…</p>
  </li>
{% endfor %}
</ul>

<div class="pagination">
  {% if page > 1 %}
    <a href="?page={{ page - 1 }}">← Previous</a>
  {% endif %}
  <a href="?page={{ page + 1 }}">Next →</a>
</div>
{% endblock %}
```

**Step 3: Test**

```bash
uv run pytest tests/site/test_app.py::test_speaker_profile -v
```

(Add test that GETs `/speaker/<known_name>` and checks 200.)

**Step 4: Commit**

```bash
git commit -am "feat: MP profile page with paginated speech list"
```

---

### Task 8: Debate View

**Goal:** `/debate/{filename}/{section}` shows all speeches in a section, collapsible by speaker turn.

**Files:**
- Create: `site/app/routers/debates.py`
- Create: `site/app/templates/debate.html`

**Step 1: Write router**

```python
# site/app/routers/debates.py
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from ..db import get_conn
import psycopg2.extras
from urllib.parse import unquote

router = APIRouter()
templates = Jinja2Templates(directory="site/app/templates")


@router.get("/debate/{filename}/{section}", response_class=HTMLResponse)
def debate_view(request: Request, filename: str, section: str):
    filename = unquote(filename)
    section = unquote(section)
    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT speaker, text, date, page_no, sequence_id
                FROM speeches
                WHERE filename = %s AND section_header = %s
                ORDER BY sequence_id
            """, [filename, section])
            speeches = [dict(r) for r in cur.fetchall()]

    return templates.TemplateResponse("debate.html", {
        "request": request,
        "section": section,
        "date": speeches[0]["date"] if speeches else "",
        "speeches": speeches,
    })
```

**Step 2: Write debate.html**

```html
<!-- site/app/templates/debate.html -->
{% extends "base.html" %}
{% block title %}{{ section }} — Hansard{% endblock %}
{% block content %}
<h1>{{ section }}</h1>
<p class="meta">{{ date }}</p>
{% for s in speeches %}
<details class="speech-turn" {% if loop.first %}open{% endif %}>
  <summary>
    <a href="/speaker/{{ s.speaker | lower | urlencode }}">{{ s.speaker }}</a>
  </summary>
  <p>{{ s.text }}</p>
</details>
{% endfor %}
{% endblock %}
```

**Step 3: Test**

```bash
uv run pytest tests/site/test_app.py::test_debate_view -v
```

**Step 4: Commit**

```bash
git add site/app/routers/debates.py site/app/templates/debate.html
git commit -m "feat: debate view with collapsible speaker turns"
```

---

### Task 9: Search Overlay

**Goal:** `GET /search/overlay` returns search form; `POST /search` runs hybrid search, returns HTMX partial.

**Files:**
- Create: `site/app/routers/search.py`
- Create: `site/app/templates/partials/search_overlay.html`
- Create: `site/app/templates/partials/search_results.html`

**Step 1: Write router**

```python
# site/app/routers/search.py
from fastapi import APIRouter, Request, Form
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from ..search import hybrid_search
from ..db import get_conn

router = APIRouter()
templates = Jinja2Templates(directory="site/app/templates")


@router.get("/search/overlay", response_class=HTMLResponse)
def search_overlay(request: Request):
    return templates.TemplateResponse("partials/search_overlay.html", {"request": request})


@router.post("/search", response_class=HTMLResponse)
def do_search(request: Request, q: str = Form(...), speaker: str = Form(default="")):
    with get_conn() as conn:
        results = hybrid_search(conn, q, speaker=speaker or None, limit=20)
    return templates.TemplateResponse(
        "partials/search_results.html",
        {"request": request, "results": results, "query": q}
    )
```

**Step 2: Write search_overlay.html**

```html
<!-- site/app/templates/partials/search_overlay.html -->
<div class="overlay-panel">
  <button onclick="this.closest('.overlay-panel').remove()">✕</button>
  <form hx-post="/search" hx-target="#search-results" hx-swap="innerHTML">
    <input name="q" type="search" placeholder="Search debates…" autofocus>
    <input name="speaker" type="text" placeholder="Filter by speaker (optional)">
    <button type="submit">Search</button>
  </form>
  <div id="search-results"></div>
</div>
```

**Step 3: Write search_results.html**

```html
<!-- site/app/templates/partials/search_results.html -->
{% for r in results %}
<div class="search-result">
  <a href="/debate/{{ r.metadata.filename | urlencode }}/{{ r.metadata.section_header | urlencode }}">
    <strong>{{ r.speaker | title }}</strong>
    — {{ r.metadata.get('date','') }} — {{ r.metadata.get('section_header','') }}
  </a>
  <p>{{ r.chunk_text[:250] }}…</p>
</div>
{% else %}
<p>No results for "{{ query }}".</p>
{% endfor %}
```

**Step 4: Test**

```bash
uv run pytest tests/site/test_search.py tests/site/test_app.py -v
```

**Step 5: Commit**

```bash
git add site/app/routers/search.py site/app/templates/partials/
git commit -m "feat: hybrid search overlay with HTMX"
```

---

### Task 10: RAG Panel

**Goal:** Slide-in panel that streams a qwen3:4b answer with citations over SSE.

**Files:**
- Create: `site/app/routers/rag.py`
- Create: `site/app/templates/partials/rag_panel.html`

**Step 1: Write rate limiter**

```python
# site/app/rate_limit.py
import time
from collections import defaultdict

_last = defaultdict(float)

def allow(ip: str, interval: float) -> bool:
    now = time.time()
    if now - _last[ip] < interval:
        return False
    _last[ip] = now
    return True
```

**Step 2: Write rag.py**

```python
# site/app/routers/rag.py
from fastapi import APIRouter, Request, Form
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from ..search import hybrid_search, embed_query
from ..db import get_conn
from ..config import settings
from ..rate_limit import allow
import llm
import json

router = APIRouter()
templates = Jinja2Templates(directory="site/app/templates")


@router.get("/ask/panel", response_class=HTMLResponse)
def ask_panel(request: Request, speaker: str = ""):
    return templates.TemplateResponse(
        "partials/rag_panel.html",
        {"request": request, "speaker": speaker}
    )


@router.post("/ask")
def ask(request: Request, q: str = Form(...), speaker: str = Form(default="")):
    ip = request.client.host
    if not allow(ip, settings.rag_rate_limit_seconds):
        return HTMLResponse("<p>Rate limited — please wait a few seconds.</p>", status_code=429)

    with get_conn() as conn:
        chunks = hybrid_search(conn, q, speaker=speaker or None, limit=10)

    context = "\n\n".join(
        f"[{c['speaker'] or 'Unknown'}, {c['metadata'].get('date','')}]: {c['chunk_text']}"
        for c in chunks
    )
    prompt = f"""You are analysing Victorian parliamentary Hansard records.
Answer the following question using ONLY the excerpts below.
For each claim, cite the speaker and date in brackets.
If the excerpts don't contain the answer, say so.

Question: {q}

Excerpts:
{context}

Answer:"""

    def stream():
        model = llm.get_model(settings.llm_model)
        response = model.prompt(prompt)
        yield "data: <div class='rag-answer'>\n\n"
        for chunk in response:
            yield f"data: {json.dumps(chunk)}\n\n"
        yield "data: </div>\n\n"
        yield "data: [DONE]\n\n"
        # Append citations
        citations = "\n".join(
            f"<a href='/debate/{c[\"metadata\"].get(\"filename\",\"\")}/{c[\"metadata\"].get(\"section_header\",\"\")}'>"
            f"{c['speaker']} — {c['metadata'].get('date','')}</a>"
            for c in chunks[:5]
        )
        yield f"data: <div class='citations'>{citations}</div>\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")
```

**Step 3: Write rag_panel.html**

```html
<!-- site/app/templates/partials/rag_panel.html -->
<div class="rag-panel">
  <button onclick="this.closest('.rag-panel').remove()">✕</button>
  <h2>Ask{% if speaker %} about {{ speaker | title }}{% endif %}</h2>
  <form hx-post="/ask" hx-target="#rag-response"
        hx-swap="innerHTML" hx-ext="sse">
    <input type="hidden" name="speaker" value="{{ speaker }}">
    <textarea name="q" placeholder="What did they say about…?"></textarea>
    <button type="submit">Ask</button>
  </form>
  <div id="rag-response"></div>
</div>
```

**Step 4: Run existing tests to ensure no regression**

```bash
uv run pytest tests/site/ -v
```

**Step 5: Commit**

```bash
git add site/app/routers/rag.py site/app/rate_limit.py site/app/templates/partials/rag_panel.html
git commit -m "feat: RAG panel with qwen3 streaming and rate limiting"
```

---

### Task 11: Static CSS

**Goal:** Minimal stylesheet — readable, not ugly, works on mobile.

**Files:**
- Create: `site/app/static/style.css`

```css
/* site/app/static/style.css */
*, *::before, *::after { box-sizing: border-box; }
body { font-family: system-ui, sans-serif; max-width: 1100px; margin: 0 auto; padding: 1rem; color: #1a1a1a; }
nav { display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #ddd; padding-bottom: .5rem; margin-bottom: 1.5rem; }
nav a { font-weight: bold; text-decoration: none; }
h1 { font-size: 1.5rem; }
.stats-bar { display: flex; gap: 1.5rem; color: #555; margin: .5rem 0 1rem; }
#speaker-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 1rem; margin-top: 1rem; }
.speaker-card { display: flex; flex-direction: column; padding: .75rem 1rem; border: 1px solid #ddd; border-radius: 6px; text-decoration: none; color: inherit; }
.speaker-card:hover { border-color: #888; background: #f9f9f9; }
.speaker-card strong { font-size: 1rem; }
.speaker-card span { font-size: .8rem; color: #555; }
.speech-list { list-style: none; padding: 0; }
.speech-list li { border-bottom: 1px solid #eee; padding: .75rem 0; }
.speech-list li p { margin: .25rem 0 0; color: #444; font-size: .9rem; }
details.speech-turn { border-left: 3px solid #ddd; padding-left: 1rem; margin-bottom: .5rem; }
details.speech-turn summary { cursor: pointer; font-weight: 500; }
.overlay-panel, .rag-panel { position: fixed; top: 0; right: 0; height: 100%; width: min(500px, 100%); background: white; box-shadow: -4px 0 20px rgba(0,0,0,.15); padding: 1.5rem; overflow-y: auto; z-index: 100; }
.search-result { border-bottom: 1px solid #eee; padding: .75rem 0; }
.search-result a { font-weight: 500; }
.search-result p { color: #444; font-size: .9rem; margin: .25rem 0 0; }
.rag-answer { line-height: 1.7; }
.citations { margin-top: 1rem; border-top: 1px solid #eee; padding-top: .5rem; font-size: .85rem; }
.citations a { display: block; color: #555; }
.pagination { display: flex; gap: 1rem; margin-top: 1.5rem; }
input[type=search], input[type=text], textarea { width: 100%; padding: .5rem; border: 1px solid #ccc; border-radius: 4px; margin-bottom: .5rem; font-size: 1rem; }
button { padding: .5rem 1rem; border: 1px solid #ccc; border-radius: 4px; cursor: pointer; background: #fff; }
button:hover { background: #f0f0f0; }
```

**Commit:**

```bash
git add site/app/static/style.css
git commit -m "feat: minimal CSS stylesheet"
```

---

### Task 12: Nginx + Service Config

**Goal:** Nginx reverse proxy config and systemd service to run the site.

**Files:**
- Create: `site/hansard.nginx.conf`
- Create: `site/hansard.service`
- Create: `site/run.sh`

**Step 1: Write run.sh**

```bash
#!/usr/bin/env bash
# site/run.sh
cd /tank/code/hansard
exec uv run uvicorn site.app.main:app --host 127.0.0.1 --port 8200 --workers 2
```

**Step 2: Write hansard.nginx.conf**

```nginx
# site/hansard.nginx.conf
server {
    listen 80;
    server_name hansard.totoro.local;  # update for public domain

    location /static/ {
        alias /tank/code/hansard/site/app/static/;
        expires 7d;
    }

    location / {
        proxy_pass http://127.0.0.1:8200;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        # SSE support
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 120s;
    }
}
```

**Step 3: Write hansard.service**

```ini
# site/hansard.service
[Unit]
Description=Hansard Public Site
After=network.target postgresql.service

[Service]
Type=simple
User=dewoller
WorkingDirectory=/tank/code/hansard
ExecStart=/tank/code/hansard/site/run.sh
Restart=on-failure
RestartSec=5s

[Install]
WantedBy=multi-user.target
```

**Step 4: Install service**

```bash
sudo ln -sf /tank/code/hansard/site/hansard.nginx.conf /etc/nginx/sites-enabled/hansard
sudo nginx -t && sudo systemctl reload nginx
sudo ln -sf /tank/code/hansard/site/hansard.service /etc/systemd/system/hansard.service
sudo systemctl daemon-reload && sudo systemctl enable --now hansard
```

**Step 5: Smoke test**

```bash
curl -s http://localhost:8200/health
```

Expected: `{"status":"ok"}`

**Step 6: Commit**

```bash
chmod +x site/run.sh
git add site/hansard.nginx.conf site/hansard.service site/run.sh
git commit -m "feat: nginx config and systemd service"
```

---

## Running Order

1. Task 1 — Schema (no deps)
2. Task 2 — Migration (needs SQLite db at `parliament_hansard.db`)
3. Task 3 — Embedding (needs Task 2 complete + BGE service running)
4. Task 4 — Search module (needs Task 3 complete)
5. Tasks 5–11 — App + UI (independent of each other, depend on Task 4)
6. Task 12 — Deploy (last)
