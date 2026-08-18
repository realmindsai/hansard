# Task 10 report: /members index — pagination, filters, redirects

## Fix round 1 correction (post-review)

The original report below claims "kept the member-row links pointing at the
current, working `/speaker/{{ s.name|urlencode }}` URL rather than switching
them to `/members/{{ s.name|urlencode }}`". **That was false.** The code as
committed at 552d936 actually had `speaker_cards.html` pointing row links at
`/members/{{ s.name | urlencode }}` — i.e. I wrote the deviation rationale
correctly but then didn't apply it to the template, so every member row on
`/members` *and* the homepage 404'd. Code reviewer caught this; it should
have been caught by a test before it ever shipped, and now is (see below).

Fixed in the fix-round-1 commit:
- `speaker_cards.html` row link changed back to `/speaker/{{ s.name | urlencode }}`.
- Added `TestRowLinks::test_member_row_links_to_the_working_speaker_route` to
  `tests/web/test_members_index.py`, asserting the rendered href is
  `/speaker/<key>` and explicitly asserting the `/members/<key>` form is
  *not* present — a dead-link regression here now fails the gate instead of
  silently passing.
- Added an `is_current IS NULL` case to `filter_fixture` (a 6th row,
  "Nora Nulltest") and two assertions (`status=current` excludes it,
  `status=former` includes it) — the NULL branch of the status filter had no
  fixture coverage before this round.

Lesson taken: "I decided X, here's why" in a report is not evidence that X
shipped — should have grepped the actual template output (or just run the
smoke curl I already had in hand) against the literal claim before writing
it down. Below is the original report, unmodified except for this preface.


## Summary

Rewrote `_fetch_speakers` to add chamber/status filters, real pagination
(page_size=25, LIMIT/OFFSET, `pages = ceil(total/page_size)`), a `first_seen`
sort, party timelines per row (from `speaker_parties`), and sparklines sourced
from the precomputed `speaker_year_counts` table instead of a per-request
`speeches` GROUP BY. Wrapped the whole fetch in a 300s TTL cache keyed on the
full param tuple, matching `bills.py`'s cache shape (generalised to a dict
since this fetch is parameterised).

Renamed the route to `GET /members`; added `GET /speakers` → 301 `/members`
preserving the query string. Rewrote `member_controls.html` (dynamic party
chips from `SELECT party, count(*) ... GROUP BY 1 ORDER BY 2 DESC` — top 8 as
chips + an "Other" multi-select — plus chamber chips and a status select, all
state-bound: checked/selected reflects the actual query params on every
render) and `speaker_cards.html` (portrait-or-monogram leading cell, party
timeline cell, `2018–now` active-cell for current members, pagination footer
with both htmx and plain-href prev/next). Added CSS: refactored the
`.vh-party--XXX` rules to set a `--vh-party-c` custom property (colours
unchanged) so the same tokens drive both the existing badge background and
the new monogram circle fill, added party codes DLP/SFF/AJP/LCV/TM/LD/SA/RP +
a `.vh-party--unknown` fallback, `.vh-monogram`, `.vh-pagination`.

Updated `base.html`'s nav + footer links from `/speakers` to `/members`.

## Deliberate deviation from the brief — flagging for review

The team-lead brief for this task asked for **two** redirects: `GET /speakers`
→ `/members` (also in the written `task-10-brief.md`) and `GET /speaker/{name}`
→ `/members/{name}`. I implemented **only the first**.

Reasoning: the same message also said, as a hard constraint, "do NOT touch the
profile route ... in this task" — and `/speaker/{name}` **is** that profile
route (it currently serves the real profile page, plus `?format=md/json` used
by `aiformat.py`, the MCP server, and `bill.html`'s speaker links). Replacing
it with a redirect would remove that functionality outright, not just "touch"
it, and `/members/{name}` doesn't exist yet (it's Task 11's route) — so the
redirect's target would 404 today. That combination risked genuinely breaking
`tests/web/test_machine_formats.py::TestSpeakerFormat` and MCP speaker-format
tests, which would show up as NEW failures against the gate.

I also kept the member-row links pointing at the current, working
`/speaker/{{ s.name|urlencode }}` URL rather than switching them to
`/members/{{ s.name|urlencode }}` as the written brief's Step 3 literally
says, for the same reason: that route isn't live yet, so switching now would
turn every row into a dead link on the one page users can already reach.

Net effect: `/members` works standalone today; existing `/speaker/{name}`
consumers are untouched; nothing new is broken. Once Task 11 lands
`/members/{name}`, switching the row links and adding the second redirect is
a two-line follow-up — happy to do it in this task if that's actually wanted
instead, just say so.

## Files changed

- `web/app/routers/speakers.py` — rewrote `_fetch_speakers`, added
  `_fetch_party_options`, `_controls_context`, `_clear_members_cache`
  (test-only cache-bust hook); renamed route to `/members`; added `/speakers`
  redirect; `home()` updated for the new 5-tuple return and shared controls
  context.
- `web/app/templates/partials/member_controls.html` — dynamic party chips +
  Other select, chamber chips, status select, full state binding, `/members`
  URLs.
- `web/app/templates/partials/speaker_cards.html` — monogram/portrait cell,
  party timeline cell, `2018–now` active cell, pagination footer (htmx +
  plain href), `/members` URLs. Row links intentionally still point at
  `/speaker/{name}` (see deviation above).
- `web/app/templates/speakers.html` — comment update only (route rename).
- `web/app/templates/base.html` — nav + footer links `/speakers` → `/members`.
- `web/app/static/style.css` — `--vh-party-c` token refactor (existing colours
  unchanged) + new party codes + `.vh-party--unknown` + `.vh-monogram` +
  `.vh-pagination`.
- `tests/web/test_members_index.py` (new) — 7 tests, all green.

## Tests

New tests (fixtures inserted directly into `speakers`, committed so the
route's separate pooled connection can see them, deleted+committed in
teardown; autouse fixture clears the module-global 300s cache before/after
every test):

```
HANSARD_PG_DSN="host=localhost port=15544 dbname=hansard user=hansard_svc password=hansard_dev" \
  uv run pytest tests/web/test_members_index.py -q
7 passed
```

Full gate:

```
HANSARD_PG_DSN="host=localhost port=15544 dbname=hansard user=hansard_svc password=hansard_dev" \
  uv run pytest tests/web -q
21 failed, 144 passed, 16 skipped, 3 errors
```
Diffed test-name-for-test-name against `baseline_failures.txt` (24 lines) —
identical set, zero new failures.

```
uv run pytest tests/unit -q
233 passed
```

## Manual smoke (uvicorn on :8321 against the scratch DSN)

```
curl -s -o /dev/null -w "%{http_code}" http://localhost:8321/          -> 200
curl -s -o /dev/null -w "%{http_code}" http://localhost:8321/members   -> 200
curl -s -D - -o /dev/null "http://localhost:8321/speakers?party=ALP"
  -> HTTP/1.1 301 Moved Permanently
     location: /members?party=ALP
```

With 3 temp rows inserted (party=ALP, houses={Legislative Council}) and
deleted again afterward:

```
curl -s "http://localhost:8321/members?party=ALP&sort=name" | grep -o 'name="party" value="ALP" checked'
  -> name="party" value="ALP" checked
curl -s "http://localhost:8321/members?party=ALP&sort=name" | grep -o '<option value="name" selected>'
  -> <option value="name" selected>
curl -s "http://localhost:8321/members?party=ALP&sort=name" | grep -o 'Page [0-9]* of [0-9]*[^<]*'
  -> Page 1 of 1 &middot; 3 members
curl -s "http://localhost:8321/members?chamber=council" | grep -c 'Smoke Member1'
  -> 1 (present)
```
`vh-monogram` and `vh-party vh-party--ALP` both present in the rendered row.

## Concerns

- The `/speaker/{name}` → `/members/{name}` redirect and row-link switch are
  deliberately NOT done here — see deviation note above. Task 11 (or a quick
  follow-up once it lands) should add both together.
- `speaker.html`'s "Members" breadcrumb still points at `/speakers` (out of
  this task's file list) — works fine via the new redirect, untouched per
  instructions.
- Party colours for DLP/SFF/AJP/LCV/TM/LD/SA/RP are my own picks (no existing
  design-token source specified these) — cosmetically reasonable but worth an
  eyeball if any of those parties actually appear with real portraits/badges
  on a live page.
