# Fix wave — members-pages branch (2026-08-18)

Final review-fix pass. All seven items done, TDD where behaviour changed
(red test first, then implementation).

Commits:
- `f05d2a2` fix: decay is_current, bound caches, /members machine format + electorate
- (this commit) docs: correct pipeline/tablespace facts, harden the members rollout

## Per-fix status

### FIX 1 — is_current decay (DONE)
`web/db/fetch_portraits.py` gains `reset_is_current(conn)`: `UPDATE speakers
SET is_current = NULL`, run at the top of the pass *inside* the DB block, so
it happens only after the members-API fetch has already succeeded (a dead API
raises before it, and therefore can never blank the column). Every run now
re-derives the whole column: TRUE from an API match (`apply_member`) or the
6-sitting-day recency fallback, FALSE otherwise.

Test: `tests/web/test_fetch_portraits_db.py` (new) — a member pre-set TRUE who
is neither returned by the API nor recently active ends up FALSE after
reset → apply_member → set_is_current_fallback, while an API-matched member
ends TRUE. No network. Every statement runs in the session `pg_conn`
transaction and is rolled back in `finally`, because these helpers update the
whole speakers table by design.

### FIX 2 — unbounded caches (DONE)
- `web/app/routers/speakers.py`: `_cache_put()` sweeps expired entries and
  caps at `_MEMBERS_CACHE_MAX = 500`, dropping oldest-by-timestamp first.
- `web/app/rate_limit.py`: `_evict_idle()` runs on every `allow_burst` insert,
  dropping keys idle more than `10 × capacity/refill_per_sec` (50 s at the
  /mcp defaults). Safe because such an entry had already refilled to full
  capacity — dropping it and recreating it at capacity are the same thing.

Tests: `TestMembersCacheBounds` (3 cases: cap, expiry sweep, oldest-first) in
`tests/web/test_members_index.py`; `TestBucketEviction` (3 cases, including
"eviction does not hand out free tokens") in `tests/unit/test_rate_limit.py`.
All pre-existing rate-limit tests stay green.

### FIX 3 — /members?format=md|json (DONE)
New `aiformat.format_members_index(stats, rows, total, page, pages, filters)`:
coverage envelope first, `This block: page X of Y (N members total)` plus the
active filters, then one line per member — display_name, party timeline,
electorate, houses, years active, speech_count, rate labelled "per sitting day
of their house" (the honest label), and `key: <canonical key>` so an agent can
follow up with `/members/<key>?format=md`. JSON goes through
`aiformat.json_payload` with `total`/`page`/`pages`/`page_size`/`filters`
added. `/llms.txt` now advertises `/members?format=md`.

Tests: `TestMachineFormats` in `tests/web/test_members_index.py` (md envelope +
fixture member + honest label + key; json parses with total; HTML unaffected
without `format`), plus an assertion in `test_machine_formats.py::TestLlmsTxt`.

### FIX 4 — index electorate (DONE)
(a) `_fetch_speakers` text search is now
`(name ILIKE %s OR display_name ILIKE %s OR electorate ILIKE %s)`.
(b) The index SELECT fetches `electorate` and `houses`; `speaker_cards.html`
renders a small muted electorate line under the name plus `.vh-chip--council` /
`.vh-chip--assembly` chips derived from the `houses` array (a member who moved
houses gets both).

Tests: `TestElectorateSearch` (an electorate string sharing no substring with
the name or key returns the member) and `TestIndexRowRendering` (electorate
text + both chamber chips) in `tests/web/test_members_index.py`.

### FIX 5 — party chips from speaker_parties (DONE)
`_fetch_party_options` now reads
`SELECT party, count(DISTINCT name) FROM speaker_parties …` — members-ever-in-
that-party. Sourcing from `speakers.party` silently dropped every party a
member has since left.

Existing-test adjustment: `filter_fixture` in `tests/web/test_members_index.py`
inserts a `speaker_parties` row per fixture member (which is what
`rebuild-speakers` does in production) — otherwise `TestStateBinding` could no
longer see an ALP chip. New test `TestPartyOptions` proves a party that exists
ONLY in `speaker_parties` (not in `speakers.party`) appears in the options with
the right member count.

### FIX 6 — portrait file safety (DONE)
`download_portrait` writes to `portrait_tmp_path(dest_path)` — a `.part`
sibling in the same directory, so `os.replace` is atomic — then renames, and
unlinks the scratch file on failure. The temp name deliberately does not end in
`.jpg`, so a leftover from a killed run is never served as somebody's portrait.

Test: `TestPortraitTmpPath` in `tests/unit/test_fetch_portraits.py` — pure path
logic (same directory, not the final path, not `.jpg`). The download itself is
still exercised only at rollout, per the original task brief.

### FIX 7 — docs (DONE)
`CLAUDE.md`:
(a) Pipeline diagram + stage-2a row: `speaker_year_counts` is written by
`rebuild-speakers`, not the mine-* stages (called out explicitly, since the
sparklines depend on it and the mine stages are non-fatal).
(b) Storage section: the `nvme | 17` expectation is gone — migration 005 took
the count to roughly two dozen and every later migration moves it again, so the
audit is now on shape (one row, `nvme`, nothing on `pg_default(HDD)`). The
members-pages rollout step points at the same rule.
(c) Rollout checklist rewritten in order: stop `hansard-refresh.timer` → `git
pull --ff-only` → apply 005 → tablespace audit → backfill → **expect the first
`fetch-portraits` to match zero photos**, inspect a live members-API row, fix
`_IMAGE_FIELD_CANDIDATES`/`_POV_URL_FIELD_CANDIDATES`, re-run → deploy + smoke
`?format=md` → semantic-mode scoped `/ask` on a low-volume member (retrieval
count + latency) → the two verification queries (electorate dash-parse leftovers,
per-house interjection NULL-rate to catch systematic "Hon." resolution failure
in the Council) → restart the timer.
(d) New bullet in the AI-interface rules: `/search`'s `speaker=` is an exact
canonical-key match (run through `hansard.names.canonical_key`), not a
substring — resolve the name first, or take the `key:` field from
`/members?format=md`.

## Test counts vs baseline

| Suite | Baseline | After |
|---|---|---|
| `tests/web` | 21 failed, 169 passed, 16 skipped, 3 errors | 21 failed, **180 passed**, 16 skipped, 3 errors |
| `tests/unit` | 237 passed | **242 passed** |
| `tests/extract` | 35 passed, 15 skipped (50) | 35 passed, 15 skipped (50) |

`comm` against `baseline_failures.txt` shows **zero new failures or errors** —
the failing set is byte-identical to the baseline (the local scratch DB on
:15544 is empty, so the corpus-dependent tests fail/skip exactly as before).
`scripts/refresh_corpus.sh` was not touched.

## Concerns / follow-ups

- **Party chips now depend on `speaker_parties` being populated.** If that
  table were ever empty (a fresh DB where `rebuild-speakers` has not run), the
  filter bar would render no party chips at all, where before it fell back to
  `speakers.party`. `rebuild-speakers` writes both, and the rollout runs it
  first, so this is a "don't skip step 4" hazard rather than a live bug.
- **`fetch_portraits` field guesses remain unverified** against a live members
  API response — that is now step 5 of the rollout rather than a silent
  assumption, but the first run genuinely is expected to download nothing.
- The `format=md` filter line always reports `sort=…` (there is always an
  effective sort). Informative rather than noisy, but worth knowing it is not
  evidence the user passed `sort`.

## Addendum — FIX 2c: `rate_limit._last` sweep (DONE)

Closing the residual from the concerns list above. `allow()` — the
min-interval limiter behind `/ask` — kept one `_last` entry per client IP for
the process's lifetime, the identical leak `_buckets` had, made slightly worse
by `_last` being a `defaultdict`: even a *rejected* request minted an entry.

`_evict_stale_last()` now runs on every `allow()` call, dropping keys idle more
than `_LAST_IDLE_MULTIPLE (10) × interval`. Behaviour-preserving for the same
reason the bucket sweep is: an entry idle that long is already well past its
interval, so the client would have been allowed whether the entry survived or
not. `allow()` also gained an optional injectable `now`, matching
`allow_burst`; the single caller (`routers/rag.py`) passes two positional args
and is unaffected.

Tests: `TestLastSeenEviction` in `tests/unit/test_rate_limit.py` — idle entries
evicted on insert, recent entries survive, eviction never weakens the limit
(a client still inside its interval is not evicted and stays rejected), and 50
rejected-request entries collapse to 1 after a quiet period.

Counts after this addendum: `tests/unit` **246 passed** (was 242);
`tests/web` unchanged at 21 failed / 180 passed / 3 errors, still byte-identical
to the baseline failing set.

## Addendum 2 — residual pass (N1–N5)

Breakage introduced by the wave itself, found by the scoped re-review.

### N1 — party filter disagreed with the party chips (FIXED)
`_fetch_party_options` counts members-ever-in-a-party (speaker_parties) but
`_fetch_speakers` still filtered on the single `speakers.party` snapshot, so a
chip for a party somebody had LEFT rendered with a count and then filtered to
zero members. The filter is now
`EXISTS (SELECT 1 FROM speaker_parties sp WHERE sp.name = speakers.name AND
sp.party = ANY(%s))` — same source as the counts, and a floor-crosser is
findable under every party they sat for.

Tests: `TestPartyFilterMatchesChipCounts` in `tests/web/test_members_index.py`
— filtering on a left party finds the member, the current party still works,
and the chip count equals the filtered total.

### N2 + N4 — fetch-portraits pass is now one transaction (FIXED)
The NULL-reset used to commit on its own, so a crash before the fallback left
the entire column NULL — every member reading as "former" on the live site
until the next successful run — plus a transient NULL window even on a clean
run. The DB work moved into `apply_pass(conn, hits, dest, *, download=…)`:
reset → per-member updates → recency fallback → **one** commit, with any
exception rolling the lot back and re-raising, so the previous run's answer
survives intact. Photo downloads stay outside that guarantee on purpose —
idempotent file writes that the next run finishes.

`run()` is now just fetch → `apply_pass` → print, and `download` is injectable
so atomicity can be tested without the network.

### N3 — no-usable-members guard (FIXED)
Two guards, both leaving `is_current` completely untouched (no reset, no
fallback) and returning a `skipped` summary that `run()` prints:
- zero rows from the API — an empty 200 is indistinguishable from "nobody is a
  current member", and acting on it marks the entire Parliament former;
- rows returned but **zero matched** a known speaker — that is a renamed
  `title` field far more often than it is an empty Parliament, and the recency
  fallback would otherwise mark every quiet member FALSE on the strength of it.

Tests: `TestPassIsAtomic` (mid-pass crash leaves the previous answer intact;
a subsequent full pass commits and decays the retired member) and
`TestPassRefusesUselessInput` (empty response, zero matches) in
`tests/web/test_fetch_portraits_db.py`. Both new-guard tests were confirmed to
FAIL against the pre-fix shape (reset committed separately, no guard) before
being confirmed green. The fixture commits its rows, snapshots `is_current`
for every speaker and restores it at teardown, because `apply_pass` rewrites
the whole column by design and a successful pass commits.

### N5 — cap test was really testing the TTL (FIXED)
`test_cap_drops_the_oldest_entry_first` spread its inserts over 500 seconds,
past the 300 s TTL, so the expiry sweep did the work. Timestamps are now
`now + i*0.1` (a 50 s span) with the final insert at `now + 60`, all inside the
TTL, and the test additionally asserts the dict is exactly at MAX before the
last insert and that every entry except the oldest survives — so only the cap
can explain the drop.

Counts after this pass: `tests/unit` **246 passed**; `tests/web` 21 failed /
**187 passed** / 16 skipped / 3 errors — failing set still byte-identical to
`baseline_failures.txt`; `tests/extract` 35 passed / 15 skipped.

## Addendum 3 — round 3 (NB1–NB3)

### NB1 — the atomic pass held write locks across every download (FIXED)
Making the pass atomic put `reset_is_current` (write locks on ALL speakers
rows) at the front of a transaction that then stayed open across ~200 photo
downloads at up to 30 s each — an hour of held locks, worst case, on the table
this repo has already been burned by long lock holders on.

Split into two phases:
- `resolve_members(hits, known_keys, dest, *, download)` — phase 1, no
  transaction open. Matching plus every download, returning a resolved list of
  `{key, portrait, pov_url}`. Nothing here touches the DB, so a failure
  mid-way leaves no state behind and the already-written files are reused.
  `apply_pass` explicitly `rollback()`s after reading `known_keys` so the
  connection is not left "idle in transaction" across the fetch.
- `write_pass(conn, resolved, *, apply)` — phase 2, one short transaction:
  reset → apply the resolved list → fallback → single commit, rollback and
  re-raise on any failure. No network inside, so locks are held for
  milliseconds.

Test injection moved accordingly: the mid-pass failure is now injected into
`apply_member` (inside phase 2), because a failing *download* no longer proves
anything about DB atomicity once downloads are outside the transaction. Added
`test_downloads_happen_with_no_transaction_open`, which asserts the
connection's `transaction_status` is IDLE at download time. Both were
confirmed to fail against the pre-split shape.

### NB2 — destructive tests could have run against production (FIXED)
`tests/web`'s default DSN is production totoro `:5433`, and the `apply_pass`
tests commit a whole-table `is_current` rewrite — inert today only because
prod lacks the 005 columns, i.e. a corruption trap armed by the migration.
The `committed_members` fixture now calls `pytest.skip` unless
`HANSARD_DESTRUCTIVE_DB_TESTS=1`, with a message naming the variable and the
reason. Module docstring updated with the full invocation; CLAUDE.md's members
section carries a one-line test note.

Verified both ways: with the var, 7 passed; without it, 2 passed / 4 skipped
(the rollback-only tests still run).

### NB3 — a skipped pass exited 0 (FIXED)
`run()` now returns its summary and `fetch-portraits` raises
`click.ClickException` when `skipped` is set. The refresh script's stage is
already non-fatal, so this surfaces as a `notify_failure` Slack alert and the
night's run continues — instead of a permanently broken members API freezing
`is_current` for months in silence, which is the same failure mode that let
the corpus go 4.5 months stale.

Test: `tests/unit/test_cli_fetch_portraits_exit.py` — skipped summary exits
non-zero and says so; successful summary exits 0. It substitutes our own
`run()` (not a service) because the real one calls the members API and opens
Postgres, and the test is only about the exit code.

Counts after round 3: `tests/unit` **248 passed**; `tests/web` (without the
destructive var) 21 failed / **183 passed** / 21 skipped / 3 errors — failing
set still byte-identical to `baseline_failures.txt`; with
`HANSARD_DESTRUCTIVE_DB_TESTS=1`, `tests/web/test_fetch_portraits_db.py` is
7 passed; `tests/extract` 35 passed / 15 skipped. `scripts/refresh_corpus.sh`
still untouched (`bash -n` clean).
