# Members pages — index + profile redesign

**Date:** 2026-08-18
**Status:** approved (design sections 1 confirmed in chat; sections 2–4 delegated: "go until end")
**Branch:** `worktree-members-pages`

## Problem

The members surface is one under-built page pair. The `/speakers` index has no real
pagination, hardcoded party chips, filter state that doesn't survive a URL reload,
a headline metric ("speeches per sitting day") whose denominator makes it
mathematically unable to drop below 1.0, and an uncached full-table GROUP BY
(the sparkline query) on every homepage hit. The `/speaker/<key>` profile shows a
party pill, a stat line, and a speech list — while `queries.speaker_profile()`
already assembles a party timeline, activity breakdown, and top debate sections
that are rendered only in `?format=md`. The machine view of a member is richer
than the human view.

Split the surface into two deliberate things:

1. **Members index** — find a human fast, compare fairly.
2. **Member profile** — the page the index exists to reach: who they are, what
   they talk about, how active they've been, who they clash with, and a scoped
   Ask over their words.

## Decisions already made (with Doctor Dee)

- **Topics per member derive from `section_header` only.** No LLM tagging pass,
  no embedding clustering. `top_sections` + the bills machinery are the topic
  layer. (Chosen over an LLM taxonomy pass.)
- **Both mining pipelines are in scope:** roles/ministries timeline and the
  interjection network.
- **Mining runs as batch stages in the refresh pipeline** (new CLI steps after
  `rebuild-speakers`, full DELETE+reinsert, same idempotence pattern), not in the
  extract parser and not at render time. `speeches.text` stays verbatim and
  untouched.
- Section 1 (routes, index, metric fix) confirmed explicitly in chat.

## Section 1 — Routes and the Members index

### Routes

- `/members` (index) and `/members/<key>` (profile) become canonical.
- `/speakers` → 301 `/members`; `/speaker/<key>` → 301 `/members/<key>`
  (query strings preserved, so `?format=md` survives the redirect).
- Both new routes serve `?format=md|json` through `aiformat` — one formatter,
  per the AI-native interface rules. MCP tool names (`get_speaker`,
  `resolve_speaker`) do not change.
- The homepage keeps embedding the index table, pointed at the new partial.

### Index rows (one per human — `speaker_key` dedup already works)

- Portrait or party-coloured monogram (Section 4).
- `display_name` verbatim (never `| title`).
- **Party as timeline**: chips in chronological order from `speaker_parties`
  (`ALP → IND → DLP`), most recent emphasized. The table exists and is rendered
  nowhere today — this is free data.
- Electorate (cleaned by the roles pass — current values are polluted with role
  text like `"Ivanhoe – Leader of the House, Minister for Police"`).
- Chamber chip(s) from `speakers.houses` (NOT `page_header`, which is NULL
  corpus-wide — this is the live bug that renders every profile as Assembly).
- Years active: `first_seen`–`last_seen`; current members show `2018–now`.
- Speeches per sitting day (fixed metric, below) alongside raw speech count.
- Per-year sparkline (precomputed, below).

### `is_current`

New `speakers.is_current BOOLEAN`. Primary source: the Parliament members API
(`member-status=current`) that `scrape-electorates` already queries. Fallback
heuristic for anyone the API misses: spoke within the last 6 sitting days of
the corpus. Owned by `fetch-portraits` (Section 4), which is the stage that
talks to that API.

### Filters — all URL-persistent

Copy the state-binding pattern from `bills.html` (which binds `selected`/
`checked` back from query params), not from `member_controls.html` (which
doesn't — a shared `/speakers?party=ALP&sort=name` link currently renders
unchecked chips).

- **Chamber**: Assembly / Council (from `houses`).
- **Party**: chips generated from distinct `speaker_parties.party` values with
  counts, not the hardcoded 4. Low-count parties collapse into "Other".
- **Era**: the existing `constants.ERAS` chips.
- **Current / former**: from `is_current`.
- **Text search**: name AND electorate (ILIKE, matching what
  `queries.resolve_speaker` already does for MCP), htmx
  `input changed delay:200ms` as today.

### Sorting and pagination

- Sorts stay a whitelisted dict: `rate` (fixed metric), `total`, `name`,
  `recent`, plus new `first_seen`. Default stays `rate`.
- **Real offset pagination** with page numbers and a total — the codebase's
  first. htmx swaps the table partial; plain links work without JS. The
  `?all=1` / "Show all →" escape hatch is removed.

### The metric fix (changes displayed numbers — deliberate)

Today `speeches_per_sitting_day = speech_count / days-the-member-spoke`, which
can never be < 1.0 and ties a once-a-year speaker with a daily workhorse.

Fix: build a per-chamber sitting-day calendar from
`SELECT DISTINCT date, house FROM speeches` (no new source needed). The
denominator becomes **sitting days of the member's house(s) within their
`first_seen`–`last_seen` window** (union of dates when the member served in
both houses). Computed and stored on `speakers` during `rebuild-speakers`:

- `speakers.house_sitting_days INTEGER` — the new denominator.
- `speakers.speeches_per_sitting_day` — recomputed against it.
- `speakers.sitting_days` keeps its current meaning (days spoken) and is
  relabelled "days spoken" in the UI.

UI label: "speeches per sitting day of their house while serving".

### Sparkline perf

`rebuild-speakers` writes a `speaker_year_counts (speaker_key, year, n)` table.
The index reads it instead of running the current uncached
`GROUP BY speaker, year` over all 94k speeches on every homepage render. Index
query results get the same 300s cache treatment as `bills.py`.

## Section 2 — Member profile (`/members/<key>`)

All data flows through **one extended `queries.speaker_profile()`** so the HTML
page, `?format=md|json`, and the MCP `get_speaker` tool stay in lockstep. New
keys added to the profile payload: `roles`, `interactions`, `notable`,
`monthly_activity`, `is_current`, `pov_url`, `house_sitting_days`.

### Header

- Portrait/monogram, `display_name`, current/former badge.
- Party history with date ranges (from `speaker_parties`, already in payload).
- Electorate (clean), chamber(s) from `houses` — fixing the always-Assembly bug.
- Dates: `first_seen`–`last_seen` with the corpus-window caveat (a member's
  first speech *in the corpus* is not their first speech ever — reuse
  `aiformat.out_of_coverage_note` logic for the HTML disclaimer on pre-window
  members).
- **Roles**: "Minister for Police (2022–2024) · Leader of the House (2022–2024)"
  from `speaker_roles` (Section 3).
- Link out to their Parliament of Victoria member page (`speakers.pov_url`,
  captured from the members API) for provenance; fall back to the PoV members
  search URL when unknown.

### Activity over time

Sparkline of **speeches per month** across tenure — `queries.aggregate(
group_by="month", speaker_key=…)` already produces exactly this series,
correctly canonicalised. Rendered as the existing in-template inline-SVG
pattern. Gaps (no bar) read as absences/recesses; the y-axis is count, no
smoothing.

### Topics ("Speaks most on")

- `top_sections` (top-10 `section_header` counts) — already in the payload,
  currently md-only. Each links to the debate listing.
- Bills subset: sections matching the bills regex link to `/bills/<slug>`.
- No passed/defeated claims anywhere (existing tested rule).

### Notable speeches

- **First** and **last** speech in the corpus (with the window caveat on
  "first").
- **Longest** (`length(text)` max).
- **Liveliest** — the speech that drew the most recorded interjections
  (from the interjections table). This replaces the brief's "most-quoted":
  the corpus has no citation/quotation data to rank by, and interjections
  received is the honest, derivable analogue of "the speech that got a
  reaction". Labelled "Most interjected".

### Full speech list

`queries.list_speeches()` already returns `(rows, total)` with offset
pagination — the HTML route finally uses it instead of its own query. Filters:
activity type, date range, chamber, and **section/bill** (new `section`
parameter on `list_speeches`). The current "Load more replaces the page" bug
dies with the rewrite: real pagination controls, same pattern as the index.

### Interactions ("In the chamber with")

Two lists from the interjections table (Section 3):

- **Interjects on**: top members whose speeches this member interrupted.
- **Interjected by**: top members who interrupted this member's speeches.

Each row: portrait/monogram, name, count, linking to that member's profile.
Counts carry the caveat "interjections recorded by name in Hansard" — Hansard
only names an interjector sometimes ("Members interjecting" is anonymous), so
these are lower bounds, never totals.

### Scoped Ask

An Ask box on the profile: "What has {name} said about …" posting to `/ask`
with the member's key.

Two fixes required to make this real rather than decorative:

1. **`search.hybrid_search` speaker filtering is broken for canonical
   identity** — it matches `chunks.metadata->>'speaker' ILIKE` raw spelling,
   which misses apostrophe and party-suffix variants (the exact bug class
   CLAUDE.md warns about). Replace with a join:
   `JOIN speeches s ON s.id = c.speech_id AND s.speaker_key = %(speaker_key)s`
   inside both the `vec` and `fts` CTEs (before `LIMIT`, as today). The
   `chunks.speech_id` FK + index already exist. The MCP `search_hansard`
   speaker param routes through the same fix.
2. **Ask cache keying**: `ask_answers` keys on
   (normalised question, corpus fingerprint). A scoped question must fold the
   scope into the key — `normalise_question` output prefixed with
   `speaker:<key>|` when scoped — otherwise a scoped answer poisons the
   unscoped cache and vice versa.

The `/ask` page itself gains an optional visible "scoped to {name}" chip with
an × to clear; no other UI change.

## Section 3 — Mining pipelines

Both are pure-Python text passes over `speeches` rows, packaged as pure
functions (regex + resolution logic in `src/hansard/` modules with no DB
imports) so `tests/unit/` covers them without Postgres, plus thin CLI/store
wrappers. Both run full DELETE+reinsert per invocation (the
`rebuild-speakers` idempotence pattern) — backfill and daily refresh are the
same code path. `speeches.text` is never modified: verbatim is a corpus
principle.

### `hansard mine-roles` → `speaker_roles`

**Source**: the speech preamble `"Name (Electorate – Role1, Role2) (HH:MM):"`
at the head of `speeches.text` (the pattern `display._SPEECH_PREAMBLE` already
strips for quotes) plus the raw `speeches.speaker_electorate` field, which
currently captures the whole parenthetical.

**Parse** (pure function `src/hansard/roles.py`):
- Split the parenthetical on the en/em-dash into electorate vs role list;
  handle the no-dash (electorate only), no-parenthetical (Speaker/President
  procedural), and roles-without-electorate (Council members list region)
  cases.
- Normalise role strings (whitespace, casing preserved as printed).

**Table**:
```sql
CREATE TABLE speaker_roles (
    speaker_key TEXT NOT NULL,
    role        TEXT NOT NULL,
    first_seen  TEXT NOT NULL,   -- ISO date, min speech date with this role
    last_seen   TEXT NOT NULL,
    speech_count INTEGER NOT NULL,
    PRIMARY KEY (speaker_key, role)
);
```
Date ranges are *observed* ranges (first/last speech delivered while holding
the title), labelled as such — Hansard shows when they spoke with a title, not
the appointment dates.

**Side effects** (same pass, same commit):
- `speakers.electorate` rewritten with the cleaned, most-recent electorate —
  fixing the dirty mixed values for former members that the
  current-members-only `scrape-electorates` never repairs.
- Roles named "Minister for …", "Shadow Minister for …", "Premier", "Deputy
  Premier", "Leader of …", "Treasurer" etc. are kept verbatim — no taxonomy.

### `hansard mine-interjections` → `interjections`

**Source patterns** in `speeches.text` (confirmed present in captured API
HTML):
- `"<Name> interjected"` — a named interjection: credit `interjector`.
- `"Members interjecting"` — anonymous: recorded with NULL interjector (counts
  toward the speech's liveliness, not toward any member's edge).
- `"The SPEAKER:"` / `"The PRESIDENT:"` / `"The DEPUTY SPEAKER:"` calls to
  order are **procedural, not interjections** — excluded.

**Resolution**: interjector name → `hansard.names.canonical_key` → must match
an existing `speakers.name`; unresolved names are stored raw with NULL
`interjector_key` (kept for audit, excluded from network aggregates).

**Table**:
```sql
CREATE TABLE interjections (
    id              BIGSERIAL PRIMARY KEY,
    speech_id       BIGINT NOT NULL REFERENCES speeches (id) ON DELETE CASCADE,
    target_key      TEXT NOT NULL,      -- the interrupted member (speech owner)
    interjector_key TEXT,               -- NULL = anonymous/unresolved
    interjector_raw TEXT NOT NULL,
    date            TEXT NOT NULL,
    section_header  TEXT
);
CREATE INDEX ON interjections (target_key);
CREATE INDEX ON interjections (interjector_key);
CREATE INDEX ON interjections (speech_id);
```

**Known limitation, stated in the UI and in aiformat output**: interjection
text remains embedded in the interrupted member's speech (inflating their word
count slightly); we build the network edges without altering attribution.

### Pipeline integration

`scripts/refresh_corpus.sh` gains, after `rebuild-speakers`:
```
mine-roles → mine-interjections → fetch-portraits (all non-fatal, like summaries)
```
Embeddings ordering is unchanged (mining doesn't touch chunks).

### aiformat / MCP

`speaker_profile()` growing `roles` and `interactions` means
`aiformat.format_speaker` gains a "Roles" line and an "Interactions" section —
the MCP `get_speaker` tool inherits both for free. Coverage-envelope and
out-of-coverage rules unchanged and re-asserted by tests.

## Section 4 — Portraits, styling, perf, testing, rollout

### Portraits

- `hansard fetch-portraits`: pulls photo URLs + member profile URLs from the
  Parliament members API (already used by `scrape-electorates`), downloads to
  `web/app/static/portraits/<speaker_key>.jpg`. Idempotent: skips files that
  exist. Never hotlinks. Sets `speakers.portrait BOOLEAN` and
  `speakers.pov_url TEXT`.
- Former members (no API photo): inline-SVG monogram — initials on the party
  colour — generated in-template, matching the existing inline-SVG convention
  (no JS, no image files).

### Styling

- Stay inside `style.css` conventions: design tokens, `vh-` prefixes, light
  scheme only, no framework, no build step.
- Extend `.vh-party--*` beyond the current 5 (at minimum NAT already exists;
  add DLP, SFF, AJP, LCV, TMP, plus a neutral fallback class so unknown codes
  are styled, not naked).

### Performance

- `speaker_year_counts` kills the per-request GROUP BY.
- Index queries cached 300s (the `bills.py` pattern).
- New tables indexed as above; `speeches (speaker_key)` index confirmed/added.
- **Tablespace audit after migration** (CLAUDE.md rule): new tables/indexes
  must land on `nvme`; run the audit query and expect everything in `public`
  on nvme.

### Migration

`web/db/migrations/005_members_pages.sql` (idempotent, postgres-owned — needs
`sudo -n -u postgres psql` on totoro):
- `speaker_roles`, `interjections`, `speaker_year_counts` tables.
- `speakers` columns: `is_current`, `house_sitting_days`, `portrait`,
  `pov_url`.

### Testing

- **Unit** (`tests/unit/`, no DB): role-parenthetical parsing, interjection
  pattern extraction + name resolution, monogram initials, metric arithmetic
  (denominator windowing), pagination math.
- **Extract-style DB tests** (skip without `HANSARD_PG_DSN`): mine-roles and
  mine-interjections against inserted fixture speeches; rebuild-speakers
  computing `house_sitting_days`.
- **Web** (`tests/web/`): 301 redirects preserve query strings; `/members`
  filter state binds back into controls; pagination totals; profile renders
  Council for a Council member (the chamber bug's regression test); scoped Ask
  filters by `speaker_key` (apostrophe-variant test); ask-cache key isolation
  between scoped and unscoped; `?format=md` on `/members/<key>` includes
  roles + interactions; no passed/defeated claims introduced.
- **E2E**: extend `tests/e2e/test_ui.py` (runs where playwright exists) with
  index → filter → profile → speech-list navigation.

### Rollout

1. Migration 005 on totoro (postgres-owned) + tablespace audit.
2. Backfill: `rebuild-speakers` (new metric + year counts) → `mine-roles` →
   `mine-interjections` → `fetch-portraits`.
3. Deploy web; redirects live immediately.
4. Update `scripts/refresh_corpus.sh`; confirm timer run is green.

## Out of scope (explicitly)

- LLM topic taxonomy (decided against — section_header only).
- Pre-2018 corpus, attendance/absence claims (we know speaking days, not
  presence), quotation/citation analysis, dark theme, any change to speech
  text or attribution, member comparison pages.
