# Task 11 report — `/members/<key>` member profile page

**Status: complete.** All brief steps done, gates met, no new failures vs baseline.

## Commit

- `<FIX-HASH>` — `feat: member profile — roles, activity, topics, notable, interactions, scoped ask`

(Hash filled in below after commit; see `git log --oneline -1` on `worktree-members-pages`.)

## What landed

### Route (`web/app/routers/speakers.py`)

- **New** `GET /members/{name}` (`member_profile`). Params: `page`, `activity_type`,
  `section`, `date_from`, `date_to`, `format`. The `?format=md|json` branch is the
  old `/speaker` logic moved verbatim (same `out_of_coverage_note` /
  `json_payload` / `format_speaker` calls, same 404 semantics).
- **HTML** comes from exactly two query calls: `queries.speaker_profile(conn, key)`
  and `queries.list_speeches(conn, key, …, newest_first=True, limit=50,
  offset=(page-1)*50)`. **Deleted**: the `page_header` "most common chamber"
  query, the ad-hoc `SELECT … FROM speeches` list, and the ad-hoc
  `COUNT(DISTINCT (filename, section_header))` debate count (the latter now
  arrives as `profile["debate_count"]`, keyed on **date**, not filename).
- **404** no longer raises a bare `HTTPException`: it renders
  `member_not_found.html` (status 404) with `queries.resolve_speaker` candidates
  as links, plus the "absent here ≠ never sat" wording.
- **Dual render**: `HX-Request` → `partials/member_speeches.html`; a browser gets
  the whole page. Plain-URL filter/pagination fallbacks work because every filter
  is a real query param (`base_qs` carries them minus `page`).
- `GET /speaker/{name}` is now `speaker_profile_redirect` → **301** to
  `/members/{name}`, query string preserved (`?format=md` etc. keep working).
- Removed the now-unused `hansard.names.canonical_key` import.

### Templates

| File | Change |
|---|---|
| `web/app/templates/speaker.html` | Rewritten top-to-bottom in the brief's order: header (portrait/monogram, party timeline with years, electorate, chamber chip(s) from `profile.houses`, current/former badge, roles line, first–last seen + window caveat, PoV link), monthly sparkline (height 40, 6px/month), "Speaks most on", four notable cards, two interaction columns + verbatim caveat, scoped-Ask form, filter row + speech list include. Breadcrumb now `/members`. |
| `web/app/templates/partials/member_speeches.html` | **New** — speech list + pagination, swapped by htmx so filter changes don't re-render the header. |
| `web/app/templates/member_not_found.html` | **New** — 404 with `resolve_speaker` suggestions as links. |
| `web/app/templates/partials/speaker_cards.html` | Row link `/speaker/{{ s.name }}` → `/members/{{ s.name }}`. |
| `web/app/templates/bill.html` | "Members who spoke" link `/speaker/…` → `/members/…`. |

`grep -rn "/speaker/" web/` now returns only the redirect route itself and two
comments. No other template linked there.

### Non-template code touched

- `web/app/aiformat.py` — `format_speaker` gains `## Roles` and `## Interactions`
  (with the lower-bound caveat) per the brief's Step 1 test list, and its
  `source_url` is now `{SITE}/members/<key>`, **percent-encoded** (canonical keys
  contain spaces, so the old line emitted an unfollowable URL — pre-existing
  defect, fixed while the line was being changed anyway). Additive only: the
  existing `Party record` / envelope assertions are untouched, and MCP
  `get_speaker` picks the new sections up for free (one formatter, as the spec
  requires).
- `web/app/main.py` — `/llms.txt` now advertises `/members/<name>?format=md`
  (with roles + interactions) instead of `/speaker/<name>?format=md`.
- `web/app/static/style.css` — added `.vh-notable-grid`, `.vh-notable`,
  `.vh-interaction-cols` (auto-fit grids so a member with three notable speeches
  or one interjection direction doesn't leave a hole). Light-only, no new vars.

### Bills links (controller requirement 4)

The route puts `bills.is_bill_title` and `bills.bill_slug` into the template
context; `speaker.html` calls them. The bills regex is **not** duplicated —
`_BILL_TITLE` still lives only in `web/app/bills.py`.

## Tests

New: `tests/web/test_member_profile.py` — 23 tests, all passing. Covers the
brief's list plus the controller's additions: Council-only member renders
"Legislative Council" and *not* "Legislative Assembly" (the fixture deliberately
stores `page_header = 'Legislative Assembly'`, so the old page_header-derived
chamber would fail this); roles line; the four notable cards and the
most-interjected `/debate/` link; bill-section → `/bills/<slug>` and non-bill →
`/search?q=`; both interaction columns + the verbatim caveat; scoped-Ask form;
`3 speeches` totals and filter narrowing (asserted against the htmx partial);
htmx returns the partial only / plain URL returns the whole page; the
window-start caveat; no passed/defeated/became-law claims; `?format=md|json` on
`/members/<key>`; md byte-identical through the old `/speaker/<key>` URL;
`/speaker/<key>` → 301 with and without a query string; HTML 404 with suggestion
links.

Fixture pattern: exception-safe like `tests/web/test_queries_members.py`
(rollback + re-raise on setup failure, cleanup in `finally`), but rows are
inserted **directly** into `speeches` / `speakers` / `speaker_parties` /
`speaker_roles` / `interjections` and committed, because route assertions go
through the `client` fixture's separate pooled connection. Deliberate deviation
from the brief's "run the three rebuilds": committing `rebuild_speakers` rewrites
every row of `speakers` and would drop the `is_current` / `portrait` / `pov_url`
backfill (owned by a later pipeline stage) on any box pointed at the real corpus.
Dates are ≥ 2099-01-01, so no collision with a real corpus.

Modified: `tests/web/test_members_index.py::TestRowLinks` — Task 10 asserted row
links point at `/speaker/<key>` *and not* `/members/<key>` precisely because
Task 11 hadn't landed. Flipping the links is this task's job, so the assertion is
inverted and the docstring updated. This is the only pre-existing test whose
expectations changed.

`tests/web/test_machine_formats.py` was **left alone**: `TestSpeakerFormat` hits
`/speaker/<key>` and Starlette's `TestClient` follows redirects by default, so
the 301 keeps those tests valid on the old URL — which is exactly the property
worth keeping under test (external agents still point there). My own
`test_md_identical_through_the_old_speaker_url` pins the equivalence directly.
Those tests currently ERROR at baseline because the dev DB behind port 15544
holds **no corpus** (`select count(*) from speakers` = 0), so their
module-scoped `real_speaker` fixture has nothing to sample.

### Gate results

| Suite | Result |
|---|---|
| `tests/web` (DSN port 15544) | 169 passed, 21 failed, 3 errors, 16 skipped — failure set **byte-identical** to `baseline_failures.txt` (diffed) |
| `tests/unit` + `tests/extract` | 283 passed (233 + 50), 0 failed |

Every baseline failure is an empty-DB artefact (that dev DB has 0 speeches / 0
speakers), not a regression.

One new test needed adjusting for the same reason: it originally asserted
`"Corpus:"` in the md envelope, which degrades to "Corpus coverage window
unavailable." when `corpus_stats()` has nothing to report — it now asserts
`"This block:"` and the canonical `Source:` URL instead, which hold regardless of
how much corpus is present.

### Smoke curl (real app, real DB)

Seeded one temporary member (`zzsmoke curltest`, 2098 dates), ran
`uvicorn web.app.main:app --port 8299` against the tunnelled DB, then deleted the
rows (DB back to 0/0):

```
GET /members/zzsmoke%20curltest                     -> 200
  "Legislative Council" ✓   "Minister for Smoke" ✓
  /bills/smoke-widgets-bill-2098 ✓   "2 speeches" ✓
  "record begins at the corpus window …" ✓
GET /speaker/zzsmoke%20curltest                     -> 301 → /members/zzsmoke%20curltest
GET /members/zzsmoke%20curltest?format=md           -> envelope + "## Roles"
  Source: https://hansard.realmindsai.com.au/members/zzsmoke%20curltest
GET /debate/2098-01-01/SMOKE%20WIDGETS%20BILL%202098 -> 200
GET /members                                        -> 200, rows link /members/<key>
```

## Deviations from the brief

1. **Notable / speech-list debate links use the sitting DATE as the first path
   segment** (`/debate/2098-01-01/<section>`), not a filename.
   `speaker_profile.notable` and `list_speeches` return no `filename`, and a
   debate is `(date, section_header)` — the `/debate` route recovers the date from
   that segment via `display.date_from_filename`, so a bare date works and is
   more honest than a filename that names one contribution. Verified 200 by curl.
2. **Fixture inserts directly instead of running the three rebuilds** — see the
   Tests section for why (protects `is_current`/`portrait` on real-corpus boxes).
3. **`aiformat.format_speaker` gained two sections and an encoded source URL.**
   The brief's Step 1 asked for `## Roles` / `## Interactions` in md, which the
   formatter didn't emit; the change is additive and shared with MCP by design.
4. **`test_members_index.py::TestRowLinks` inverted** (justified above).
5. The `?format=md|json` bodies are otherwise unchanged, so the coverage envelope,
   the no-outcome-claims rule and the out-of-coverage-is-first-class rule all hold.
