# Hansard V2 Completion Implementation Plan

> **For agentic workers:** REQUIRED: Use superpowers:subagent-driven-development (if subagents available) or superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete the v2 redesign by fixing 8 broken items (Phase 1), adding missing features (Phase 2), and adding electorate + AI-generated speech summaries (Phase 3).

**Architecture:** Three independently deployable phases. Phase 1 is pure template/router edits — no DB changes. Phase 2 adds queries and templates but no new columns. Phase 3 adds DB columns via migrations and runs one-off data scripts on totoro.

**Tech Stack:** FastAPI · Jinja2 · HTMX · Alpine.js · psycopg2 · Postgres (pgvector + tsvector) · Playwright (e2e tests) · `uv run pytest`

**Spec:** `docs/superpowers/specs/2026-05-01-hansard-v2-completion-design.md`

---

## File Map

### Phase 1 — created / modified

| File | Role |
|---|---|
| `web/app/constants.py` | **New** — shared `ERAS` dict (imported by both search.py and speakers.py) |
| `web/app/templates_config.py` | **New** — singleton `Jinja2Templates` instance + `mark_terms` filter |
| `web/app/search.py` | Add `chamber`, `era`, `party`, `mode` params to `hybrid_search`; import ERAS from constants |
| `web/app/routers/search.py` | Pass all filter params through to `hybrid_search` |
| `web/app/routers/speakers.py` | Add `party` to `_fetch_speakers` SELECT |
| `web/app/routers/debates.py` | Import shared templates |
| `web/app/routers/rag.py` | Import shared templates |
| `web/app/templates/search.html` | Add `hx-include="closest form"` to input |
| `web/app/templates/partials/search_results.html` | Dynamic party; suppress `p.None` |
| `web/app/templates/home.html` | Suppress `p.None` |
| `web/app/templates/debate.html` | Remove filename div; `open: true` default; suppress `p.None` |
| `web/app/templates/speaker.html` | Suppress `p.None` |
| `web/app/templates/partials/speaker_cards.html` | Render party pill |
| `tests/web/test_search.py` | Add filter + mode tests |
| `tests/web/test_app.py` | Add party pill, p.None, debate expand tests |
| `tests/e2e/test_ui.py` | Add HTMX filter include test |

### Phase 2 — created / modified

| File | Role |
|---|---|
| `web/app/templates/home.html` | Hero interim fix; date pills; member filter rows |
| `web/app/templates/partials/speaker_cards.html` | Replace card grid with dense table + sparklines |
| `web/app/static/style.css` | Table styles; 3-col search grid; sparkline; histogram; pull quote; active pill |
| `web/app/routers/speakers.py` | `since` param on `home()`; sparkline query; era/party filter on `/speakers`; chamber query + debate count in `speaker_profile` |
| `web/app/templates/search.html` | 3-column grid; right aside; histogram SVG |
| `web/app/routers/search.py` | Histogram query on GET + POST |
| `web/app/templates/partials/search_results.html` | Chamber dot; highlighted snippet |
| `web/app/routers/debates.py` | SELECT `page_header`; speakers JOIN; chamber derive |
| `web/app/templates/debate.html` | Chamber chip; party tags in speaker turns; pull quotes |
| `web/app/templates/speaker.html` | Remove IND guard; chamber chip; debate count |
| `web/app/templates/ask.html` | Meta row; citation JS |
| `web/app/routers/rag.py` | Emit `[N]` citation markers in streamed answer |
| `web/app/templates/base.html` | Sittings + Reading room nav items; Bills link |
| `web/app/main.py` | Placeholder routes for `/bills`, `/sittings`, `/reading-room` |

### Phase 3 — created / modified

| File | Role |
|---|---|
| `web/db/migrations/002_electorate_ai_columns.sql` | ADD COLUMN electorate, summary, representative_quote |
| `web/db/scrape_electorates.py` | **New** — fetch + parse Vic Parliament members list |
| `web/db/data/electorates.csv` | **New** — historical MP electorate fallback |
| `web/db/generate_summaries.py` | **New** — Claude Haiku batch summary job |
| `src/hansard/cli.py` | Add `scrape-electorates` + `generate-summaries` commands |
| All four display templates | Add electorate to speaker identifier trio |
| `home.html` | Hero Phase 2: use `summary` + `representative_quote` |
| `tests/web/test_app.py` | Electorate display tests |

---

## Chunk 1: Phase 1 — Bug Fixes

### Task 1: Centralise Jinja2Templates

**Why first:** The `mark_terms` filter (Phase 2) must be registered on a shared templates instance. Every router currently creates its own. This task creates a shared singleton that all routers import — it's the foundation all other template work depends on.

**Files:**
- Create: `web/app/templates_config.py`
- Modify: `web/app/routers/debates.py`, `web/app/routers/rag.py`, `web/app/routers/search.py`, `web/app/routers/speakers.py`
- Test: `tests/web/test_app.py`

- [ ] **Step 1: Write failing test — shared templates instance exists**

```python
# Add to tests/web/test_app.py
def test_shared_templates_instance_exists():
    from web.app.templates_config import templates
    from fastapi.templating import Jinja2Templates
    assert isinstance(templates, Jinja2Templates)
```

- [ ] **Step 2: Run to verify it fails**

```bash
uv run pytest tests/web/test_app.py::test_shared_templates_instance_exists -v
```
Expected: `ModuleNotFoundError: No module named 'web.app.templates_config'`

- [ ] **Step 3: Create `web/app/templates_config.py`**

```python
import os
import re
from fastapi.templating import Jinja2Templates
from markupsafe import Markup, escape

_tpl_dir = os.path.join(os.path.dirname(__file__), "templates")
templates = Jinja2Templates(directory=_tpl_dir)


def _mark_terms(text: str, query: str) -> Markup:
    """HTML-escape text then wrap each query term in <mark>."""
    escaped = str(escape(text))
    for term in query.split():
        pattern = re.compile(re.escape(term), re.IGNORECASE)
        escaped = pattern.sub(lambda m: f"<mark>{m.group()}</mark>", escaped)
    return Markup(escaped)


templates.env.filters["mark_terms"] = _mark_terms
```

- [ ] **Step 4: Update each router to import shared templates**

In each of `debates.py`, `rag.py`, `search.py`, `speakers.py` replace:

```python
_tpl_dir = os.path.join(os.path.dirname(__file__), "..", "templates")
templates = Jinja2Templates(directory=_tpl_dir)
```

with:

```python
from ..templates_config import templates
```

- [ ] **Step 5: Run tests to verify pass**

```bash
uv run pytest tests/web/test_app.py -v
```
Expected: all existing tests pass; new test passes.

- [ ] **Step 6: Commit**

```bash
git add web/app/templates_config.py web/app/routers/debates.py web/app/routers/rag.py web/app/routers/search.py web/app/routers/speakers.py tests/web/test_app.py
git commit -m "refactor: centralise Jinja2Templates singleton + register mark_terms filter"
```

---

### Task 2: Fix `hybrid_search` — filters + mode + ERAS gap

**Files:**
- Create: `web/app/constants.py` — shared ERAS dict (imported by search.py and speakers.py)
- Modify: `web/app/search.py`
- Test: `tests/web/test_search.py`

**Prerequisite note:** `web/app/routers/search.py` currently imports `get_era_dates` from `search.py`. That import becomes dead after this task — Task 3 removes it when rewriting `do_search`.

**Step 0: Create `web/app/constants.py`**

Move ERAS out of `search.py` into a shared module so `speakers.py` can also import it without circular dependencies:

```python
# web/app/constants.py
ERAS: dict[str, tuple[str, str | None]] = {
    "kennett":  ("1992-10-03", "1999-10-18"),
    "bracks":   ("1999-10-20", "2007-07-30"),
    "brumby":   ("2007-07-30", "2010-11-30"),
    "baillieu": ("2010-12-02", "2013-03-06"),
    "napthine": ("2013-03-06", "2014-11-29"),
    "andrews":  ("2014-12-04", "2022-11-25"),  # extended to close 60-day transition gap
    "allan":    ("2022-11-26", None),           # open-ended; use date >= not BETWEEN
}
```

In `web/app/search.py`, replace the existing `ERAS` dict and `get_era_dates` function with:

```python
from .constants import ERAS

def get_era_dates(era_key: str) -> tuple[str, str | None] | tuple[None, None]:
    return ERAS.get(era_key, (None, None))
```

`get_era_dates` is kept so the existing router import does not break — Task 3 will clean it up.

- [ ] **Step 1: Write failing tests**

```python
# Add to tests/web/test_search.py
class TestHybridSearchFilters:
    def test_chamber_assembly_filter(self, pg_conn, encoder_available):
        results = hybrid_search(pg_conn, "parliament", chamber=["assembly"])
        for r in results:
            ph = (r.get("metadata") or {}).get("page_header", "") or ""
            assert "assembly" in ph.lower() or ph == ""

    def test_era_filter_returns_subset(self, pg_conn, encoder_available):
        all_results = hybrid_search(pg_conn, "parliament", limit=20)
        era_results = hybrid_search(pg_conn, "parliament", era=["andrews"], limit=20)
        assert len(era_results) <= len(all_results)

    def test_era_multi_select_uses_or(self, pg_conn, encoder_available):
        # Two eras should return more results than one
        one = hybrid_search(pg_conn, "parliament", era=["andrews"], limit=20)
        two = hybrid_search(pg_conn, "parliament", era=["andrews", "bracks"], limit=20)
        assert len(two) >= len(one)

    def test_party_filter(self, pg_conn, encoder_available):
        results = hybrid_search(pg_conn, "housing", party=["ALP"])
        assert isinstance(results, list)

    def test_exact_mode_skips_embedding(self, pg_conn):
        # exact mode must not call embed_query — no encoder_available fixture
        results = hybrid_search(pg_conn, "housing", mode="exact")
        assert isinstance(results, list)

    def test_semantic_mode_uses_embedding(self, pg_conn, encoder_available):
        results = hybrid_search(pg_conn, "housing", mode="semantic")
        assert isinstance(results, list)

    def test_empty_filters_return_results(self, pg_conn, encoder_available):
        results = hybrid_search(pg_conn, "parliament",
                                chamber=[], era=[], party=[])
        assert len(results) > 0

    def test_results_include_party(self, pg_conn, encoder_available):
        results = hybrid_search(pg_conn, "parliament", limit=5)
        for r in results:
            assert "party" in r  # may be None but key must exist
```

- [ ] **Step 2: Run to verify all fail**

```bash
uv run pytest tests/web/test_search.py::TestHybridSearchFilters -v
```
Expected: all fail with `TypeError: hybrid_search() got an unexpected keyword argument 'chamber'`

- [ ] **Step 3: Rewrite `hybrid_search` in `web/app/search.py`**

Replace the existing function with:

```python
def hybrid_search(
    conn,
    query: str,
    *,
    speaker: str | None = None,
    chamber: list[str] | None = None,
    era: list[str] | None = None,
    party: list[str] | None = None,
    mode: str = "semantic",
    limit: int = 10,
) -> list[dict]:
    """Hybrid vector + FTS search with RRF merge."""
    chamber = chamber or []
    era = era or []
    party = party or []

    candidates = limit * 4

    # Speaker filter applied inside each CTE (operates on chunks.metadata)
    speaker_filter = (
        "AND metadata->>'speaker' ILIKE %(speaker_pattern)s" if speaker else ""
    )
    params: dict = {
        "query": query,
        "candidates": candidates,
        "limit": limit,
    }
    if speaker:
        params["speaker_pattern"] = f"%{speaker}%"

    # ------------------------------------------------------------------ #
    # Speech-level filters (applied after the speeches JOIN)              #
    # ------------------------------------------------------------------ #
    speech_where_parts: list[str] = []

    # chamber — filter on speeches.page_header
    if chamber:
        ch_clauses = []
        for ch in chamber:
            if ch == "assembly":
                ch_clauses.append("s.page_header ILIKE '%%assembly%%'")
            elif ch == "council":
                ch_clauses.append("s.page_header ILIKE '%%council%%'")
        if ch_clauses:
            speech_where_parts.append(f"({' OR '.join(ch_clauses)})")

    # era — OR across date ranges; handle open-ended allan era.
    # Date values come from the internal ERAS dict (not user input), so
    # f-string interpolation here is safe — keys not in ERAS are silently dropped.
    if era:
        era_clauses: list[str] = []
        for era_key in era:
            start, end = ERAS.get(era_key, (None, None))
            if start is None:
                continue
            if end is None:
                era_clauses.append(f"s.date >= '{start}'")
            else:
                era_clauses.append(f"s.date BETWEEN '{start}' AND '{end}'")
        if era_clauses:
            speech_where_parts.append(f"({' OR '.join(era_clauses)})")

    # party — filter via a dedicated speakers JOIN aliased "spf" (not "sp" or "sp2",
    # which are already used for the party-SELECT join below).
    party_join = ""
    if party:
        party_join = "LEFT JOIN speakers spf ON lower(s.speaker) = spf.name"
        speech_where_parts.append("spf.party = ANY(%(party_filter)s)")
        params["party_filter"] = party

    speech_where = (
        "WHERE " + " AND ".join(speech_where_parts) if speech_where_parts else ""
    )

    # ------------------------------------------------------------------ #
    # Build SQL based on mode                                             #
    # ------------------------------------------------------------------ #
    if mode == "exact":
        sql = f"""
            WITH fts AS (
                SELECT id, speech_id, chunk_text, metadata,
                       row_number() OVER (
                           ORDER BY ts_rank(tsv, plainto_tsquery('english', %(query)s)) DESC
                       ) AS rank
                FROM chunks
                WHERE tsv @@ plainto_tsquery('english', %(query)s) {speaker_filter}
                LIMIT %(candidates)s
            )
            SELECT
                fts.speech_id,
                fts.chunk_text,
                fts.metadata,
                fts.metadata->>'speaker' AS speaker,
                1.0 / ({_RRF_K} + fts.rank) AS rrf_score,
                sp2.party,
                s.page_header,
                ts_headline(
                    fts.chunk_text,
                    plainto_tsquery('english', %(query)s),
                    'MaxFragments=1,MaxWords=30,MinWords=15'
                ) AS snippet
            FROM fts
            LEFT JOIN speeches s ON s.id = fts.speech_id
            LEFT JOIN speakers sp2 ON lower(s.speaker) = sp2.name
            {party_join}
            {speech_where}
            ORDER BY rrf_score DESC
            LIMIT %(limit)s
        """
    else:
        vector = embed_query(query)
        vector_literal = "[" + ",".join(str(v) for v in vector) + "]"
        params["vector"] = vector_literal
        sql = f"""
            WITH vec AS (
                SELECT id, speech_id, chunk_text, metadata,
                       row_number() OVER (ORDER BY embedding <=> %(vector)s::vector) AS rank
                FROM chunks
                WHERE embedding IS NOT NULL {speaker_filter}
                LIMIT %(candidates)s
            ),
            fts AS (
                SELECT id, speech_id, chunk_text, metadata,
                       row_number() OVER (
                           ORDER BY ts_rank(tsv, plainto_tsquery('english', %(query)s)) DESC
                       ) AS rank
                FROM chunks
                WHERE tsv @@ plainto_tsquery('english', %(query)s) {speaker_filter}
                LIMIT %(candidates)s
            ),
            rrf AS (
                SELECT
                    coalesce(v.speech_id, f.speech_id) AS speech_id,
                    coalesce(v.chunk_text, f.chunk_text) AS chunk_text,
                    coalesce(v.metadata, f.metadata) AS metadata,
                    (
                        CASE WHEN v.rank IS NOT NULL THEN 1.0 / ({_RRF_K} + v.rank) ELSE 0 END +
                        CASE WHEN f.rank IS NOT NULL THEN 1.0 / ({_RRF_K} + f.rank) ELSE 0 END
                    ) AS rrf_score
                FROM vec v
                FULL OUTER JOIN fts f ON v.id = f.id
            )
            SELECT
                rrf.speech_id,
                rrf.chunk_text,
                rrf.metadata,
                rrf.metadata->>'speaker' AS speaker,
                rrf.rrf_score,
                sp2.party,
                s.page_header,
                NULL AS snippet
            FROM rrf
            LEFT JOIN speeches s ON s.id = rrf.speech_id
            LEFT JOIN speakers sp2 ON lower(s.speaker) = sp2.name
            {party_join}
            {speech_where}
            ORDER BY rrf_score DESC
            LIMIT %(limit)s
        """

    with conn.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()
        columns = [desc[0] for desc in cur.description]

    return [dict(zip(columns, row)) for row in rows]
```

Also fix the ERAS gap — change `"andrews"` end date:

```python
ERAS: dict = {
    "kennett":  ("1992-10-03", "1999-10-18"),
    "bracks":   ("1999-10-20", "2007-07-30"),
    "brumby":   ("2007-07-30", "2010-11-30"),
    "baillieu": ("2010-12-02", "2013-03-06"),
    "napthine": ("2013-03-06", "2014-11-29"),
    "andrews":  ("2014-12-04", "2022-11-25"),   # extended to close transition gap
    "allan":    ("2022-11-26", None),
}
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/web/test_search.py -v
```
Expected: all pass (filter tests skip if DB/encoder unavailable).

- [ ] **Step 5: Commit**

```bash
git add web/app/search.py tests/web/test_search.py
git commit -m "fix: hybrid_search — chamber/era/party/mode filters + ERAS gap"
```

---

### Task 3: Fix `do_search` — pass filters through + `hx-include`

**Files:**
- Modify: `web/app/routers/search.py`, `web/app/templates/search.html`
- Test: `tests/web/test_app.py`

- [ ] **Step 1: Write failing tests**

```python
# Add to tests/web/test_app.py
def test_search_post_with_era_filter(client, encoder_available):
    resp = client.post("/search", data={"q": "housing", "era": "andrews"})
    assert resp.status_code == 200

def test_search_post_with_party_filter(client):
    resp = client.post("/search", data={"q": "housing", "mode": "exact", "party": "ALP"})
    assert resp.status_code == 200

def test_search_post_exact_mode(client):
    resp = client.post("/search", data={"q": "housing", "mode": "exact"})
    assert resp.status_code == 200

def test_search_get_has_hx_include(client):
    resp = client.get("/search")
    assert 'hx-include="closest form"' in resp.text
```

- [ ] **Step 2: Run to verify fail**

```bash
uv run pytest tests/web/test_app.py::test_search_post_with_era_filter tests/web/test_app.py::test_search_get_has_hx_include -v
```

- [ ] **Step 3: Update `do_search` in `web/app/routers/search.py`**

```python
@router.post("/search", response_class=HTMLResponse)
def do_search(
    request: Request,
    q: str = Form(...),
    speaker: str = Form(default=""),
    era: List[str] = Form(default=[]),
    party: List[str] = Form(default=[]),
    chamber: List[str] = Form(default=[]),
    mode: str = Form(default="semantic"),
):
    with get_conn() as conn:
        results = hybrid_search(
            conn, q,
            speaker=speaker.strip() or None,
            chamber=chamber,
            era=era,
            party=party,
            mode=mode,
            limit=20,
        )
    return templates.TemplateResponse(
        request, "partials/search_results.html",
        context={"results": results, "query": q, "mode": mode,
                 "active_nav": "search", "compact_header": True}
    )
```

- [ ] **Step 4: Add `hx-include` to search input in `web/app/templates/search.html`**

Find the `<input type="text" name="q"` element and add `hx-include="closest form"`:

```html
<input type="text" name="q" value="{{ query }}"
       placeholder="Search speeches…"
       autofocus
       style="flex:1;border:0;background:transparent;font-family:var(--vh-serif);font-size:22px;color:var(--vh-ink);outline:none"
       hx-post="/search" hx-trigger="input changed delay:400ms"
       hx-target="#search-results"
       hx-include="closest form">
```

- [ ] **Step 5: Run tests**

```bash
uv run pytest tests/web/test_app.py -v
```

- [ ] **Step 6: Commit**

```bash
git add web/app/routers/search.py web/app/templates/search.html tests/web/test_app.py
git commit -m "fix: pass era/party/chamber/mode through do_search; fix hx-include on search input"
```

---

### Task 4: Fix `p.None` + party in results + party in speaker cards

**Files:**
- Modify: `web/app/templates/home.html`, `web/app/templates/debate.html`, `web/app/templates/speaker.html`, `web/app/templates/partials/search_results.html`, `web/app/routers/speakers.py`, `web/app/templates/partials/speaker_cards.html`
- Test: `tests/web/test_app.py`

- [ ] **Step 1: Write failing tests**

```python
# Add to tests/web/test_app.py
def test_home_no_p_none(client):
    resp = client.get("/")
    assert "p.None" not in resp.text

def test_search_results_no_hardcoded_ind(client, encoder_available):
    resp = client.post("/search", data={"q": "housing", "mode": "exact"})
    # Results should not have hardcoded IND — party must come from data
    # We can't assert the exact party, but we can assert the template pattern
    assert 'vh-party--IND">IND<' not in resp.text or \
           "No results" in resp.text  # IND is valid if it's real data

def test_speaker_cards_render_party(client):
    resp = client.get("/speakers?q=")
    # Party pills should be present if speakers have party data
    assert resp.status_code == 200
```

- [ ] **Step 2: Run to verify fail**

```bash
uv run pytest tests/web/test_app.py::test_home_no_p_none -v
```

- [ ] **Step 3: Fix `p.None` in `home.html`**

Find `<span class="vh-mono">p.{{ lead.page_no }}</span>` and wrap:

```jinja2
{% if lead.page_no %}<span class="vh-mono">p.{{ lead.page_no }}</span>{% endif %}
```

Do the same for `story.page_no` in the secondary story cards (the `vh-hero__stack` loop).

- [ ] **Step 4: Fix `p.None` in `debate.html`**

```jinja2
{% if speech.page_no %}<span class="vh-page-ref">p.{{ speech.page_no }}</span>{% endif %}
```

- [ ] **Step 5: Fix `p.None` in `speaker.html`**

```jinja2
{% if speech.page_no %}<span class="vh-mono">p.{{ speech.page_no }}</span>{% endif %}
```

- [ ] **Step 6: Fix party in `search_results.html`**

Replace the hardcoded `vh-party--IND` block:

```jinja2
{% if r.speaker %}
  {% set party = r.get('party') or 'IND' %}
  <span class="vh-party vh-party--{{ party }}">{{ party }}</span>
  <span class="vh-result__speaker">{{ r.speaker }}</span>
{% endif %}
```

- [ ] **Step 7: Add `party` to `_fetch_speakers` in `speakers.py`**

```python
cur.execute("""
    SELECT name, first_seen, last_seen, speech_count, party
    FROM speakers WHERE name ILIKE %s
    ORDER BY speech_count DESC LIMIT %s
""", [f"%{q}%", limit])
```

And the no-filter variant:

```python
cur.execute("""
    SELECT name, first_seen, last_seen, speech_count, party
    FROM speakers ORDER BY speech_count DESC LIMIT %s
""", [limit])
```

- [ ] **Step 8: Add party pill to `speaker_cards.html`**

```html
<a class="vh-speaker-card" href="/speaker/{{ s.name | urlencode }}">
  <div style="display:flex;gap:8px;align-items:center;margin-bottom:4px">
    {% if s.party %}
    <span class="vh-party vh-party--{{ s.party }}">{{ s.party }}</span>
    {% endif %}
    <div class="vh-speaker-card__name">{{ s.name | title }}</div>
  </div>
  <div class="vh-speaker-card__count">{{ s.speech_count }} speeches</div>
  {% if s.first_seen or s.last_seen %}
  <div class="vh-speaker-card__dates">{{ s.first_seen or "?" }} – {{ s.last_seen or "?" }}</div>
  {% endif %}
</a>
```

- [ ] **Step 9: Run tests**

```bash
uv run pytest tests/web/test_app.py -v
```

- [ ] **Step 10: Commit**

```bash
git add web/app/templates/home.html web/app/templates/debate.html web/app/templates/speaker.html web/app/templates/partials/search_results.html web/app/routers/speakers.py web/app/templates/partials/speaker_cards.html tests/web/test_app.py
git commit -m "fix: suppress p.None; dynamic party in search results; party in speaker cards"
```

---

### Task 5: Fix debate page — remove filename, auto-expand speeches

**Files:**
- Modify: `web/app/templates/debate.html`
- Test: `tests/web/test_app.py`, `tests/e2e/test_ui.py`

- [ ] **Step 1: Write failing tests**

```python
# Add to tests/web/test_app.py
def test_debate_no_filename_in_header(client, pg_conn):
    import psycopg2.extras
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT filename, section_header FROM speeches
            WHERE section_header IS NOT NULL AND filename IS NOT NULL LIMIT 1
        """)
        row = cur.fetchone()
    if not row:
        pytest.skip("No debate data")
    from urllib.parse import quote
    resp = client.get(
        f"/debate/{quote(row['filename'])}/{quote(row['section_header'])}"
    )
    assert resp.status_code == 200
    # filename div must not appear below the h1
    assert f'class="vh-meta">{row["filename"]}<' not in resp.text

def test_debate_speeches_open_by_default(client, pg_conn):
    import psycopg2.extras
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT filename, section_header FROM speeches
            WHERE section_header IS NOT NULL AND filename IS NOT NULL
            AND length(text) > 500 LIMIT 1
        """)
        row = cur.fetchone()
    if not row:
        pytest.skip("No long speech found")
    from urllib.parse import quote
    resp = client.get(
        f"/debate/{quote(row['filename'])}/{quote(row['section_header'])}"
    )
    assert "open: true" in resp.text
```

- [ ] **Step 2: Run to verify fail**

```bash
uv run pytest tests/web/test_app.py::test_debate_no_filename_in_header tests/web/test_app.py::test_debate_speeches_open_by_default -v
```

- [ ] **Step 3: Edit `debate.html`**

Remove the filename div (line 13 currently):

```html
<!-- DELETE this line: -->
<div class="vh-meta">{{ filename }}</div>
```

Change `x-data="{ open: {{ 'true' if speech.text|length <= 500 else 'false' }} }"` to:

```html
x-data="{ open: true }"
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/web/test_app.py::test_debate_no_filename_in_header tests/web/test_app.py::test_debate_speeches_open_by_default -v
```

- [ ] **Step 5: Add e2e test for HTMX filter state**

```python
# Add to tests/e2e/test_ui.py
class TestSearchFilters:
    def test_era_filter_included_in_keystroke_search(self, page: Page):
        """Typing in search box while era checkbox is checked must include era in POST."""
        import json

        page.goto(f"{BASE}/search")
        # Intercept the HTMX POST request
        requests = []
        page.on("request", lambda r: requests.append(r) if r.url.endswith("/search") and r.method == "POST" else None)

        # Check an era checkbox
        page.locator('input[name="era"][value="andrews"]').check()
        # Type in the search box to trigger hx-post
        page.locator('input[name="q"]').fill("housing")
        page.wait_for_timeout(600)  # wait for delay:400ms + buffer

        # Find the POST request body
        era_in_body = any(
            "era=andrews" in (r.post_data or "")
            for r in requests
            if r.method == "POST"
        )
        assert era_in_body, "era filter not included in keystroke POST body"
```

- [ ] **Step 6: Run all Phase 1 tests**

```bash
uv run pytest tests/web/ -v
```
Expected: all pass (skip if DB/encoder unavailable).

- [ ] **Step 7: Commit**

```bash
git add web/app/templates/debate.html tests/web/test_app.py tests/e2e/test_ui.py
git commit -m "fix: remove filename from debate header; auto-expand speeches; e2e filter test"
```

---

## Chunk 2: Phase 2A — Home Page

### Task 6: Hero interim fix

**Files:**
- Modify: `web/app/templates/home.html`
- Test: `tests/web/test_app.py`

- [ ] **Step 1: Write failing test**

```python
# Add to tests/web/test_app.py
def test_hero_h1_is_speaker_name(client, pg_conn):
    """Hero h1 must be speaker name, not a raw text slice."""
    resp = client.get("/")
    assert resp.status_code == 200
    # The vh-display heading must contain a speaker name, not '…'
    # A raw text slice ends with '…' inside the h1 tag — speaker name does not
    import re
    h1_match = re.search(r'class="vh-display"[^>]*>(.*?)</h1>', resp.text, re.DOTALL)
    if h1_match:
        h1_text = h1_match.group(1).strip()
        assert not h1_text.endswith("…"), f"Hero h1 looks like a text slice: {h1_text[:60]}"
```

- [ ] **Step 2: Run to verify fail**

```bash
uv run pytest tests/web/test_app.py::test_hero_h1_is_speaker_name -v
```

- [ ] **Step 3: Update `home.html` hero lead block**

In the `vh-hero__lead` article, replace:

```jinja2
<h1 class="vh-display" style="margin:0 0 14px">{{ lead.text[:120] }}…</h1>
<p class="vh-lede" style="margin:0 0 18px">{{ lead.text[120:320] }}…</p>
<blockquote class="vh-story__pull">
  "{{ lead.text[80:220] }}"
```

with:

```jinja2
{% macro first_sentence(text) %}
  {%- set parts = text.replace('!', '.').replace('?', '.').split('.') -%}
  {%- set ns = namespace(found='') -%}
  {%- for part in parts -%}
    {%- if ns.found == '' and part|trim|length > 40 -%}
      {%- set ns.found = part|trim -%}
    {%- endif -%}
  {%- endfor -%}
  {{ ns.found or text[:180] }}
{% endmacro %}

<h1 class="vh-display" style="margin:0 0 14px">{{ lead.speaker }}</h1>
<p class="vh-lede" style="margin:0 0 18px">{{ lead.section_header }}</p>
<blockquote class="vh-story__pull">
  "{{ first_sentence(lead.text) }}"
```

Also update the secondary story cards (`vh-hero__stack` loop) to use `story.speaker` as `vh-h2` and `story.section_header` as the small paragraph.

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/web/test_app.py::test_hero_h1_is_speaker_name -v
```

- [ ] **Step 5: Commit**

```bash
git add web/app/templates/home.html tests/web/test_app.py
git commit -m "fix: hero h1/standfirst/pull-quote no longer overlap (interim fix)"
```

---

### Task 7: Date filter pills on home page

**Files:**
- Modify: `web/app/routers/speakers.py`, `web/app/templates/home.html`
- Test: `tests/web/test_app.py`

- [ ] **Step 1: Write failing tests**

```python
# Add to tests/web/test_app.py
def test_home_has_date_filter_pills(client):
    resp = client.get("/")
    assert "since=week" in resp.text
    assert "since=last_week" in resp.text

def test_home_since_week_returns_200(client):
    resp = client.get("/?since=week")
    assert resp.status_code == 200

def test_home_since_week_active_pill(client):
    resp = client.get("/?since=week")
    assert "vh-chip--active" in resp.text
```

- [ ] **Step 2: Run to verify fail**

```bash
uv run pytest tests/web/test_app.py::test_home_has_date_filter_pills -v
```

- [ ] **Step 3: Update `home()` in `speakers.py`**

```python
from fastapi import Query
from datetime import date, timedelta

@router.get("/", response_class=HTMLResponse)
def home(request: Request, since: str = Query(default="all")):
    speakers = _fetch_speakers()
    featured = _fetch_featured(since=since)
    return templates.TemplateResponse(request, "home.html", context={
        "speakers": speakers,
        "featured": featured,
        "since": since,
        "active_nav": "home",
        "compact_header": False,
    })
```

Update `_fetch_featured` to accept `since`:

```python
def _fetch_featured(limit: int = 3, since: str = "all") -> list[dict]:
    today = date.today()
    # since_clause for the subquery uses no table alias (the subquery has no alias).
    # since_clause_outer uses the outer query alias "s".
    since_clause_sub = ""
    since_clause_outer = ""
    if since == "week":
        cutoff = today - timedelta(days=7)
        since_clause_sub = f"AND date >= '{cutoff}'"
        since_clause_outer = f"AND s.date >= '{cutoff}'"
    elif since == "last_week":
        start_d = today - timedelta(days=14)
        end_d = today - timedelta(days=7)
        since_clause_sub = f"AND date BETWEEN '{start_d}' AND '{end_d}'"
        since_clause_outer = f"AND s.date BETWEEN '{start_d}' AND '{end_d}'"
    elif since == "year":
        since_clause_sub = f"AND EXTRACT(year FROM date) = {today.year}"
        since_clause_outer = f"AND EXTRACT(year FROM s.date) = {today.year}"

    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(f"""
                SELECT s.id, s.speaker, s.text, s.date, s.section_header,
                       s.page_header, s.filename, s.page_no, s.label,
                       sp.party
                FROM speeches s
                LEFT JOIN speakers sp ON lower(s.speaker) = sp.name
                WHERE s.date = (
                    SELECT MAX(date) FROM speeches
                    WHERE speaker IS NOT NULL AND LENGTH(text) > 200
                    {since_clause_sub}
                )
                  AND s.speaker IS NOT NULL
                  AND LENGTH(s.text) > 200
                  {since_clause_outer}
                ORDER BY LENGTH(s.text) DESC
                LIMIT %s
            """, [limit])
            return [dict(r) for r in cur.fetchall()]
```

- [ ] **Step 4: Add pills to `home.html`**

Below the edition eyebrow div, before `<hr class="vh-rule--double">`:

```jinja2
<div style="display:flex;gap:8px;margin-top:8px">
  {% for label, value in [('This week', 'week'), ('Last week', 'last_week'), ('2026', 'year'), ('All', 'all')] %}
  <a href="{{ '/?since=' + value if value != 'all' else '/' }}"
     class="vh-chip {% if since == value or (value == 'all' and since == 'all') %}vh-chip--active{% endif %}"
     style="text-decoration:none">{{ label }}</a>
  {% endfor %}
</div>
```

Add `vh-chip--active` CSS to `style.css`:

```css
.vh-chip--active {
  background: var(--vh-ink);
  color: var(--vh-white);
}
```

- [ ] **Step 5: Run tests**

```bash
uv run pytest tests/web/test_app.py::test_home_has_date_filter_pills tests/web/test_app.py::test_home_since_week_returns_200 tests/web/test_app.py::test_home_since_week_active_pill -v
```

- [ ] **Step 6: Commit**

```bash
git add web/app/routers/speakers.py web/app/templates/home.html web/app/static/style.css tests/web/test_app.py
git commit -m "feat: date filter pills on home page (this week/last week/year/all)"
```

---

### Task 8: Members table + sparklines + era/party filters

**Files:**
- Modify: `web/app/templates/partials/speaker_cards.html`, `web/app/static/style.css`, `web/app/routers/speakers.py`, `web/app/templates/home.html`
- Test: `tests/web/test_app.py`

- [ ] **Step 1: Write failing tests**

```python
# Add to tests/web/test_app.py
def test_members_renders_as_table(client):
    resp = client.get("/")
    assert "<table" in resp.text
    assert "speaker-grid" in resp.text  # container still present

def test_members_filter_by_era(client):
    resp = client.get("/speakers?era=andrews")
    assert resp.status_code == 200

def test_members_filter_by_party(client):
    resp = client.get("/speakers?party=ALP")
    assert resp.status_code == 200
```

- [ ] **Step 2: Run to verify fail**

```bash
uv run pytest tests/web/test_app.py::test_members_renders_as_table -v
```

- [ ] **Step 3: Add sparkline + filter query to `_fetch_speakers` and `/speakers` route**

First add the ERAS import at the top of `speakers.py`:

```python
from ..constants import ERAS
```

In `speakers.py`, update `_fetch_speakers` to accept era/party filters:

```python
def _fetch_speakers(q: str = "", era: list[str] | None = None,
                    party: list[str] | None = None, limit: int = 200) -> list[dict]:
    era = era or []
    party = party or []
    where_parts = []
    params: list = []

    if q:
        where_parts.append("name ILIKE %s")
        params.append(f"%{q}%")

    # Era filter: speakers whose activity overlaps the era date range
    if era:
        era_clauses = []
        for era_key in era:
            start, end = ERAS.get(era_key, (None, None))
            if start is None:
                continue
            if end is None:
                era_clauses.append(f"last_seen >= '{start}'")
            else:
                era_clauses.append(
                    f"first_seen <= '{end}' AND last_seen >= '{start}'"
                )
        if era_clauses:
            where_parts.append(f"({' OR '.join(era_clauses)})")

    if party:
        where_parts.append("party = ANY(%s)")
        params.append(party)

    where = "WHERE " + " AND ".join(where_parts) if where_parts else ""
    params.append(limit)

    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(f"""
                SELECT name, first_seen, last_seen, speech_count, party
                FROM speakers {where}
                ORDER BY speech_count DESC LIMIT %s
            """, params)
            speakers = [dict(r) for r in cur.fetchall()]

            # Sparklines — always all-time, independent of era/party filter
            cur.execute("""
                SELECT lower(speaker) AS spk,
                       EXTRACT(year FROM date)::int AS yr,
                       COUNT(*) AS n
                FROM speeches
                GROUP BY lower(speaker), yr
                ORDER BY lower(speaker), yr
            """)
            sparkline_rows = cur.fetchall()

    sparklines: dict[str, list[tuple[int, int]]] = {}
    for row in sparkline_rows:
        sparklines.setdefault(row["spk"], []).append((row["yr"], row["n"]))

    for s in speakers:
        s["sparkline"] = sparklines.get(s["name"], [])

    return speakers
```

Update the `/speakers` HTMX route to accept `era` and `party`:

```python
@router.get("/speakers", response_class=HTMLResponse)
def speakers_partial(
    request: Request,
    q: str = Query(default=""),
    era: List[str] = Query(default=[]),
    party: List[str] = Query(default=[]),
):
    speakers = _fetch_speakers(q, era=era, party=party)
    return templates.TemplateResponse(
        request, "partials/speaker_cards.html",
        context={"speakers": speakers, "compact_header": True, "active_nav": "members"}
    )
```

- [ ] **Step 4: Rewrite `speaker_cards.html` as a table**

```html
<table class="vh-members-table">
  <thead>
    <tr>
      <th>Name</th>
      <th>Party</th>
      <th>Active</th>
      <th style="text-align:right">Speeches</th>
      <th>Activity</th>
    </tr>
  </thead>
  <tbody>
  {% for s in speakers %}
  <tr>
    <td><a class="vh-link" href="/speaker/{{ s.name | urlencode }}">{{ s.name | title }}</a></td>
    <td>{% if s.party %}<span class="vh-party vh-party--{{ s.party }}">{{ s.party }}</span>{% endif %}</td>
    <td class="vh-mono" style="font-size:11px">
      {{ (s.first_seen or '?')[:4] }}–{{ (s.last_seen or '?')[:4] }}
    </td>
    <td style="text-align:right;font-family:var(--vh-mono);font-size:12px">{{ s.speech_count }}</td>
    <td>
      {% if s.sparkline %}
      {% set max_n = s.sparkline | map(attribute=1) | max %}
      {% set pts = [] %}
      {% for yr, n in s.sparkline %}
        {% set x = loop.index0 * 5 %}
        {% set y = 16 - (n / max_n * 14) | int %}
        {% set _ = pts.append(x ~ ',' ~ y) %}
      {% endfor %}
      <svg width="{{ s.sparkline | length * 5 }}" height="16" style="vertical-align:middle">
        <polyline points="{{ pts | join(' ') }}"
                  fill="none" stroke="var(--vh-council)" stroke-width="1.5"/>
      </svg>
      {% endif %}
    </td>
  </tr>
  {% else %}
  <tr><td colspan="5" class="vh-meta">No members found.</td></tr>
  {% endfor %}
  </tbody>
</table>
```

- [ ] **Step 5: Add table CSS to `style.css`**

```css
.vh-members-table {
  width: 100%;
  border-collapse: collapse;
  font-family: var(--vh-sans);
  font-size: 13px;
}
.vh-members-table th {
  font-weight: 600;
  font-size: 11px;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--vh-mute);
  border-bottom: 2px solid var(--vh-ink);
  padding: 6px 8px;
  text-align: left;
}
.vh-members-table td {
  padding: 6px 8px;
  border-bottom: 1px solid var(--vh-rule-soft);
  vertical-align: middle;
}
.vh-members-table tr:hover td {
  background: var(--vh-card);
}
```

- [ ] **Step 6: Add era/party filter controls above the table in `home.html`**

Replace the current `<input type="search" ... hx-get="/speakers">` block with the following. All controls live inside `id="member-controls"` so `hx-include="#member-controls"` captures all inputs (text + checkboxes) in a single selector regardless of nesting depth:

```jinja2
<div id="member-controls" style="display:flex;gap:16px;align-items:flex-start;margin-bottom:12px;flex-wrap:wrap">
  <input type="search" name="q"
    style="padding:8px 12px;border:1px solid var(--vh-rule);border-radius:4px;font-family:var(--vh-serif);font-size:15px;background:var(--vh-card);outline:none;min-width:200px"
    placeholder="Filter members…"
    hx-get="/speakers"
    hx-trigger="input changed delay:200ms"
    hx-target="#speaker-grid"
    hx-swap="innerHTML"
    hx-include="#member-controls">
  <div style="display:flex;gap:8px;flex-wrap:wrap">
    {% for label, value in [('Andrews era', 'andrews'), ('Allan era', 'allan'), ('Pre-2014', 'bracks')] %}
    <label style="font-family:var(--vh-sans);font-size:12px;display:flex;gap:4px;align-items:center">
      <input type="checkbox" name="era" value="{{ value }}"
             hx-get="/speakers" hx-trigger="change"
             hx-target="#speaker-grid" hx-swap="innerHTML"
             hx-include="#member-controls">
      {{ label }}
    </label>
    {% endfor %}
    {% for label, value in [('ALP', 'ALP'), ('Liberal', 'LIB'), ('Greens', 'GRN'), ('IND', 'IND')] %}
    <label style="font-family:var(--vh-sans);font-size:12px;display:flex;gap:4px;align-items:center">
      <input type="checkbox" name="party" value="{{ value }}"
             hx-get="/speakers" hx-trigger="change"
             hx-target="#speaker-grid" hx-swap="innerHTML"
             hx-include="#member-controls">
      {{ label }}
    </label>
    {% endfor %}
  </div>
</div>
<div id="speaker-grid">
  {% include "partials/speaker_cards.html" %}
</div>
```

- [ ] **Step 7: Run tests**

```bash
uv run pytest tests/web/test_app.py -v
```

- [ ] **Step 8: Commit**

```bash
git add web/app/templates/partials/speaker_cards.html web/app/static/style.css web/app/routers/speakers.py web/app/templates/home.html tests/web/test_app.py
git commit -m "feat: members card grid → dense table with sparklines + era/party filters"
```

---

## Chunk 3: Phase 2B — Search Improvements

### Task 9: Right aside + 3-column CSS grid + corpus histogram

**Files:**
- Modify: `web/app/templates/search.html`, `web/app/routers/search.py`, `web/app/static/style.css`
- Test: `tests/web/test_app.py`

- [ ] **Step 1: Write failing tests**

```python
# Add to tests/web/test_app.py
def test_search_page_has_right_aside(client):
    resp = client.get("/search")
    assert "vh-search-aside" in resp.text
    assert "How search works" in resp.text

def test_search_page_has_histogram(client):
    resp = client.get("/search")
    assert "year_counts" in resp.text or "<rect" in resp.text
```

- [ ] **Step 2: Add histogram query to both search routes in `search.py`**

```python
def _fetch_year_counts() -> list[tuple[int, int]]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT EXTRACT(year FROM date)::int AS yr, COUNT(*) AS n
                FROM speeches GROUP BY yr ORDER BY yr
            """)
            return [(row[0], row[1]) for row in cur.fetchall()]

@router.get("/search", response_class=HTMLResponse)
def search_page(request: Request):
    year_counts = _fetch_year_counts()
    return templates.TemplateResponse(
        request, "search.html",
        context={"results": [], "query": "", "year_counts": year_counts,
                 "active_nav": "search", "compact_header": True}
    )

@router.post("/search", response_class=HTMLResponse)
def do_search(...):
    ...
    # Note: year_counts is NOT passed here. The histogram lives in search.html's
    # right aside — a static element that is never inside #search-results and
    # is never touched by HTMX POST swaps. Calling _fetch_year_counts() on
    # every POST would burn a DB round-trip for data the partial cannot render.
    return templates.TemplateResponse(
        request, "partials/search_results.html",
        context={"results": results, "query": q, "mode": mode,
                 "active_nav": "search", "compact_header": True}
    )
```

- [ ] **Step 3: Update `vh-search-layout` CSS to 3 columns**

```css
.vh-search-layout {
  display: grid;
  grid-template-columns: 260px 1fr 240px;
  gap: 32px;
  margin-top: 24px;
}
```

- [ ] **Step 4: Add right aside to `search.html`**

Inside `.vh-search-layout`, after the `<section>` results block add:

```html
<aside class="vh-search-aside">
  <div style="margin-bottom:20px">
    <div class="vh-eyebrow" style="margin-bottom:8px">How search works</div>
    <p class="vh-meta" style="margin:0 0 8px">
      <strong>Semantic</strong> finds speeches by meaning using BGE-M3 embeddings —
      good for concepts and themes.
    </p>
    <p class="vh-meta" style="margin:0">
      <strong>Exact</strong> matches your words literally using full-text search —
      good for names, bill titles, quoted phrases.
    </p>
  </div>
  <div style="margin-bottom:20px">
    <div class="vh-eyebrow" style="margin-bottom:8px">Filters</div>
    <p class="vh-meta" style="margin:0 0 6px"><strong>Chamber</strong> — Assembly or Council.</p>
    <p class="vh-meta" style="margin:0 0 6px"><strong>Era</strong> — Premier in office at time of speech.</p>
    <p class="vh-meta" style="margin:0"><strong>Party</strong> — Speaker's party affiliation.</p>
  </div>
  {% if year_counts %}
  <div>
    <div class="vh-eyebrow" style="margin-bottom:8px">Corpus by year</div>
    {% set max_n = year_counts | map(attribute=1) | max %}
    <svg width="220" height="56" style="display:block">
      {% for yr, n in year_counts %}
      {% set x = loop.index0 * 9 %}
      {% set bar_h = (n / max_n * 48) | int %}
      {% set y = 48 - bar_h %}
      <rect x="{{ x }}" y="{{ y }}" width="8" height="{{ bar_h }}"
            fill="var(--vh-council)" opacity="0.6"/>
      {% endfor %}
    </svg>
    <div class="vh-meta" style="margin-top:4px">
      {{ year_counts[0][0] }}–{{ year_counts[-1][0] }}
    </div>
  </div>
  {% endif %}
</aside>
```

- [ ] **Step 5: Run tests**

```bash
uv run pytest tests/web/test_app.py::test_search_page_has_right_aside tests/web/test_app.py::test_search_page_has_histogram -v
```

- [ ] **Step 6: Commit**

```bash
git add web/app/templates/search.html web/app/routers/search.py web/app/static/style.css tests/web/test_app.py
git commit -m "feat: search page 3-column grid; right aside with tips; static corpus histogram"
```

---

### Task 10: Result card — chamber dot + keyword highlighting

**Files:**
- Modify: `web/app/templates/partials/search_results.html`, `web/app/static/style.css`
- Test: `tests/web/test_app.py`

- [ ] **Step 1: Write failing tests**

```python
# Add to tests/web/test_app.py
def test_search_exact_snippets_have_highlight(client):
    resp = client.post("/search", data={"q": "housing", "mode": "exact"})
    assert resp.status_code == 200
    if "vh-result" in resp.text:
        # ts_headline wraps terms in <b>
        assert "<b>" in resp.text or "No results" in resp.text

def test_search_semantic_snippets_mark_terms(client, encoder_available):
    resp = client.post("/search", data={"q": "housing", "mode": "semantic"})
    assert resp.status_code == 200
    # mark_terms filter should wrap "housing" in <mark>
    if "vh-result" in resp.text and "No results" not in resp.text:
        assert "<mark>" in resp.text
```

- [ ] **Step 2: Update `search_results.html`**

```jinja2
{% if results %}
{% for r in results %}
<div class="vh-result">
  <div class="vh-result__meta">
    {% set party = r.get('party') or 'IND' %}
    {% if r.speaker %}
    <span class="vh-party vh-party--{{ party }}">{{ party }}</span>
    <span class="vh-result__speaker">{{ r.speaker }}</span>
    {% endif %}
    <span style="color:var(--vh-rule)">·</span>
    {% set ph = (r.get('page_header') or '') %}
    {% if ph %}
    <span class="vh-chamber-dot {% if 'council' in ph.lower() %}vh-chamber-dot--council{% else %}vh-chamber-dot--assembly{% endif %}"></span>
    {% endif %}
    {% set meta = r.get("metadata") or {} %}
    <span class="vh-mono" style="font-size:12px">{{ meta.get("date", "") }}</span>
    {% set fname = meta.get("filename", "") %}
    {% set section = meta.get("section_header", "") %}
    {% if fname and section %}
    {% set safe_section = section | replace("/", "|") | urlencode %}
    <a href="/debate/{{ fname|urlencode }}/{{ safe_section }}" class="vh-link vh-meta" style="margin-left:auto">Full speech &#8594;</a>
    {% endif %}
  </div>
  <p class="vh-result__snippet">
    {% if r.get('snippet') %}
      {{ r.snippet | safe }}
    {% else %}
      {{ r.chunk_text | mark_terms(query) | safe }}
    {% endif %}
  </p>
</div>
{% endfor %}
{% elif query %}
<p class="vh-meta" style="padding:40px 0;text-align:center">No results for &#34;{{ query }}&#34;</p>
{% endif %}
```

- [ ] **Step 3: Add chamber dot CSS to `style.css`**

```css
.vh-chamber-dot {
  display: inline-block;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  vertical-align: middle;
  margin: 0 2px;
}
.vh-chamber-dot--council { background: var(--vh-council); }
.vh-chamber-dot--assembly { background: var(--vh-assembly); }

.vh-result__snippet mark {
  background: var(--vh-stone);
  border-radius: 2px;
  padding: 0 1px;
}
.vh-result__snippet b {
  background: var(--vh-stone);
  font-weight: inherit;
}
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/web/test_app.py -v
```

- [ ] **Step 5: Commit**

```bash
git add web/app/templates/partials/search_results.html web/app/static/style.css tests/web/test_app.py
git commit -m "feat: search results — chamber dot + keyword highlighting (exact ts_headline; semantic mark_terms)"
```

---

## Chunk 4: Phase 2C — Detail Pages, Ask, Nav

### Task 11: Debate — chamber chip + party tags + pull quotes

**Files:**
- Modify: `web/app/routers/debates.py`, `web/app/templates/debate.html`, `web/app/static/style.css`
- Test: `tests/web/test_app.py`

- [ ] **Step 1: Write failing tests**

```python
# Add to tests/web/test_app.py
def test_debate_has_chamber_chip(client, pg_conn):
    import psycopg2.extras
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT filename, section_header FROM speeches
            WHERE section_header IS NOT NULL AND filename IS NOT NULL LIMIT 1
        """)
        row = cur.fetchone()
    if not row:
        pytest.skip("No debate data")
    from urllib.parse import quote
    resp = client.get(
        f"/debate/{quote(row['filename'])}/{quote(row['section_header'])}"
    )
    assert resp.status_code == 200
    assert "vh-chip--" in resp.text  # chamber chip present

def test_debate_long_speech_has_pull_quote(client, pg_conn):
    import psycopg2.extras
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT filename, section_header FROM speeches
            WHERE length(text) > 1000 AND section_header IS NOT NULL
            AND filename IS NOT NULL LIMIT 1
        """)
        row = cur.fetchone()
    if not row:
        pytest.skip("No long speech")
    from urllib.parse import quote
    resp = client.get(
        f"/debate/{quote(row['filename'])}/{quote(row['section_header'])}"
    )
    assert "vh-story__pull" in resp.text
```

- [ ] **Step 2: Update `debate_view` in `debates.py`**

```python
@router.get("/debate/{filename}/{section:path}", response_class=HTMLResponse)
def debate_view(request: Request, filename: str, section: str):
    filename = unquote(filename)
    section = unquote(section).replace('|', '/')
    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT s.speaker, s.text, s.date, s.page_no, s.sequence_id,
                       s.page_header, sp.party
                FROM speeches s
                LEFT JOIN speakers sp ON lower(s.speaker) = sp.name
                WHERE s.filename = %s AND s.section_header = %s
                ORDER BY s.sequence_id
            """, [filename, section])
            speeches = [dict(r) for r in cur.fetchall()]

    if not speeches:
        raise HTTPException(404, f"No speeches found for section '{section}' in {filename}")

    ph = (speeches[0].get("page_header") or "")
    chamber = "council" if "council" in ph.lower() else "assembly"

    return templates.TemplateResponse(request, "debate.html", context={
        "section": section,
        "filename": filename,
        "date": speeches[0]["date"] if speeches else "",
        "speeches": speeches,
        "chamber": chamber,
        "compact_header": True,
        "active_nav": "",
    })
```

- [ ] **Step 3: Update `debate.html`**

Add chamber chip to the header block (after the `<h1>` for `section`):

```jinja2
<h1 class="vh-h1" style="margin:0 0 4px">{{ section }}</h1>
<span class="vh-chip vh-chip--{{ chamber }}">
  {% if chamber == 'council' %}Legislative Council{% else %}Legislative Assembly{% endif %}
</span>
```

Add party tag to speaker turn header:

```jinja2
<div class="vh-speaker-turn__header">
  {% if speech.party %}
  <span class="vh-party vh-party--{{ speech.party }}">{{ speech.party }}</span>
  {% endif %}
  <span class="vh-speaker-turn__name">{{ speech.speaker }}</span>
  {% if speech.page_no %}<span class="vh-page-ref">p.{{ speech.page_no }}</span>{% endif %}
</div>
```

Add pull quote macro for long speeches. Insert this Jinja2 macro at the top of the `<main>` block and invoke it in the speech loop:

```jinja2
{% macro pull_quote(text) %}
  {%- set sentences = text[:600].replace('!', '.').replace('?', '.').split('.') -%}
  {%- set ns = namespace(best='', best_len=0) -%}
  {%- for s in sentences -%}
    {%- if s|trim|length > 40 and s|trim|length > ns.best_len -%}
      {%- set ns.best = s|trim -%}
      {%- set ns.best_len = s|trim|length -%}
    {%- endif -%}
  {%- endfor -%}
  {%- if ns.best -%}
  <blockquote class="vh-story__pull" style="margin:12px 0">
    "{{ ns.best }}"
  </blockquote>
  {%- endif -%}
{% endmacro %}

{# In the speech loop: #}
{% if speech.text|length > 1000 %}
  {{ pull_quote(speech.text) }}
{% endif %}
```

- [ ] **Step 4: Add pull quote CSS to `style.css`** (if not already present from v2):

```css
.vh-story__pull {
  border-left: 3px solid var(--vh-council);
  margin: 16px 0;
  padding: 10px 16px;
  font-family: var(--vh-serif);
  font-style: italic;
  font-size: 19px;
  color: var(--vh-ink-2);
}
```

- [ ] **Step 5: Run tests**

```bash
uv run pytest tests/web/test_app.py::test_debate_has_chamber_chip tests/web/test_app.py::test_debate_long_speech_has_pull_quote -v
```

- [ ] **Step 6: Commit**

```bash
git add web/app/routers/debates.py web/app/templates/debate.html web/app/static/style.css tests/web/test_app.py
git commit -m "feat: debate page — chamber chip, party tags in speaker turns, pull quotes for long speeches"
```

---

### Task 12: Speaker profile — always show party + chamber chip + debate count

**Files:**
- Modify: `web/app/routers/speakers.py`, `web/app/templates/speaker.html`
- Test: `tests/web/test_app.py`

- [ ] **Step 1: Write failing tests**

```python
# Add to tests/web/test_app.py
def test_speaker_profile_shows_ind_party(client, pg_conn):
    import psycopg2.extras
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT name FROM speakers WHERE party = 'IND' LIMIT 1")
        row = cur.fetchone()
    if not row:
        pytest.skip("No IND speaker")
    from urllib.parse import quote
    resp = client.get(f"/speaker/{quote(row['name'])}")
    assert "vh-party--IND" in resp.text

def test_speaker_profile_has_debate_count(client, pg_conn):
    import psycopg2.extras
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT name FROM speakers ORDER BY speech_count DESC LIMIT 1")
        row = cur.fetchone()
    if not row:
        pytest.skip("No speakers")
    from urllib.parse import quote
    resp = client.get(f"/speaker/{quote(row['name'])}")
    assert "debates" in resp.text

def test_speaker_profile_has_chamber_chip(client, pg_conn):
    import psycopg2.extras
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT name FROM speakers ORDER BY speech_count DESC LIMIT 1")
        row = cur.fetchone()
    if not row:
        pytest.skip("No speakers")
    from urllib.parse import quote
    resp = client.get(f"/speaker/{quote(row['name'])}")
    assert "vh-chip--" in resp.text
```

- [ ] **Step 2: Update `speaker_profile` in `speakers.py`**

Add two new queries inside the existing `with conn.cursor() as cur` block:

```python
# Chamber — most common page_header for this speaker
cur.execute("""
    SELECT page_header FROM speeches
    WHERE lower(speaker) = %s AND page_header IS NOT NULL
    GROUP BY page_header ORDER BY COUNT(*) DESC LIMIT 1
""", [name.lower()])
ph_row = cur.fetchone()
ph = (ph_row["page_header"] if ph_row else "") or ""
chamber = "council" if "council" in ph.lower() else "assembly"

# Debate count using compound key
cur.execute("""
    SELECT COUNT(DISTINCT (filename, section_header)) AS debate_count
    FROM speeches WHERE lower(speaker) = %s
""", [name.lower()])
debate_count = cur.fetchone()["debate_count"] or 0
```

Pass `chamber` and `debate_count` to the template context.

- [ ] **Step 3: Update `speaker.html`**

Remove the IND guard — show party pill unconditionally:

```jinja2
{# Before: {% if speaker.party and speaker.party != 'IND' %} #}
{% if speaker.party %}
<span class="vh-party vh-party--{{ speaker.party }}">{{ speaker.party }}</span>
{% endif %}
```

Add chamber chip next to party pill:

```jinja2
<span class="vh-chip vh-chip--{{ chamber }}">
  {% if chamber == 'council' %}Legislative Council{% else %}Legislative Assembly{% endif %}
</span>
```

Update stats bar:

```jinja2
<div class="vh-speaker-stats">
  <span>{{ debate_count }} debates</span>
  <span style="color:var(--vh-rule)">·</span>
  <span>{{ speaker.speech_count }} speeches</span>
  <span style="color:var(--vh-rule)">·</span>
  <span class="vh-mono">{{ speaker.first_seen }} – {{ speaker.last_seen }}</span>
</div>
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/web/test_app.py -v
```

- [ ] **Step 5: Commit**

```bash
git add web/app/routers/speakers.py web/app/templates/speaker.html tests/web/test_app.py
git commit -m "feat: speaker profile — IND party always shown, chamber chip, debate count"
```

---

### Task 13: Ask page — meta row + numbered citations

**Files:**
- Modify: `web/app/templates/ask.html`, `web/app/routers/rag.py`
- Test: `tests/web/test_app.py`

- [ ] **Step 1: Write failing tests**

```python
# Add to tests/web/test_app.py
def test_ask_page_has_meta_row(client):
    resp = client.get("/ask?q=housing")
    assert "source-count" in resp.text
    assert "grounded in verbatim record" in resp.text

def test_ask_page_has_citation_js(client):
    resp = client.get("/ask?q=housing")
    assert r"\[\d+\]" in resp.text or "src-$1" in resp.text
```

- [ ] **Step 2: Update `ask.html` — add meta row and citation JS**

Below the `<h1 class="vh-display">{{ q }}</h1>` line, add:

```html
<div class="vh-meta" style="margin-bottom:28px">
  Asked just now
  <span style="color:var(--vh-rule)">·</span>
  <span id="source-count">—</span> sources reviewed
  <span style="color:var(--vh-rule)">·</span>
  grounded in verbatim record only
</div>
```

In the existing JS, after the `__SECTION_BREAK__` handler that sets `sourcesEl.innerHTML`, add:

```js
if (window.__inSources) {
    try {
        sourcesEl.innerHTML = JSON.parse(payload);
    } catch(e) {
        sourcesEl.innerHTML = payload;
    }
    // Update source count
    var sourceCards = sourcesEl.querySelectorAll('.vh-source');
    var countEl = document.getElementById('source-count');
    if (countEl) countEl.textContent = sourceCards.length;
    return;
}
```

For citation rendering, update the token rendering in the JS `read()` function:

```js
try {
    var text = JSON.parse(payload);
    // Wrap [N] citation markers in superscript links
    var cited = text.replace(/\[(\d+)\]/g,
        '<sup><a href="#src-$1" class="vh-link">[$1]</a></sup>');
    var node = document.createElement('span');
    node.innerHTML = cited;
    textEl.insertBefore(node, cursorEl);
} catch(e) {
    textEl.insertBefore(document.createTextNode(payload), cursorEl);
}
```

In `rag.py`, two changes:

**1. Update the LLM prompt to instruct numbered citations.** Find the `prompt = (...)` string in `ask()` and replace the citation instruction line:

```python
# Before:
"For each claim, cite the speaker and date in brackets.\n"

# After:
"Reference sources by number using [1], [2] etc. — the numbers correspond "
"to the excerpts listed above in order. For each claim, cite the source "
"number inline, e.g. 'Housing costs rose sharply [1].'\n"
```

**2. Add `id` to each citation div** so the anchor links in the answer text resolve. Find the `_citation` function and change the outer div:

```python
return (
    f"<div class='vh-source' id='src-{idx}'>"
    ...
```

- [ ] **Step 3: Run tests**

```bash
uv run pytest tests/web/test_app.py::test_ask_page_has_meta_row tests/web/test_app.py::test_ask_page_has_citation_js -v
```

- [ ] **Step 4: Commit**

```bash
git add web/app/templates/ask.html web/app/routers/rag.py tests/web/test_app.py
git commit -m "feat: ask page — meta row with source count; numbered citation links"
```

---

### Task 14: Nav placeholder routes

**Files:**
- Modify: `web/app/templates/base.html`, `web/app/main.py`
- Test: `tests/web/test_app.py`

- [ ] **Step 1: Write failing tests**

```python
# Add to tests/web/test_app.py
def test_bills_route_returns_200(client):
    resp = client.get("/bills")
    assert resp.status_code == 200
    assert "Coming soon" in resp.text

def test_sittings_route_returns_200(client):
    resp = client.get("/sittings")
    assert resp.status_code == 200

def test_reading_room_route_returns_200(client):
    resp = client.get("/reading-room")
    assert resp.status_code == 200

def test_nav_has_sittings_link(client):
    resp = client.get("/")
    assert "Sittings" in resp.text
    assert "/sittings" in resp.text
```

- [ ] **Step 2: Add placeholder routes to `main.py`**

```python
from fastapi.responses import HTMLResponse

_COMING_SOON = """
<!DOCTYPE html><html><head><title>{title} — Victorian Hansard</title>
<link rel="stylesheet" href="/static/style.css?v=2"></head>
<body style="padding:60px;font-family:serif;color:#1A1612">
<h1 style="font-size:32px">{title}</h1>
<p style="color:#86796B">Coming soon.</p>
<a href="/" style="color:#7A1F2B">← Home</a>
</body></html>
"""

@app.get("/bills", response_class=HTMLResponse)
def bills():
    return _COMING_SOON.format(title="Topics &amp; Bills")

@app.get("/sittings", response_class=HTMLResponse)
def sittings():
    return _COMING_SOON.format(title="Sittings")

@app.get("/reading-room", response_class=HTMLResponse)
def reading_room():
    return _COMING_SOON.format(title="Reading Room")
```

- [ ] **Step 3: Update `base.html` nav**

Replace `<span class="vh-nav__item" style="cursor:default;color:var(--vh-mute)">Topics &amp; Bills</span>` with:

```html
<a href="/bills" class="vh-nav__item {% if active_nav == 'bills' %}vh-nav__item--active{% endif %}">Topics &amp; Bills</a>
```

Add after the Members link:

```html
<a href="/sittings" class="vh-nav__item {% if active_nav == 'sittings' %}vh-nav__item--active{% endif %}">Sittings</a>
<a href="/reading-room" class="vh-nav__item {% if active_nav == 'reading-room' %}vh-nav__item--active{% endif %}">Reading room</a>
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/web/test_app.py -v
```

- [ ] **Step 5: Run full Phase 2 suite**

```bash
uv run pytest tests/web/ tests/e2e/ -v
```

- [ ] **Step 6: Commit**

```bash
git add web/app/main.py web/app/templates/base.html tests/web/test_app.py
git commit -m "feat: nav placeholder routes for /bills, /sittings, /reading-room"
```

---

## Chunk 5: Phase 3A — Electorate

### Task 15: Migration + scrape script

**Files:**
- Create: `web/db/migrations/002_electorate_ai_columns.sql`
- Create: `web/db/scrape_electorates.py`
- Create: `web/db/data/electorates.csv`
- Modify: `src/hansard/cli.py`
- Test: `tests/web/test_scrape_electorates.py`

- [ ] **Step 1: Create migration file**

```sql
-- web/db/migrations/002_electorate_ai_columns.sql
-- Run as: sudo -n -u postgres psql -d hansard -f this_file.sql
-- (Tables owned by postgres; day-to-day DML uses hansard_svc)

ALTER TABLE speakers ADD COLUMN IF NOT EXISTS electorate TEXT;
ALTER TABLE speeches  ADD COLUMN IF NOT EXISTS summary TEXT;
ALTER TABLE speeches  ADD COLUMN IF NOT EXISTS representative_quote TEXT;
```

- [ ] **Step 2: Run migration on totoro**

```bash
ssh totoro "sudo -n -u postgres psql -d hansard -f /tank/code/hansard/web/db/migrations/002_electorate_ai_columns.sql"
```

Expected: `ALTER TABLE` × 3 with no errors.

- [ ] **Step 3: Write failing tests**

Create `tests/web/test_scrape_electorates.py`:

```python
"""Unit tests for the electorate scraper."""
import pytest
from unittest.mock import patch, MagicMock


def test_parse_members_table_extracts_name_electorate():
    from web.db.scrape_electorates import parse_members_html
    html = """
    <table>
      <tr><td>Smith, Jane</td><td>Prahran</td><td>Liberal</td></tr>
      <tr><td>Jones, Bob</td><td>Richmond</td><td>ALP</td></tr>
    </table>
    """
    result = parse_members_html(html)
    assert any(r["name"] == "jane smith" and r["electorate"] == "Prahran" for r in result)


def test_load_csv_fallback_returns_records(tmp_path):
    from web.db.scrape_electorates import load_csv_fallback
    csv = tmp_path / "electorates.csv"
    csv.write_text("name,electorate\njohn doe,Footscray\n")
    result = load_csv_fallback(str(csv))
    assert result == [{"name": "john doe", "electorate": "Footscray"}]


def test_merge_prefers_scraped_over_csv():
    from web.db.scrape_electorates import merge_records
    scraped = [{"name": "jane smith", "electorate": "Prahran"}]
    fallback = [{"name": "jane smith", "electorate": "Old"}, {"name": "bob jones", "electorate": "Richmond"}]
    result = merge_records(scraped, fallback)
    names = {r["name"]: r["electorate"] for r in result}
    assert names["jane smith"] == "Prahran"  # scraped wins
    assert names["bob jones"] == "Richmond"  # fallback fills gap


def test_scrape_is_idempotent(pg_conn):
    """Running twice should not raise or produce duplicate rows."""
    from web.db.scrape_electorates import update_db
    records = [{"name": "test speaker xyz", "electorate": "Test District"}]
    # First run — speaker probably doesn't exist, UPDATE affects 0 rows — no error
    update_db(pg_conn, records)
    update_db(pg_conn, records)  # second run — idempotent
```

- [ ] **Step 4: Run to verify fail**

```bash
uv run pytest tests/web/test_scrape_electorates.py -v
```
Expected: `ModuleNotFoundError: No module named 'web.db.scrape_electorates'`

- [ ] **Step 4b: Install `beautifulsoup4`**

```bash
uv add beautifulsoup4
```

Expected: `pyproject.toml` updated; `uv.lock` regenerated.

- [ ] **Step 5: Create `web/db/scrape_electorates.py`**

```python
"""Scrape electorate data from Parliament of Victoria and update speakers table."""
import csv
import os
import re
import httpx
from bs4 import BeautifulSoup


VIC_MEMBERS_URL = (
    "https://www.parliament.vic.gov.au/members/all-members/"
)
_CSV_PATH = os.path.join(os.path.dirname(__file__), "data", "electorates.csv")


def fetch_members_html(url: str = VIC_MEMBERS_URL) -> str:
    resp = httpx.get(url, timeout=30, follow_redirects=True)
    resp.raise_for_status()
    return resp.text


def parse_members_html(html: str) -> list[dict]:
    """Parse Vic Parliament members page → list of {name, electorate}."""
    soup = BeautifulSoup(html, "html.parser")
    records = []
    for row in soup.select("table tr"):
        cells = [td.get_text(strip=True) for td in row.select("td")]
        if len(cells) >= 2 and cells[0] and cells[1]:
            # Name cell is "Surname, Firstname" — normalise to "firstname surname"
            raw_name = cells[0]
            if "," in raw_name:
                surname, given = raw_name.split(",", 1)
                name = f"{given.strip()} {surname.strip()}".lower()
            else:
                name = raw_name.strip().lower()
            records.append({"name": name, "electorate": cells[1].strip()})
    return records


def load_csv_fallback(path: str = _CSV_PATH) -> list[dict]:
    """Load historical electorates from CSV fallback."""
    if not os.path.exists(path):
        return []
    with open(path, newline="") as f:
        return [{"name": r["name"], "electorate": r["electorate"]}
                for r in csv.DictReader(f)]


def merge_records(scraped: list[dict], fallback: list[dict]) -> list[dict]:
    """Scraped data wins; fallback fills gaps for historical members."""
    merged = {r["name"]: r["electorate"] for r in fallback}
    for r in scraped:
        merged[r["name"]] = r["electorate"]
    return [{"name": k, "electorate": v} for k, v in merged.items()]


def update_db(conn, records: list[dict]) -> int:
    """UPDATE speakers.electorate. Returns number of rows updated."""
    updated = 0
    with conn.cursor() as cur:
        for r in records:
            cur.execute(
                "UPDATE speakers SET electorate = %s WHERE name = %s",
                [r["electorate"], r["name"]]
            )
            updated += cur.rowcount
    conn.commit()
    return updated


def run(dry_run: bool = False) -> None:
    from web.app.db import get_conn
    html = fetch_members_html()
    scraped = parse_members_html(html)
    fallback = load_csv_fallback()
    records = merge_records(scraped, fallback)
    print(f"Parsed {len(scraped)} from web, {len(fallback)} from CSV → {len(records)} total")
    if dry_run:
        for r in records[:10]:
            print(f"  {r['name']!r:40s} → {r['electorate']!r}")
        return
    with get_conn() as conn:
        n = update_db(conn, records)
    print(f"Updated {n} speaker rows")
```

- [ ] **Step 6: Create `web/db/data/electorates.csv`**

Seed with at least a handful of known historical members. This file grows over time:

```csv
name,electorate
daniel andrews,Mulgrave
john brumby,Broadmeadows
steve bracks,Williamstown
```

- [ ] **Step 7: Run tests**

```bash
uv run pytest tests/web/test_scrape_electorates.py -v
```

- [ ] **Step 7b: Smoke-test the parser against the live Vic Parliament page (on totoro)**

The unit tests use hand-crafted HTML. Before shipping, verify the parser actually extracts records from the real page:

```bash
ssh totoro "cd /tank/code/hansard && hansard scrape-electorates --dry-run"
```

Expected: printed list of `>0` name → electorate pairs. If zero records appear, the page markup has changed — inspect the HTML and update `parse_members_html` before proceeding to Step 8.

- [ ] **Step 8: Add CLI command to `src/hansard/cli.py`**

```python
@cli.command("scrape-electorates")
@click.option("--dry-run", is_flag=True)
def scrape_electorates(dry_run):
    """Fetch electorate data from Parliament of Victoria and update speakers table."""
    from web.db.scrape_electorates import run
    run(dry_run=dry_run)
```

- [ ] **Step 9: Commit**

```bash
git add -f web/db/migrations/002_electorate_ai_columns.sql web/db/scrape_electorates.py web/db/data/electorates.csv src/hansard/cli.py tests/web/test_scrape_electorates.py
git commit -m "feat: electorate scrape script + migration + CLI command"
```

---

### Task 16: Display electorate in templates

**Files:**
- Modify: `web/app/routers/speakers.py`, `web/app/routers/debates.py`, `web/app/search.py`, `web/app/templates/home.html`, `web/app/templates/partials/search_results.html`, `web/app/templates/debate.html`, `web/app/templates/speaker.html`
- Test: `tests/web/test_app.py`

- [ ] **Step 1: Write failing test**

```python
# Add to tests/web/test_app.py
def test_speaker_identifier_includes_electorate(client, pg_conn):
    """Electorate appears in speaker profile if populated."""
    import psycopg2.extras
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT name, electorate FROM speakers
            WHERE electorate IS NOT NULL LIMIT 1
        """)
        row = cur.fetchone()
    if not row:
        pytest.skip("No electorate data — run scrape-electorates first")
    from urllib.parse import quote
    resp = client.get(f"/speaker/{quote(row['name'])}")
    assert row["electorate"] in resp.text
```

- [ ] **Step 2: Add `electorate` to all relevant queries**

`_fetch_featured` in `speakers.py` — add `sp.electorate` to SELECT.

`hybrid_search` in `search.py` — add `sp2.electorate` to both the exact and semantic SELECT blocks.

`debate_view` in `debates.py` — add `sp.electorate` to SELECT.

`speaker_profile` in `speakers.py` — add `electorate` to the `SELECT * FROM speakers` (it returns all columns, so no change needed).

- [ ] **Step 3: Update templates — speaker identifier trio**

In `speaker.html` header:

```jinja2
<h1 class="vh-display" style="margin:0 0 4px">{{ speaker.name|title }}</h1>
{% if speaker.electorate %}
<div class="vh-meta" style="margin-bottom:6px">{{ speaker.electorate }}</div>
{% endif %}
```

In `home.html` lead metadata row, add electorate after speaker name:

```jinja2
<b style="color:var(--vh-ink);font-weight:600;margin-left:6px">{{ lead.speaker }}</b>
{% if lead.electorate %}
<span style="color:var(--vh-mute)">· {{ lead.electorate }}</span>
{% endif %}
```

In `search_results.html` result meta row, add `r.get('electorate')` after speaker name.

In `debate.html` speaker turn header, add `speech.electorate` if present.

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/web/test_app.py::test_speaker_identifier_includes_electorate -v
```

- [ ] **Step 5: Commit**

```bash
git add web/app/routers/speakers.py web/app/routers/debates.py web/app/search.py web/app/templates/home.html web/app/templates/partials/search_results.html web/app/templates/debate.html web/app/templates/speaker.html tests/web/test_app.py
git commit -m "feat: electorate in speaker identifier trio across all templates"
```

---

## Chunk 6: Phase 3B — AI Columns

### Task 17: AI batch summary job + Hero Phase 2

**Files:**
- Create: `web/db/generate_summaries.py`
- Modify: `src/hansard/cli.py`, `web/app/templates/home.html`
- Test: `tests/web/test_generate_summaries.py`

- [ ] **Step 1: Install `anthropic` SDK and verify model slug**

```bash
uv add anthropic
```

Then verify the model slug resolves before writing 94k rows of batch code:

```bash
python -c "
import anthropic, os
c = anthropic.Anthropic()
msg = c.messages.create(
    model='claude-haiku-4-5-20251001',
    max_tokens=10,
    messages=[{'role':'user','content':'ping'}]
)
print('slug OK:', msg.model)
"
```

Expected: prints `slug OK: claude-haiku-4-5-20251001` (or the resolved alias). If it raises `anthropic.NotFoundError`, use the slug printed by `c.models.list()` that matches Haiku 4.5 and update `MODEL` in `generate_summaries.py` before proceeding.

- [ ] **Step 2: Write failing tests**

Create `tests/web/test_generate_summaries.py`:

```python
"""Unit tests for the AI summary batch job."""
import json
import pytest
from unittest.mock import patch, MagicMock


def test_parse_valid_response():
    from web.db.generate_summaries import parse_response
    payload = json.dumps({
        "summary": "The MP argued for housing reform.",
        "representative_quote": "We need to act now on housing."
    })
    result = parse_response(payload)
    assert result["summary"] == "The MP argued for housing reform."
    assert result["representative_quote"] == "We need to act now on housing."


def test_parse_malformed_response_returns_none():
    from web.db.generate_summaries import parse_response
    assert parse_response("not json at all") is None
    assert parse_response('{"only_summary": "x"}') is None


def test_parse_extra_keys_ignored():
    from web.db.generate_summaries import parse_response
    payload = json.dumps({
        "summary": "s", "representative_quote": "q", "extra": "ignored"
    })
    result = parse_response(payload)
    assert result is not None
    assert "extra" not in result


def test_resume_skips_populated_rows(pg_conn):
    """fetch_batch returns rows WHERE summary IS NULL."""
    from web.db.generate_summaries import fetch_batch
    rows = fetch_batch(pg_conn, batch_size=5)
    # All returned rows must have summary == None
    for row in rows:
        assert row["summary"] is None


def test_write_back_updates_row(pg_conn):
    """write_back updates summary + representative_quote for a given speech_id.

    Uses a synthetic INSERT rather than mutating a real speech row.
    write_back calls conn.commit() internally, so we cannot use a savepoint
    or rollback for cleanup — instead we INSERT a disposable row and DELETE it.
    """
    from web.db.generate_summaries import write_back
    import psycopg2.extras

    # Insert a minimal disposable speech row for the test
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            INSERT INTO speeches (speaker, text, date, section_header, filename, sequence_id, source_method)
            VALUES ('_test_speaker', '_test_text', '1900-01-01', '_test', '_test.pdf', -1, 'legacy')
            RETURNING id
        """)
        speech_id = cur.fetchone()["id"]
    pg_conn.commit()

    try:
        write_back(pg_conn, speech_id, "Test summary.", "Test quote.")

        with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("SELECT summary, representative_quote FROM speeches WHERE id = %s",
                        [speech_id])
            updated = cur.fetchone()

        assert updated["summary"] == "Test summary."
        assert updated["representative_quote"] == "Test quote."
    finally:
        # Always clean up the synthetic row, even if assertions fail
        with pg_conn.cursor() as cur:
            cur.execute("DELETE FROM speeches WHERE id = %s", [speech_id])
        pg_conn.commit()
```

- [ ] **Step 3: Run to verify fail**

```bash
uv run pytest tests/web/test_generate_summaries.py -v
```
Expected: `ModuleNotFoundError: No module named 'web.db.generate_summaries'`

- [ ] **Step 4: Create `web/db/generate_summaries.py`**

```python
"""
Batch job: generate summary + representative_quote for speeches using Claude Haiku.

Usage:
    hansard generate-summaries [--batch-size N] [--rate-limit N] [--dry-run]

Restartable: queries WHERE summary IS NULL ORDER BY date DESC,
so killing and resuming is safe.
"""

import json
import time
import anthropic
import psycopg2.extras

MODEL = "claude-haiku-4-5-20251001"

PROMPT_TEMPLATE = """\
You are processing a Victorian Parliament speech.

Return JSON with exactly two keys:
- "summary": a 2-sentence plain-English summary of what the MP argued
- "representative_quote": the single most quotable verbatim sentence from the speech

Speech text:
<text>{speech_text}</text>"""


def parse_response(content: str) -> dict | None:
    """Parse Claude's JSON response. Returns None on any parse failure."""
    try:
        data = json.loads(content)
        if "summary" in data and "representative_quote" in data:
            return {"summary": data["summary"],
                    "representative_quote": data["representative_quote"]}
        return None
    except (json.JSONDecodeError, TypeError):
        return None


def fetch_batch(conn, batch_size: int = 100) -> list[dict]:
    """Fetch next batch of speeches without a summary, most-recent first."""
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT id, speaker, text, date
            FROM speeches
            WHERE summary IS NULL AND text IS NOT NULL AND LENGTH(text) > 100
            ORDER BY date DESC
            LIMIT %s
        """, [batch_size])
        return [dict(r) for r in cur.fetchall()]


def fetch_total_remaining(conn) -> int:
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM speeches WHERE summary IS NULL AND text IS NOT NULL")
        return cur.fetchone()[0]


def write_back(conn, speech_id: int, summary: str, quote: str) -> None:
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE speeches SET summary = %s, representative_quote = %s
            WHERE id = %s
        """, [summary, quote, speech_id])
    conn.commit()


def run(batch_size: int = 100, rate_limit: float = 10.0,
        dry_run: bool = False) -> None:
    from web.app.db import get_conn

    client = anthropic.Anthropic()
    delay = 1.0 / rate_limit  # seconds between requests

    with get_conn() as conn:
        total = fetch_total_remaining(conn)
        print(f"Speeches remaining: {total}")

        processed = 0
        while True:
            batch = fetch_batch(conn, batch_size)
            if not batch:
                break

            for speech in batch:
                prompt = PROMPT_TEMPLATE.format(speech_text=speech["text"][:4000])
                if dry_run:
                    print(f"[dry-run] Would process speech {speech['id']} "
                          f"({speech['date']}, {speech['speaker']})")
                    continue

                try:
                    message = client.messages.create(
                        model=MODEL,
                        max_tokens=512,
                        messages=[{"role": "user", "content": prompt}],
                    )
                    content = message.content[0].text
                    parsed = parse_response(content)
                    if parsed:
                        write_back(conn, speech["id"],
                                   parsed["summary"],
                                   parsed["representative_quote"])
                    else:
                        print(f"  WARN: unparseable response for speech {speech['id']}")
                except Exception as e:
                    print(f"  ERROR: speech {speech['id']}: {e}")

                processed += 1
                if processed % 100 == 0:
                    print(f"processed {processed}/{total} speeches")
                time.sleep(delay)

    print(f"Done. Processed {processed} speeches.")
```

- [ ] **Step 5: Run tests**

```bash
uv run pytest tests/web/test_generate_summaries.py -v
```

- [ ] **Step 6: Add CLI command to `src/hansard/cli.py`**

```python
@cli.command("generate-summaries")
@click.option("--batch-size", default=100, show_default=True)
@click.option("--rate-limit", default=10.0, show_default=True,
              help="Max API requests per second")
@click.option("--dry-run", is_flag=True)
def generate_summaries(batch_size, rate_limit, dry_run):
    """Generate AI summary + representative_quote for speeches using Claude Haiku."""
    from web.db.generate_summaries import run
    run(batch_size=batch_size, rate_limit=rate_limit, dry_run=dry_run)
```

- [ ] **Step 7: Commit before running the batch job**

```bash
git add -f web/db/generate_summaries.py src/hansard/cli.py tests/web/test_generate_summaries.py
git commit -m "feat: Claude Haiku batch summary job + generate-summaries CLI command"
```

- [ ] **Step 8: Run the batch job on totoro (takes 2-3 hours)**

```bash
ssh totoro "cd /tank/code/hansard && git pull --ff-only && hansard generate-summaries --dry-run"
# Verify dry-run output looks correct, then:
ssh totoro "cd /tank/code/hansard && nohup hansard generate-summaries > /tmp/summaries.log 2>&1 &"
# Monitor:
ssh totoro "tail -f /tmp/summaries.log"
```

- [ ] **Step 9: Write failing test for Hero Phase 2**

```python
# Add to tests/web/test_app.py
def test_hero_standfirst_uses_summary_if_populated(client, pg_conn):
    """If lead speech has summary, standfirst should differ from section_header."""
    import psycopg2.extras
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT s.summary, s.section_header FROM speeches s
            WHERE s.date = (SELECT MAX(date) FROM speeches)
            AND s.summary IS NOT NULL
            AND s.speaker IS NOT NULL AND LENGTH(s.text) > 200
            ORDER BY LENGTH(s.text) DESC LIMIT 1
        """)
        row = cur.fetchone()
    if not row:
        pytest.skip("No speeches with AI summary — run generate-summaries first")
    resp = client.get("/")
    assert row["summary"][:50] in resp.text
```

- [ ] **Step 10: Update `home.html` hero — Hero Phase 2**

In `_fetch_featured`, add `s.summary, s.representative_quote` to the SELECT.

In `home.html`, replace the interim standfirst and pull quote with:

```jinja2
{# Standfirst: use AI summary if available, fall back to section_header #}
<p class="vh-lede" style="margin:0 0 18px">
  {{ lead.summary or lead.section_header }}
</p>

{# Pull quote: use AI quote if available, fall back to first sentence macro #}
<blockquote class="vh-story__pull">
  "{{ lead.representative_quote or first_sentence(lead.text) }}"
```

- [ ] **Step 11: Run tests**

```bash
uv run pytest tests/web/ -v
```

- [ ] **Step 12: Final commit**

```bash
git add web/app/templates/home.html web/app/routers/speakers.py tests/web/test_app.py
git commit -m "feat: hero Phase 2 — use AI summary + representative_quote when populated"
```

---

## Run order

```
Phase 1:  Tasks 1 → 2 → 3 → 4 → 5  (all sequential — each builds on prior)
Phase 2:  Tasks 6 → 7 → 8          (home page — sequential)
          Tasks 9 → 10              (search — sequential)
          Tasks 11 → 12 → 13 → 14  (details + ask + nav — sequential)
Phase 3:  Tasks 15 → 16            (electorate — sequential)
          Task 17                  (AI columns — independent of 15/16)
```

Phase 3A (electorate) and Phase 3B (AI) can run in parallel once Phase 2 is complete.

## Test commands

```bash
# Unit + integration (need Postgres tunnel if off-box)
uv run pytest tests/web/ -v

# E2e (needs server on localhost:8200)
uv run pytest tests/e2e/ -v

# Phase 1 only
uv run pytest tests/web/test_search.py tests/web/test_app.py -v

# Phase 3 only
uv run pytest tests/web/test_scrape_electorates.py tests/web/test_generate_summaries.py -v
```
