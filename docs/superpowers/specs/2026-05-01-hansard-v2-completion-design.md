# Hansard V2 Completion — Design Spec

**Date:** 2026-05-01
**Status:** Approved for implementation
**Predecessor:** `2026-04-25-hansard-v2-redesign-design.md` (original v2 spec)
**Audit:** `2026-05-01-ui-design-audit.md` (gap analysis)

---

## Overview

The v2 redesign was partially implemented. This spec covers the remaining work in three phases:

- **Phase 1** — Fix 8 broken/wrong items. No new DB columns. Ships immediately.
- **Phase 2** — Build additive features missing from the original spec. No new DB columns. Queries only.
- **Phase 3** — New DB columns: electorate scrape and AI-generated speech summaries.

Each phase is independently deployable. Phase 3 has two parallel workstreams (electorate and AI) that do not depend on each other.

---

## Phase 1 — Bug Fixes

All changes are template or router edits. No migrations, no new queries beyond what is described.

### 1.1 Filter sidebar wiring

**Files:** `web/app/search.py`, `web/app/routers/search.py`, `web/app/templates/search.html`

`hybrid_search()` signature gains three new keyword params:

```python
def hybrid_search(conn, query, *, speaker=None, chamber=None, era=None,
                  party=None, mode="semantic", limit=20):
```

Inside `hybrid_search`, each non-empty list adds a WHERE clause. An empty list means the filter is omitted entirely — no filter = all results pass through.

- `chamber`: `page_header` is stored in `chunks.metadata` JSONB. Access via `metadata->>'page_header'`. When non-empty, add: `AND (metadata->>'page_header' ILIKE '%assembly%' OR metadata->>'page_header' ILIKE '%council%')` with the OR scoped to only the values present in the list. An empty `chamber` list adds nothing.
- `era`: map each value through the existing `ERAS` dict to a `(start, end)` date pair. Multiple era values produce an **OR** across ranges (a speech can only be in one era). Close the 60-day gap in `ERAS` by extending `"andrews"` end to `"2022-11-25"`. The `"allan"` era has `end=None` (open-ended); handle it with `date >= %s` instead of `BETWEEN`. Build the clause dynamically:

  ```python
  era_clauses, era_params = [], []
  for era_key in era:
      start, end = ERAS[era_key]
      if end is None:
          era_clauses.append("date >= %s")
          era_params.append(start)
      else:
          era_clauses.append("date BETWEEN %s AND %s")
          era_params.extend([start, end])
  if era_clauses:
      where += f" AND ({' OR '.join(era_clauses)})"
  ```

  An empty `era` list adds nothing.
- `party`: `AND sp.party = ANY(%s)` via the existing speakers JOIN. An empty `party` list adds nothing.

`do_search` in `routers/search.py` passes all three through:

```python
results = hybrid_search(conn, q, speaker=speaker.strip() or None,
                        chamber=chamber, era=era, party=party,
                        mode=mode, limit=20)
```

The input element's standalone `hx-post` gains `hx-include="closest form"` so keystrokes carry filter state:

```html
hx-include="closest form"
```

### 1.2 Exact vs Semantic search modes

**File:** `web/app/search.py`

`hybrid_search` branches on `mode`:

- `"semantic"` — existing vector cosine similarity path (unchanged)
- `"exact"` — existing `tsvector` GIN path only; skips embedding lookup entirely

`do_search` passes `mode` through from the form field (already received, currently discarded).

### 1.3 `p.None` suppression

**Files:** `home.html`, `debate.html`, `speaker.html`, `partials/search_results.html`

Every occurrence of `p.{{ x.page_no }}` (and variants) wrapped:

```jinja2
{% if x.page_no %}<span class="vh-mono">p.{{ x.page_no }}</span>{% endif %}
```

Four occurrences total.

### 1.4 Party in search results

**File:** `web/app/search.py`, `web/app/templates/partials/search_results.html`

`hybrid_search` adds to its result dicts the speaker's `party`, sourced from the existing `speakers` JOIN (already present in `_fetch_featured`, needs adding to the chunks query). Template replaces hardcoded `vh-party--IND`:

```jinja2
<span class="vh-party vh-party--{{ r.get('party', 'IND') }}">{{ r.get('party', 'IND') }}</span>
```

### 1.5 Party in speaker cards

**File:** `web/app/routers/speakers.py`, `web/app/templates/partials/speaker_cards.html`

`_fetch_speakers` query adds `party` to the SELECT:

```sql
SELECT name, first_seen, last_seen, speech_count, party
FROM speakers WHERE ...
```

`speaker_cards.html` renders `vh-party` pill using `s.party`.

### 1.6 Full speech auto-expands

**File:** `web/app/templates/debate.html`

All speech turns initialise with `open: true`:

```html
x-data="{ open: true }"
```

The collapse toggle and "Read more" / "Collapse" button remain for navigation on multi-speaker debates, but the initial state is always expanded.

### 1.7 Filename removed from debate header

**File:** `web/app/templates/debate.html`

Delete:

```html
<div class="vh-meta">{{ filename }}</div>
```

The `section` variable (bill/debate title) rendered as `vh-h1` is sufficient.

---

## Phase 2 — Additive Features

No new DB columns. New queries and template changes only.

### 2.1 Home — Hero interim fix

**File:** `web/app/templates/home.html`

Replace the three overlapping text-slice slots:

| Slot | Before | After |
|---|---|---|
| h1 (`vh-display`) | `lead.text[:120]` | `lead.speaker` |
| Standfirst (`vh-lede`) | `lead.text[120:320]` | `lead.section_header` |
| Pull quote | `lead.text[80:220]` | First complete sentence of `lead.text` (split on `.!?`, index 0) |

The pull quote extraction is a Jinja2 macro — no backend change needed.

### 2.2 Home — Date filter pills

**Files:** `web/app/routers/speakers.py`, `web/app/templates/home.html`

Four pills rendered below the edition eyebrow:

```
This week  |  Last week  |  2026  |  All
```

Each pill is an anchor: `href="/?since=week"`, `href="/?since=last_week"`, `href="/?since=year"`, `href="/"`.

`home()` router reads `since: str = Query(default="all")` and adjusts the `WHERE date >= …` clause in `_fetch_featured`. Active pill gets `vh-chip--active` style.

### 2.3 Home — Members table

**Files:** `web/app/templates/partials/speaker_cards.html`, `web/app/static/style.css`, `web/app/routers/speakers.py`

Replace the `vh-speaker-grid` card layout with a `<table>`. Columns:

| Column | Source | Notes |
|---|---|---|
| Name | `s.name` | Link to `/speaker/{name}` |
| Party | `s.party` | `vh-party` pill |
| Era | `s.first_seen` – `s.last_seen` | Year range, mono font |
| Speeches | `s.speech_count` | Right-aligned |
| Activity | sparkline SVG | Inline `<polyline>`, 40×16px |

**Sparkline query** — run once per `/speakers` request, regardless of era/party filter state (the sparkline shows all-time activity, not the filtered subset):

```sql
SELECT lower(speaker) AS spk, EXTRACT(year FROM date)::int AS yr, COUNT(*) AS n
FROM speeches
GROUP BY lower(speaker), yr
ORDER BY lower(speaker), yr
```

Result assembled into a `dict[name, list[(year, count)]]` and passed to the template as `sparklines`. Each row renders a `<svg>` with a `<polyline>` whose points are computed inline in Jinja2. The sparkline is computed independently of the era/party member filter — it always shows the speaker's full career activity.

### 2.4 Home — Members filters

**File:** `web/app/templates/home.html`, `web/app/routers/speakers.py`

Two filter rows above the members table:

- Era checkboxes (same labels as search sidebar)
- Party pills (ALP / LIB/NAT / GRN / IND)

Filter state appended as query params to `hx-get="/speakers"`. `/speakers` route reads `era` and `party` params and filters the SQL accordingly.

The home page date filter pills (`/?since=week` etc.) are plain anchor tags — clicking one does a full-page reload of `/`, which re-renders both the hero and the members table. The active pill is rendered server-side (the `since` query param is in the URL). When the user subsequently filters members via HTMX, the swap target is `#speaker-grid` — the pills are outside this target and are never touched. The active pill class therefore persists naturally with no extra mechanism needed. No hidden input is required.

### 2.5 Search — Right aside

**File:** `web/app/templates/search.html`, `web/app/static/style.css`

`vh-search-layout` CSS grid updated from two to three columns:

```css
grid-template-columns: 260px 1fr 240px;
```

Aside content is static HTML — no partial, no backend change:

**How search works**
> Semantic finds speeches by meaning using BGE-M3 embeddings — good for concepts and themes.
> Exact matches your words literally using full-text search — good for names, bill titles, quoted phrases.

**Filters**
> Chamber — Assembly or Council.
> Era — filters by the Premier in office at the time of the speech.
> Party — filters by the speaker's party affiliation.

### 2.6 Search — Static corpus histogram

**Files:** `web/app/routers/search.py`, `web/app/templates/search.html`

Both `GET /search` and `POST /search` run:

```sql
SELECT EXTRACT(year FROM date)::int AS yr, COUNT(*) AS n
FROM speeches GROUP BY yr ORDER BY yr
```

Result passed as `year_counts: list[(yr, n)]`. Rendered in the aside as an inline SVG — one `<rect>` per year, height proportional to `n / max(n)`, 48px tall canvas, 8px wide bars with 1px gap. Read-only, no Alpine.js.

### 2.7 Search — Result card improvements

**Files:** `web/app/search.py`, `web/app/templates/partials/search_results.html`

**Chamber dot:** `hybrid_search` returns `page_header` (already in `chunks.metadata`). Template renders a 7px inline `<span>` coloured `var(--vh-council)` or `var(--vh-assembly)` based on `'council' in page_header.lower()`.

**Keyword `<mark>` highlighting:**

- Exact mode: `hybrid_search` uses `ts_headline(text, plainto_tsquery(%s), 'MaxFragments=1,MaxWords=30,MinWords=15')` and returns the result as `snippet`. Template renders `{{ r.snippet | safe }}` — Postgres wraps matched terms in `<b>` tags; CSS targets `b` within `.vh-result__snippet` and applies `background: var(--vh-stone)`.
- Semantic mode: a Jinja2 filter `mark_terms` splits the query on whitespace and HTML-escapes the chunk text first (via `markupsafe.escape`), then wraps case-insensitive term occurrences in `<mark>`. Registered on the centralised `Jinja2Templates` instance in `web/app/main.py` (not in individual routers). Template renders with `{{ r.chunk_text | mark_terms(query) | safe }}` — the `| safe` is safe only because `markupsafe.escape` has already run.

### 2.8 Debate — Chamber chip + party tags

**Files:** `web/app/routers/debates.py`, `web/app/templates/debate.html`

`debate_view` query adds `LEFT JOIN speakers sp ON lower(s.speaker) = sp.name`, returning `sp.party` per speech row.

Chamber derived from `speeches[0]["page_header"]` in the router with a null guard:

```python
ph = (speeches[0].get("page_header") or "")
chamber = "council" if "council" in ph.lower() else "assembly"
```

`debate_view` query must SELECT `page_header` (currently absent — add it). Passed to template context.

Template additions:
- `vh-chip--council` or `vh-chip--assembly` beside the h1
- `vh-party--{{ speech.party }}` pill in each speaker turn header

### 2.9 Debate — Pull quotes for long speeches

**File:** `web/app/templates/debate.html`

When `speech.text|length > 1000`, extract the longest sentence from the first 600 chars (Jinja2 macro: split on `.!?`, filter length > 40, pick `max`). Render as:

```html
<blockquote class="vh-story__pull">
  "{{ pull_sentence }}"
</blockquote>
```

Inserted between the first visible paragraph and the Alpine.js collapse toggle. Always visible regardless of collapsed state.

### 2.10 Speaker profile — improvements

**Files:** `web/app/routers/speakers.py`, `web/app/templates/speaker.html`

**Always show party including IND:** Remove `{% if speaker.party and speaker.party != 'IND' %}` guard.

**Chamber chip:** New query in `speaker_profile`:

```sql
SELECT page_header FROM speeches
WHERE lower(speaker) = %s
GROUP BY page_header ORDER BY COUNT(*) DESC LIMIT 1
```

Pass as `chamber` to template context. Render `vh-chip` beside the party pill.

**Debate count:** New query in `speaker_profile`. `section_header` alone is not a unique debate identifier (e.g. "Questions Without Notice" repeats across hundreds of sitting days). Use `(filename, section_header)` as the compound key — `filename` is unique per sitting day:

```sql
SELECT COUNT(DISTINCT (filename, section_header)) AS debate_count
FROM speeches WHERE lower(speaker) = %s
```

Render alongside speech count in stats bar: `{{ debate_count }} debates · {{ speech_count }} speeches`.

### 2.11 Ask page — Meta row + citations

**File:** `web/app/templates/ask.html`, `web/app/routers/rag.py`

**Meta row:** Static row beneath the question h1:

```
Asked just now · <span id="source-count">—</span> sources reviewed · grounded in verbatim record only
```

The JS renderer updates `source-count` after the `__SECTION_BREAK__` sentinel by counting rendered source cards.

**Numbered citations:** `rag.py` emits `[1]`, `[2]` etc. markers inline in the streamed answer text when it references a source. The JS renderer wraps bare `[N]` patterns with:

```js
text.replace(/\[(\d+)\]/g, '<sup><a href="#src-$1" class="vh-link">[$1]</a></sup>')
```

Each source card in the sources section receives `id="src-N"`.

### 2.12 Nav — Placeholder routes

**Files:** `web/app/templates/base.html`, `web/app/main.py`

- `Topics & Bills` `<span>` upgraded to `<a href="/bills">`.
- `Sittings` and `Reading room` added as `<a>` nav items pointing to `/sittings` and `/reading-room`.
- Three new routes return 200 with a minimal "Coming soon" page (inline in `main.py`, no new template file).

---

## Phase 3 — New DB + AI

Two parallel workstreams. Either can ship independently.

### Workstream A — Electorate

**Migration:**

```sql
ALTER TABLE speakers ADD COLUMN electorate TEXT;
```

**Scrape script (`web/db/scrape_electorates.py`):**

- Fetches Parliament of Victoria current members list (single HTTP GET, HTML table parse).
- Parses name → electorate pairs.
- Curated CSV fallback (`web/db/data/electorates.csv`) covers historical members absent from the current list.
- Updates `speakers.electorate` with `UPDATE speakers SET electorate = %s WHERE name = %s`.
- Idempotent — safe to re-run when memberships change.
- Exposed as `hansard scrape-electorates` CLI command via the existing `click` entry point.

**Display:** Electorate added to the speaker identifier trio everywhere a speaker is named:

```
{{ speaker.name }} · {{ speaker.electorate }} · [party pill]
```

Locations: hero card metadata row, search result cards, debate speaker turn headers, speaker profile page header.

**Affected templates:** `home.html`, `partials/search_results.html`, `debate.html`, `speaker.html`.

**Affected queries:** `_fetch_featured`, `hybrid_search`, `debate_view`, `speaker_profile` — each gains `sp.electorate` in the SELECT.

---

### Workstream B — AI Columns

**Migration:**

```sql
ALTER TABLE speeches ADD COLUMN summary TEXT;
ALTER TABLE speeches ADD COLUMN representative_quote TEXT;
```

**Batch job (`web/db/generate_summaries.py`):**

- Iterates `WHERE summary IS NULL ORDER BY date DESC LIMIT 100` in batches (most-recent first so the hero benefits immediately).
- Uses the `anthropic` Python SDK directly (not the `llm` package used in `rag.py`). Model slug: `claude-haiku-4-5-20251001`. Install: `uv add anthropic`.
- For each speech, calls Claude Haiku with:

```
You are processing a Victorian Parliament speech.

Return JSON with exactly two keys:
- "summary": a 2-sentence plain-English summary of what the MP argued
- "representative_quote": the single most quotable verbatim sentence from the speech

Speech text:
<text>{speech_text}</text>
```

- Parses JSON response, writes `summary` and `representative_quote` back to the row.
- Restartable — the `WHERE summary IS NULL` condition means kill-and-resume works at any point.
- Rate-limited: 10 requests/second, configurable via `--rate-limit` flag.
- Progress logged to stdout: `processed 1000/94231 speeches`.
- Exposed as `hansard generate-summaries` CLI command.

**Estimated cost:** ~$3 USD for the full 94k corpus at Haiku pricing.
**Estimated runtime:** 2–3 hours on totoro with 10 req/s limit.

**Hero Phase 2** (after batch job completes):

`home.html` replaces the Phase 1 interim fix:

| Slot | Phase 1 interim | Phase 2 AI |
|---|---|---|
| h1 | `lead.speaker` | `lead.speaker` (unchanged) |
| Standfirst | `lead.section_header` | `lead.summary` |
| Pull quote | First sentence of `lead.text` | `lead.representative_quote` |

One template change, no router change.

---

## File Changes Summary

### Phase 1

| File | Change |
|---|---|
| `web/app/search.py` | Add `chamber`, `era`, `party`, `mode` params to `hybrid_search` |
| `web/app/routers/search.py` | Pass all filter params + `mode` through to `hybrid_search` |
| `web/app/templates/search.html` | Add `hx-include="closest form"` to input `hx-post` |
| `web/app/templates/partials/search_results.html` | Dynamic party from result dict; suppress `p.None` |
| `web/app/templates/home.html` | Suppress `p.None` |
| `web/app/templates/debate.html` | Remove filename div; `open: true` default; suppress `p.None` |
| `web/app/templates/speaker.html` | Suppress `p.None` |
| `web/app/routers/speakers.py` | Add `party` to `_fetch_speakers` SELECT |
| `web/app/templates/partials/speaker_cards.html` | Render party pill |

### Phase 2

| File | Change |
|---|---|
| `web/app/templates/home.html` | Hero interim fix; date filter pills; member filter rows |
| `web/app/templates/partials/speaker_cards.html` | Replace card grid with dense table + sparklines |
| `web/app/static/style.css` | Table styles; 3-column search grid; sparkline SVG; histogram SVG; pull quote; active pill |
| `web/app/routers/speakers.py` | Date filter param; sparkline query; member era/party filter |
| `web/app/templates/search.html` | 3-column grid; right aside; histogram SVG |
| `web/app/routers/search.py` | Histogram query on GET and POST |
| `web/app/search.py` | Chamber dot; `ts_headline` snippet |
| `web/app/main.py` | Register `mark_terms` Jinja2 filter on centralised templates instance; centralise `Jinja2Templates` if currently per-router |
| `web/app/templates/partials/search_results.html` | Chamber dot; highlighted snippet |
| `web/app/routers/debates.py` | Chamber derive; party JOIN |
| `web/app/templates/debate.html` | Chamber chip; party tags; pull quotes |
| `web/app/routers/speakers.py` | Chamber query; debate count query |
| `web/app/templates/speaker.html` | Remove IND guard; chamber chip; debate count |
| `web/app/templates/ask.html` | Meta row; citation JS |
| `web/app/routers/rag.py` | Emit `[N]` citation markers |
| `web/app/templates/base.html` | Sittings + Reading room nav items; Bills link |
| `web/app/main.py` | Placeholder routes for /bills, /sittings, /reading-room |

### Phase 3

| File | Change |
|---|---|
| `web/db/migrations/002_electorate_ai_columns.sql` | ADD COLUMN electorate, summary, representative_quote |
| `web/db/scrape_electorates.py` | New scrape script |
| `web/db/data/electorates.csv` | Historical member fallback data |
| `web/db/generate_summaries.py` | New AI batch job |
| `src/hansard/cli.py` | `scrape-electorates` + `generate-summaries` commands |
| `web/app/templates/home.html` | Hero Phase 2 (summary + representative_quote) |
| `web/app/templates/home.html`, `search_results.html`, `debate.html`, `speaker.html` | Electorate in speaker identifier trio |
| Multiple routers | Add `sp.electorate` to SELECT in featured, search, debate, speaker queries |

---

## Testing

### Phase 1

- `POST /search?chamber=assembly` returns only Assembly speeches
- `POST /search?era=andrews` returns only speeches in the Andrews era date range
- `POST /search?party=ALP` returns only ALP speeches
- `POST /search?mode=exact` uses FTS path (assert no embedding call made)
- `POST /search?mode=semantic` uses vector path
- Speaker cards render correct party pill (not always IND)

**Phase 1 e2e (Playwright):**
- Keystroke on search input while era checkbox is checked: assert POST body includes `era` param
- Debate page does not render `p.None`
- Debate page does not show filename below h1
- Full speech page: speeches >500 chars are expanded by default

### Phase 2

- Home page: hero h1 == `lead.speaker`, not a text slice
- Home page `?since=week` returns only speeches from the last 7 days
- Members table renders as `<table>` element with correct columns
- Members filter by era re-renders table via HTMX
- Search page: three-column layout present (assert aside exists in DOM)
- Search results: chamber dot present and correct colour
- Search exact mode: snippets contain `<b>` wrapped terms
- Debate page: chamber chip present; party tag present on speaker turns
- Debate page: speeches >1000 chars contain a `vh-story__pull` blockquote
- Speaker profile: IND party pill present; chamber chip present; debate count shown
- Ask page: `#source-count` updates after stream completes

### Phase 3

- `scrape_electorates.py`: assert known MPs map to correct electorates; assert idempotent on second run
- `generate_summaries.py`: assert JSON parsing handles malformed Claude responses gracefully; assert resume skips already-populated rows
- Speaker identifier trio includes electorate after column is populated
- Hero Phase 2: standfirst equals `lead.summary`, pull quote equals `lead.representative_quote`
