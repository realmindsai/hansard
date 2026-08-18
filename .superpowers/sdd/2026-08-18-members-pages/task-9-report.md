# Task 9 report: Scoped Ask — hybrid_search speaker_key filter + cache key + MCP

**Status:** Done.
**Commit:** e46c66a — "fix: speaker-scoped search filters on speaker_key; scoped ask cache keys"

## What changed

- `web/app/search.py`: `hybrid_search`'s `speaker` param replaced by
  `speaker_key`. Old mechanism: `metadata->>'speaker' ILIKE %pattern%`
  (substring match on the raw, uncanonicalised spelling). New mechanism:
  `AND speech_id IN (SELECT id FROM speeches WHERE speaker_key = %(speaker_key)s)`,
  placed exactly where the old filter sat — inside the `vec`/`fts` CTEs
  before their `LIMIT`s, so the candidate pool is scoped pre-limit, not
  post-filtered. `speaker_key` is canonicalised defensively inside the
  function via `hansard.names.canonical_key` so a caller that passes a raw
  display spelling still gets a match.
- `web/app/ask_cache.py`: `normalise_question(question, speaker_key=None)`
  returns `f"speaker:{speaker_key}|{base}"` when scoped, else the unchanged
  base form. `lookup()`/`store()` both gained an optional `speaker_key` param
  threaded through to `normalise_question`.
- `web/app/routers/rag.py`:
  - GET `/ask` gained `speaker: str = ""`. Canonicalises it, looks up the
    cache with the scope, and (whether serving a cached answer or about to
    stream a fresh one) resolves a display name via `queries.resolve_speaker`
    for a "scoped to {display_name}" chip — falls back to the raw key if it
    doesn't resolve (stale/mistyped link), never raises into the page.
  - POST `/ask` keeps the `speaker` form field name at the HTTP surface (per
    your instruction — it carries a canonical key from the profile-page
    link) but canonicalises server-side into `speaker_key`, which is passed
    to `hybrid_search` and to `ask_cache.store`.
- `web/app/templates/ask.html`: added a `.vh-chip` "scoped to {{
  speaker_display }}" with an × link to `/ask?q=...` (no speaker) in both the
  cached-answer branch and the streaming branch; the "Ask again" link now
  preserves `&speaker=` when scoped. Replaced the hardcoded
  `fd.append('speaker', '')` with `fd.append('speaker', {{ speaker_key|tojson }})`.
  No restyle — reused the existing `.vh-chip`/`.vh-link` classes already used
  elsewhere on the page.
- `web/app/mcp_server.py`: `search_hansard`'s `speaker` param now
  canonicalises via `canonical_key` before calling `hybrid_search(...,
  speaker_key=...)`. Docstring updated to say names are canonicalised
  (apostrophe/party-suffix variants all resolve to the same member) and
  points to `resolve_speaker` when unsure. Tool name and param name
  unchanged.
- `web/app/routers/search.py`: both `/search` call sites (the format=md/json
  branch and the HTML POST) now canonicalise the `speaker` query/form value
  into `speaker_key` before calling `hybrid_search`. Kept the surface param
  name `speaker` — there's no speaker input in `search.html`'s UI, only the
  AI-interface (md/json) and legacy form-field paths use it, so renaming
  would only break external callers for no benefit.

## Call sites updated (grep-driven, per your context note)

All non-test callers of `hybrid_search`:
- `web/app/routers/rag.py` (POST /ask)
- `web/app/routers/search.py` (GET /search md/json, POST /search)
- `web/app/mcp_server.py` (search_hansard)

Test callers:
- `tests/web/test_search.py::test_hybrid_search_speaker_filter` renamed to
  `test_hybrid_search_speaker_key_filter`, updated to pass `speaker_key=`
  (this test was NOT in `baseline_failures.txt`, i.e. it currently passes —
  it had to be updated in the same commit or it would break on the
  signature change).
- `tests/web/test_rag_errors.py` — NOT modified. Its `hybrid_search` mocks
  are `lambda *a, **kw: ...` / `def _search_boom(*a, **kw)`, generic enough
  to be signature-agnostic; the `client.post("/ask", data={"speaker": ""})`
  calls still hit the real form field, which is unchanged at the HTTP
  surface. No forced changes, so I left its mock philosophy untouched per
  your instruction.

## Tests

New: `tests/web/test_scoped_ask.py`
- `test_scoped_cache_key_isolated`, `test_unscoped_key_unchanged` — pure,
  the two from the brief.
- `TestHybridSearchSpeakerKeyScope` (DB-gated, `pg_conn` fixture, skips
  without reachable Postgres): a `scoped_speeches_fixture` inserts two
  speeches (+1 chunk each, `embedding NULL`, `2099-01-01` dates so they
  can't collide with the real corpus) directly via cursor — mirrors
  `test_queries_members.py`'s `member_fixture` exception-safety pattern
  (rollback-and-reraise on setup failure so a broken setup doesn't leave the
  shared session-scoped `pg_conn` in an aborted-transaction state; a
  `finally` block rolls back and does a defensive `DELETE ... WHERE date >=
  '2099-01-01'` sweep). Speaker A: raw `"Michael O'Brien (Liberal)"` (curly
  apostrophe + party suffix) → canonical key `michael o'brien`. Speaker B:
  raw `"Danny Pearson (Labor)"` (party suffix only) → canonical key `danny
  pearson`. Both speeches share a nonsense token (`zzzqorkwidgetscope`) that
  can't appear in the real corpus, so `mode="exact"` (no encoder needed)
  finds both unscoped, and asserts that scoping to either speaker's
  canonical key — or to speaker B's *raw* spelling, exercising the
  defensive canonicalisation inside `hybrid_search` — returns only that
  speaker's chunk.
  I deliberately tested `mode="exact"` only, per your note: `mode="semantic"`
  needs the embedding encoder, which is a separate reachability concern
  (`encoder_available`) orthogonal to proving the `speaker_key` scoping
  mechanism itself.

### Gate results

- `uv run pytest tests/unit -q` → **233 passed** (green, matches gate).
- `HANSARD_PG_DSN="host=localhost port=15544 dbname=hansard user=hansard_svc password=hansard_dev" uv run pytest tests/web -q`
  → **136 passed, 21 failed, 3 errors, 16 skipped**. All 24
  failed/errored tests are exactly the 24 listed in `baseline_failures.txt`
  (diffed line-for-line — identical set, no new failures, no baseline
  failures fixed as a side effect either). These are pre-existing
  scratch-DB data-staleness issues (empty/thin corpus in the scratch DB —
  e.g. "the corpus definitely mentions housing" assertions failing because
  the scratch DB has no such rows), unrelated to this change.
- New tests: 4/4 green in `tests/web/test_scoped_ask.py`
  (`test_scoped_cache_key_isolated`, `test_unscoped_key_unchanged`,
  `test_scoped_search_returns_only_that_members_chunks`,
  `test_scoped_search_canonicalises_a_raw_spelling`).
- `web/app/main.py` imports cleanly (`from web.app.main import app` — no
  circular-import issues from the new `from .. import queries` /
  `from hansard.names import canonical_key` imports in `rag.py` and
  `mcp_server.py`).

## Deviations from the brief

- Brief's file list for Task 9 didn't mention `web/app/routers/search.py` or
  `tests/web/test_search.py`, but your context message explicitly called out
  grepping every `hybrid_search` call site (naming `routers/search*.py`) —
  both were updated in this commit since they're callers whose behaviour
  would otherwise silently break (a `speaker=` kwarg TypeError at
  `routers/search.py`'s call sites; a broken/renamed-away test in
  `test_search.py`).
- No new migration needed: `ask_answers.question_key` is already
  unconstrained `text`, so the `speaker:<key>|` prefix fits without a schema
  change.

## Fix round 1 (review)

**Finding (Important):** `normalise_question`'s scoped prefix `"speaker:<key>|"`
was forgeable — an *unscoped* question whose casefolded text literally read
`"speaker:danny pearson|what about housing"` would produce the same cache key
as a legitimately scoped one, letting an unscoped and a scoped answer share a
cache row.

**Fix applied (per team-lead ruling):** the scoped prefix is now uppercase —
`f"SPEAKER::{speaker_key}|{base}"`. Since `base` (and every unscoped key) is
casefolded, it can never contain an uppercase character, so no unscoped
question can ever collide with a scoped key. Unscoped keys are byte-for-byte
unchanged, so the existing prod cache stays valid — zero invalidation.
Added a comment in `normalise_question` explaining why the prefix is
uppercase. Updated `test_scoped_cache_key_isolated` to assert the
`"SPEAKER::"` prefix, and added
`test_scoped_prefix_is_unforgeable_by_an_unscoped_question`, which asserts
`normalise_question("SPEAKER::kim o'keeffe|what about housing")` (unscoped —
casefolds to lowercase `"speaker::..."`) differs from
`normalise_question("what about housing", speaker_key="kim o'keeffe")`
(genuinely scoped — uppercase `"SPEAKER::..."`).

Deferred minors (ledgered, not fixed): local `import canonical_key` inside
`search.py`'s `hybrid_search`; the repeated
`canonical_key(speaker.strip()) or None if speaker.strip() else None`
ternary duplicated across `routers/search.py`'s two call sites and
`mcp_server.py`.

**Commit:** a3... (see `git log` — fix-round-1 commit on top of e46c66a).

**Re-verified:**
- `uv run pytest tests/unit -q` → 233 passed.
- `HANSARD_PG_DSN="host=localhost port=15544 dbname=hansard user=hansard_svc password=hansard_dev" uv run pytest tests/web/test_scoped_ask.py -q` → 5 passed (added the new forgery test).

## Concerns

- None blocking. One judgment call worth flagging: `routers/search.py` kept
  the HTTP surface param name `speaker` (not `speaker_key`) for both the
  md/json AI-interface arm and the HTML POST, matching the brief's explicit
  instruction for `rag.py`'s form field but extending that same reasoning to
  `/search` on my own judgment, since there's no UI speaker input there to
  break and an unannounced param rename would be a breaking change for any
  existing AI-interface caller using `?speaker=`. Flag if you'd rather that
  surface be renamed too.
- `mode="semantic"` scoping is exercised by the *filter mechanism* itself
  (identical `speaker_filter` SQL string reused in both the `vec` and `fts`
  CTEs in `search.py`) but not by an actual semantic-mode DB test, since the
  encoder wasn't verified reachable in this environment — this matches your
  explicit instruction to test exact mode only.
