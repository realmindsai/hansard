# Hansard V2 — Parliamentary Gazette Redesign

**Date:** 2026-04-25  
**Status:** Approved for implementation  
**Live site:** https://hansard.realmindsai.com.au  
**Codebase:** `/tank/code/hansard/` on totoro  

---

## Overview

Full frontend rebuild of the Hansard web application using the "Parliamentary Gazette" design system from `hansard.zip`. The backend (FastAPI + psycopg2 + Jinja2 + HTMX + SSE) is unchanged. All work is templates, CSS, and one new DB column.

The design direction is the mockup delivered in `hansard.zip`, which contains complete JSX screens for every page and a full `tokens.css` design system. The task is translating those React mockups into Jinja2 templates, keeping HTMX for live interactions and SSE for streaming.

---

## Design System

### Source
`hansard.zip/tokens.css` — port verbatim as `web/app/static/style.css`, replacing the current stylesheet entirely.

### Dependencies added to `base.html`
- Google Fonts CDN `<link>` for Newsreader + Inter + JetBrains Mono
- Alpine.js CDN `<script defer src="https://unpkg.com/alpinejs@3.x.x/dist/cdn.min.js">` — required for debate scroll-spy, `x-show` collapse, and search histogram drag handles
- HTMX CDN (already present)

### Fonts (Google Fonts CDN)
| Role | Family |
|------|--------|
| Display / body | Newsreader (ital, 300–800, opsz 6–72) |
| UI / labels / nav | Inter (400–700) |
| Page refs / dates / monospace | JetBrains Mono (400–500) |

### Colour palette
| Token | Value | Use |
|-------|-------|-----|
| `--vh-council` | `#7A1F2B` | Legislative Council, primary accent, links |
| `--vh-assembly` | `#2F5D3A` | Legislative Assembly |
| `--vh-page` | `#F6F1E7` | Page background (newsprint cream) |
| `--vh-card` | `#FBF7EE` | Card surfaces |
| `--vh-ink` | `#1A1612` | Primary text |
| `--vh-mute` | `#86796B` | Captions, metadata |
| `--vh-rule` | `#D9D0BE` | Dividers |
| `--vh-live` | `#22C55E` | "Sitting now" indicator |

### Typography classes (from tokens.css)
`vh-display`, `vh-h1`, `vh-h2`, `vh-h3`, `vh-lede`, `vh-body`, `vh-meta`, `vh-mono`, `vh-eyebrow`, `vh-dropcap`, `vh-rule`, `vh-rule--double`, `vh-rule--thick`

### Components
- **Chamber pill** (`vh-chip`, `vh-chip--council`, `vh-chip--assembly`, filled variants) — pill badge for Legislative Council / Assembly
- **Party tag** — 9px bold coloured badge: ALP `#D03835`, LIB `#1A4E8A`, NAT `#006A4E`, GRN `#008844`, IND `#555`
- **Chamber dot** — 7–8px inline circle, council red or assembly green
- **Pull quote** — `border-left: 3px solid var(--vh-council)`, Newsreader italic 22px
- **Double rule** — thick+thin newspaper border via CSS gradient

---

## Pages

### 1. Chrome — Every Page (`base.html`)

**Masthead** (full, shown on landing; compact on inner pages):
- Top strip: date, issue number "Est. 1856", "Sitting now" green dot (conditional), Subscribe / Sign in links
- Double rule
- Three-column header: "Official record of Parliament of Victoria" left · `Victorian Hansard` centred in 64px serif bold · speech count + member count right
- Double rule

**Sticky nav bar** (position: sticky, z-index: 30):
- Items: Today · Ask · Search · Topics & Bills · Members · Sittings · Reading room
- Active item: `--vh-council` colour + 2px underline indicator
- Right side: global search pill with ⌘K hint

**Footer**: three-column links (Browse / Tools / About), double top rule.

---

### 2. Landing — "Today in the Parliament" (`home.html`)

**Edition strip**: "Today in the Parliament · Sitting day N" eyebrow. Date filter pills: This week / Last week / [year] / All years.

**Hero grid** (3 columns: 1.6fr · 1fr · 1fr):
- **Lead story** (left, border-right): featured speech — chamber pill, eyebrow kicker, `vh-display` headline, `vh-lede` italic standfirst, pull quote block, speaker/party/electorate/length metadata row
- **Two secondary stories** (centre stack): smaller cards, `vh-h2` headline, short lede, metadata
- **Ask box** (right): inline RAG prompt — "Ask the record", example question placeholder, Submit button

**Data wiring**: "featured" = top 3 speeches from most-recent sitting date, ordered by `LENGTH(text) DESC` (longest speech = lead story). Query: `SELECT * FROM speeches WHERE date = (SELECT MAX(date) FROM speeches) ORDER BY LENGTH(text) DESC LIMIT 3`.

---

### 3. Search (`search.html` + partial `search_results.html`)

**Routes**: Add `GET /search` to `web/app/routers/search.py` that renders `search.html` with an empty result set. The existing `POST /search` continues to return the `search_results.html` partial for HTMX updates. The search overlay partial (`search_overlay.html`) is retired — search is now a full page.


**Query bar**: full-width, bordered, Newsreader 22px input. Result count + time in mono. Semantic / Exact toggle (maps to vector vs FTS path in existing `search.py`).

**Three-column layout** (260px sidebar · 1fr results · 240px aside):

**Filter rail** (left sidebar):
- Chamber: Assembly / Council with counts
- Era: government periods (Kennett 1992–99, Bracks 1999–07, Brumby 2007–10, Baillieu 2010–13, Napthine 2013–14, Andrews 2014–22, Allan/Symes 2022–)
- Party: ALP / LIB/NAT / Greens / Independent
- Speech type: second reading / members statement / adjournment / condolence / committee
- Date range: mini histogram (pre-rendered SVG bars from DB counts by decade) + drag handles (Alpine.js)

**Results list** (centre): party tag · speaker bold · role italic · chamber dot · date mono · highlighted snippet (keyword wrapped in `<mark>`) · "Full speech →" link · "Original PDF ↗" link

**HTMX wiring**: filter checkboxes POST to `/search` with `hx-trigger="change"`, returns `search_results.html` partial.

---

### 4. Ask — RAG Page (`ask.html`)

**Routes**: Add `GET /ask` to `web/app/routers/rag.py` that renders `ask.html` with an empty state (prompt form, no answer). The existing `POST /ask` SSE endpoint is unchanged. The `rag_panel.html` partial is retired — Ask is now a full page.


Variant A (Chat) from `ask.jsx`:

- Question displayed as `vh-display` heading (40px italic)
- Meta row: "Asked just now · N sources reviewed · grounded in verbatim record only"
- **Answer card**: `vh-card` background, "Answer · streaming" eyebrow with live green dot, Newsreader 19px streaming text, inline blinking cursor during stream, numbered superscript citations `[1][2][3]` on completion
- **Sources section**: eyebrow "Sources · 6 of N shown" + "see all in search →" link. Each source: large `[N]` in council red, italic blockquote, speaker/role/chamber/date/page metadata row, "Full speech →" and "Original PDF ↗" links.
- **SSE wiring**: unchanged — POST to `/ask`, stream via `text/event-stream`, HTMX `hx-ext="sse"` or existing JS fetch loop.

---

### 5. Speaker Profile (`speaker.html`)

- `vh-display` name heading
- Party tag + chamber chip row
- Stats bar: speech count · debate count · date range (mono)
- Speeches grouped by sitting date: date eyebrow + debate title as section heading, then speech cards with section header, page ref (mono), text body, "Full debate →" link.

---

### 6. Debate / Reading Room (`debate.html`)

- Debate header: date mono · `vh-h1` bill/debate title · chamber chip
- **Sticky TOC sidebar** (260px, position: sticky): "Speakers in this debate" eyebrow, list of speaker names as anchor links. Alpine.js scroll-spy highlights current speaker.
- **Main column**: section headings as `vh-rule--thick` dividers with `vh-eyebrow` labels. Speaker turns: party tag + name (`vh-h3`) + role italic + page ref mono. Long speeches (>500 chars) collapsed with "Read more" toggle (Alpine.js `x-show`). Pull quotes extracted for speeches >1000 chars.

---

## New DB Work

### `speakers.party` column

One new column `party TEXT` on the `speakers` table. Populated by a one-time classification script that maps known names to parties using a curated lookup table (sourced from Parliament of Victoria member lists). Fallback: `IND`.

Migration: `ALTER TABLE speakers ADD COLUMN party TEXT DEFAULT 'IND';`  
Classification script: `web/db/classify_parties.py`

### Era date mapping

Hardcoded dict in `web/app/search.py`:
```python
ERAS = {
    "kennett":  ("1992-10-03", "1999-10-18"),
    "bracks":   ("1999-10-20", "2007-07-30"),
    "brumby":   ("2007-07-30", "2010-11-30"),
    "baillieu": ("2010-12-02", "2013-03-06"),
    "napthine": ("2013-03-06", "2014-11-29"),
    "andrews":  ("2014-12-04", "2022-09-26"),
    "allan":    ("2022-11-26", None),  # None = present
}
```

---

## File Changes

| File | Change |
|------|--------|
| `web/app/static/style.css` | Replace entirely with `tokens.css` + component styles |
| `web/app/templates/base.html` | New masthead, sticky nav, footer |
| `web/app/templates/home.html` | Editorial hero grid, edition strip |
| `web/app/templates/search.html` | Full-page layout, filter rail, query bar |
| `web/app/templates/partials/search_results.html` | Result card markup |
| `web/app/templates/ask.html` (new) | RAG full page (replaces `rag_panel.html` partial) |
| `web/app/templates/partials/rag_panel.html` | Retired — delete |
| `web/app/templates/partials/search_overlay.html` | Retired — delete |
| `web/app/routers/rag.py` | Add `GET /ask` route rendering `ask.html` |
| `web/app/routers/search.py` | Add `GET /search` route rendering `search.html` |
| `web/app/templates/speaker.html` | Grouped by sitting, party tag, stats bar |
| `web/app/templates/debate.html` | TOC sidebar, section dividers, collapsible turns |
| `web/db/classify_parties.py` | One-time party classification script |
| `web/app/search.py` | Add era filter, speech-type filter, party filter to query |
| `web/app/routers/speakers.py` | Expose party in speaker queries |

---

## Testing

**Integration tests** — extend `tests/integration/test_web_routes.py`:
- `GET /search` returns 200 with search form present
- `GET /ask` returns 200 with ask form present
- `POST /search` with `era=andrews` filters by date range
- `POST /search` with `party=ALP` filters by party
- `GET /speaker/{name}` response includes party tag markup when `speakers.party` is set

**Unit tests**:
- `ERAS` dict: assert each key maps to a valid `(start, end)` date pair; assert `allan` end is `None`
- Party classification: assert known names map to correct parties; assert unknown names fall back to `IND`

**E2E / Playwright smoke test** (new file `tests/e2e/test_ui.py`):
- Home page: Newsreader font present in computed style; hero grid renders 3 stories
- Debate page: Alpine.js `x-show` collapse toggles on click; TOC sidebar visible
- Ask page: POST to `/ask` receives streamed SSE tokens; citation `[1]` appears after stream ends
- Search page: filter checkbox change triggers HTMX `POST /search` and results update

---

## Out of Scope

- Topics & Bills page (nav item present, returns 404 for now)
- Sittings calendar
- PDF viewer
- Authentication / Subscribe flow
- Mobile-specific breakpoints (responsive is nice-to-have, not blocking)
