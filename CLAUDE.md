# CLAUDE.md

Project-specific notes for Claude Code working in this repo. User-global rules live in `~/.claude/CLAUDE.md`.

## What this is

Pipeline that turns Victorian Parliament Hansard speeches into a searchable corpus, sourced directly from the canonical Vic Parliament Hansard search API.

```
scrape PDFs (bash, archival)        →  hansard_pdfs/*.pdf
extract speeches (Python, primary)  →  Postgres speeches/speakers
mine roles/interjections/portraits  →  Postgres speaker_roles/interjections + speakers.portrait
embed chunks                        →  Postgres chunks (vector(1024) HNSW + tsvector GIN)
web UI (FastAPI)                    →  hansard.realmindsai.com.au
```

The PDF scraper still runs weekly as an archival mirror, but the speech corpus is built directly from the search API rather than re-derived from PDFs through OCR + classification. The earlier docling+parser+classifier path was retired in 2026-04 after the LLM continuation classifier was found to have a polarity bug contaminating ~96% of historical decisions.

Production runs on **totoro** (`/tank/code/hansard/`). Local dev on dewlap4 stays in sync via `git pull` on totoro after pushing here.

## System model — orient here first

Five layers; every rule in this file is a property of a layer boundary. Full
model + invariant table: `docs/superpowers/specs/2026-09-01-agent-native-system-design.md`.

```
L4  Self-description   corpus_coverage · /llms.txt · /about-data · /health ·
                        hansard status · hansard doctor · refresh_runs ledger
L3  Surfaces           HTML · ?format=md|json · /mcp — ONE formatter (aiformat.py)
L2  Derived legibility speakers · speaker_roles · interjections · chunks · summaries
                        — pure functions of L1, rebuilt wholesale, never hand-edited
L1  The Record         speeches + extraction_log — verbatim, provenance-carrying
L0  Sources            Parliament search API · PDF mirror · immutable hansard_cache/
```

**Situational awareness is one call, not archaeology:** `hansard status
[--json]` reports record/derived/refresh/storage state (exit 2 = no DB, never
judges); `hansard doctor [--json]` judges the data invariants (exit 1 =
violation); `/health` serves the triage payload remotely (corpus_current_to,
last_refresh, chunk_backlog). Check these before journalctl or hand SQL.

## Pipeline stages — current state

| Stage | Code | Output | Status |
|---|---|---|---|
| 1. Scrape PDFs | `download_hansard/` (bash, idempotent) | `hansard_pdfs/*.pdf` | Working. Weekly cron Sun 02:00 on totoro. Reference archive only — does not feed the speech corpus. |
| 2. API extract | `src/hansard/extract/` + `hansard extract` CLI | `speeches`/`speakers` rows in Postgres `hansard` | Working. Phase 1 = 2018-present (~94k speeches across 354 sitting days). Cache under `/tank/code/hansard/hansard_cache/`. |
| 2a. Mine roles/interjections/portraits | `hansard mine-roles`, `mine-interjections`, `fetch-portraits` CLIs | `speaker_roles`/`interjections` rows + `speakers.portrait`/`pov_url`/`is_current` | Working. Derived from `speakers`/`speaker_key`, so runs after rebuild-speakers. Non-fatal in the refresh script. **`speaker_year_counts` is NOT written here** — `hansard rebuild-speakers` writes it (the index sparklines read it), so a mine-* stage failing never empties it. |
| 3. Embeddings | `web/db/embed.py` | `chunks` rows + 1024-dim BGE embeddings | Working. Run after each extraction batch. ~156k chunks for the Phase 1 corpus. |
| 4. Web | `web/app/` + `web/hansard.service` | FastAPI on totoro:8200 (proxied to `hansard.realmindsai.com.au`) | Working. Reads Postgres `speeches`/`chunks`/`speakers`/`speaker_roles`/`interjections`. Routes: `/members` (canonical index), `/members/<key>` (canonical profile); `/speakers` and `/speaker/<name>` 301-redirect to these. |

## Key paths

**This repo (local dev):** `~/code/personal/hansard/`
**Production checkout:** totoro `/tank/code/hansard/`

On totoro:
- `download_hansard/` — PDF scraper + integrity helpers
- `download_hansard/hansard_pdfs/` — 1314+ PDFs (caught up to 2026-04-02)
- `hansard_cache/enum/`, `hansard_cache/detail/` — cached HTML from the search API, keyed by date+position. Never re-fetched after the first download.
- Postgres `hansard` DB on `:5433` (localhost-bound):
  - `speeches` — ~94k rows, source_method='api' canonical
  - `chunks` — ~156k rows with `vector(1024)` HNSW index + `tsvector` GIN
  - `speakers` — ~193 distinct MPs aggregated from speeches
  - `extraction_log` — per-day extraction state for resume

### Storage: hansard objects live on NVMe, not the tank mirror (2026-08-18)

The cluster's `data_directory` is `/tank/services/postgres/data` — the **spinning**
2×6TB mirror. Semantic search was taking 6–22 s per novel query because each new
query vector walks uncached HNSW graph regions, and a random read on that mirror
costs ~25 ms (`EXPLAIN (ANALYZE, BUFFERS)` showed 2202 ms of a 2212 ms query was
`I/O Timings: shared read`). Repeating the *same* query was 62 ms, which is what
made it look intermittent. The HNSW index was being used correctly the whole time
— this was never a query-plan or embedding-model problem.

Fix: all 17 `public` tables/indexes moved to the pre-existing `nvme` tablespace
(`/nvme/models/postgres`, ZHITAI NVMe). Novel queries went 6–8 s → **~70 ms**, and
`sdb`/`sdc` utilisation dropped from 92–95% to ~1%.

`ALTER DATABASE hansard SET default_tablespace = nvme` is set, so new objects land
there automatically. **But `CREATE INDEX` with an explicit `TABLESPACE` clause, or
a restore from a dump that carries tablespace info, can put things back on the
mirror.** After any schema migration or reindex, re-audit: run `hansard doctor`
— its `tablespace` check IS this audit, executable (the SQL's one home is
`src/hansard/status.py::TABLESPACE_SQL`).

The expected count is **not** a fixed 17 any more — migration 005 (members
pages) added tables and indexes and took it to roughly two dozen, and every
later migration moves it again. The check audits the *shape*, not the number:
one row, `nvme`, and nothing under `pg_default(HDD)`. The same check is step 2
of the members-pages rollout below.

Two consequences: `pg_basebackup`/dump-restore must account for the tablespace, and
the DB now depends on `/nvme/models` being mounted.

Do **not** reach for `pg_prewarm` here — tried it, and it made things *worse*.
totoro runs with ~1 GB free of 62 GB and 14 GB already in swap (ZFS ARC at 11.5 GB
plus `shared_buffers=8 GB` double-cache), so forcing 1.2 GB of index into
`shared_buffers` just pushed other pages out to swap. That memory pressure is
still unaddressed and is a separate problem from search latency.

### Two schema facts that are easy to get wrong

**`speeches.filename` is per-SPEECH, not per sitting file.** Values look like
`2026-07-29_259` — date plus position within the day. A debate is therefore
**`(date, section_header)`**. Keying on filename means "one speech", which is
exactly why the homepage feed showed the same speaker/bill/date twice and why
`/debate/<filename>/<section>` rendered a single contribution while calling
itself the debate. The route still takes a filename (so old links work) and
recovers the date from its prefix via `display.date_from_filename`.

**`speakers.name` is a canonical key, not a display name.** It is
`hansard.names.canonical_key(speeches.speaker)` — apostrophes folded, trailing
`(Party)` stripped, casefolded. Never join `lower(speeches.speaker) = speakers.name`;
join **`speeches.speaker_key = speakers.name`**. Five queries did the former, which
silently returns NULL party/electorate for every spelling variant. `speakers.display_name`
holds the verbatim spelling for rendering — do **not** apply Jinja's `title` filter to a
speaker name; the source already says "Bev McArthur", "Daniela De Martino",
"Gabrielle de Vietri", and `| title` turns those into "Bev Mcarthur".

Run `hansard rebuild-speakers` after any extraction — it recomputes `speaker_key`
and rewrites `speakers` + `speaker_parties`. Spec:
`web/db/migrations/003_speaker_identity.sql`.

### Speech paragraphs: the upstream format changed in 2020

`speeches.text` originally held zero newlines across all 100,517 rows — the
longest speech a single 322,876-character slab. The cause was `parser.py`
joining the source's real `<p>` elements with `" "` and then collapsing `\s+`.
Fixed (hansard-klo); `scripts/backfill_paragraphs.py` replays it over stored
rows by re-parsing the **cached** detail HTML, so it costs no API calls.

**The recovery is inherently partial, and that is upstream's doing, not a bug:**

| Era | Pages with >1 `<p>` upstream | Speeches | Multi-paragraph after backfill |
|---|---|---|---|
| 2018–2019 | 0.3–1.7% | 11,926 (11.9%) | 219 (1.8%) |
| 2020– | ~100% | 88,591 (88.1%) | 50,269 (56.7%) |

Backfill run 2026-08-18: scanned 100,517, **updated 50,488**, unchanged 50,029,
refused 0. Note the gap between "88,591 pages have paragraph markup" and
"50,488 rows changed" — most of the difference is speeches that genuinely are
one paragraph (interjections, procedural one-liners), not a failure to apply.
Don't read a future run's lower-than-expected update count as a bug.

Pre-2020 detail pages are a flat text blob with no paragraph markup at all.
Do **not** "fix" that by inferring breaks from sentence endings or length —
this is a verbatim record and invented paragraphing is a fidelity bug. The
backfill refuses any row where the re-parse changes more than whitespace
(`is_whitespace_only_change`); keep that gate.

**Embeddings are deliberately unaffected.** `web/db/embed.chunk_text` collapses
whitespace before tokenising, so restoring paragraphs does not shift chunk
boundaries or invalidate the ~156k stored vectors. `chunks.tsv` is a generated
column and `to_tsvector` ignores whitespace, so keyword search is untouched
either way. The cost, accepted: search *snippets* stay single-paragraph.

**Provenance columns:** `pdf_url` is the official Parliament PDF and resolves (verified
HTTP 200). `external_url` is a search-session-scoped `isysquery/<uuid>` link and is
**dead — 404 on every row**; never build a citation on it. `fetched_at` is populated
per speech and is the real "last updated" source.

### Members pages (2026-08-18, migration 005)

`/members` is the canonical index (pagination, chamber/status/party/era filters,
party timelines) and `/members/<key>` the canonical profile (roles, activity,
topics, notable speeches, interactions, scoped ask). `/speakers` and
`/speaker/<name>` now 301 to these — keep the old routes working, don't remove
them.

**Metric definition changed:** `speakers.speeches_per_sitting_day` used to be
`speech_count / days-the-member-spoke` (days spoken), which rewarded speaking on
consecutive days rather than being active relative to opportunity. It is now
`speech_count / house_sitting_days`, where `house_sitting_days` is the count of
days *their house* sat within the member's first/last-seen window — so the
value can legitimately be **< 1.0** for a quiet member. `speakers.sitting_days`
is unchanged and still means "days on which the member spoke", not a sitting
count — don't confuse the two columns.

**`speaker_roles` and `interjections` are derived tables, rebuilt wholesale by
the `mine-roles`/`mine-interjections` CLIs** (`hansard/roles.py`,
`hansard/interject.py`) from `speeches`/`speaker_key` text — the underlying
speech text is never modified. Re-running a mine-* stage after a corpus refresh
recomputes these from scratch; there's no incremental update path.
**Interjection counts are lower bounds**: only *named* interjections
(`interjector_key` resolved) are attributable, so anonymous "Members
interjecting" rows are stored (for audit) but excluded from the interaction
counts and network aggregates shown on profile pages.

**Migration + rollout** (`web/db/migrations/005_members_pages.sql`, human-gated,
not part of routine deploys):

0. `sudo systemctl stop hansard-refresh.timer` FIRST. The daily refresh runs the
   same mine-* stages this rollout backfills by hand; a timer firing mid-rollout
   runs old code against a new schema (or the reverse) with nobody watching.
1. `git pull --ff-only` on totoro **before** any backfill — the CLIs you are
   about to run must be the ones this branch ships, not the previous checkout's.
2. Apply `005_members_pages.sql` on totoro as `postgres` (tables in this DB are
   postgres-owned — see the 001 header): `sudo -n -u postgres psql -p 5433 -d
   hansard -f web/db/migrations/005_members_pages.sql`.
3. Re-audit tablespaces (see "Storage" above) — expect every `public` relation
   still on `nvme` (audit the shape, not a fixed count).
4. Backfill in order: `hansard rebuild-speakers && hansard mine-roles &&
   hansard mine-interjections && hansard fetch-portraits` — roles/interjections/
   portraits all read `speakers.speaker_key`, so they must follow
   rebuild-speakers, and must run once by hand before the scheduled refresh's
   non-fatal stages have anything to build on.
5. **Expect the first `fetch-portraits` to match zero photos.** Its
   `_IMAGE_FIELD_CANDIDATES`/`_POV_URL_FIELD_CANDIDATES` are guesses — the
   members-API response was never inspected live (see that module's docstring).
   Dump one real row (`curl -s "<VIC_MEMBERS_API>" | jq '.hits[0]'` — the exact
   URL is `web/db/scrape_electorates.VIC_MEMBERS_API`), put the real field names
   at the front of those tuples, and re-run `hansard fetch-portraits`.
6. Deploy the web app; smoke-test `/members`, `/members/<key>`, `?format=md`
   (index and profile), and confirm `/speakers` still redirects.
7. Smoke a **semantic-mode scoped `/ask` on a low-volume member** — the case
   that breaks is the quiet backbencher, not the minister: note how many
   passages retrieval actually returns and how long the answer takes. A scoped
   ask that retrieves ~nothing should say so, not answer confidently from three
   fragments.
8. Run `hansard doctor` — its `dash-parse` and `interjection-attribution`
   checks are these verifications, executable (home: `src/hansard/doctor.py`,
   with the why for each threshold). Note doctor's dash predicate is
   deliberately NARROWER than the `[–—-]` this step originally prescribed:
   a bare hyphen in a compound electorate name ("South-West Coast") is
   legitimate — the first doctor run (2026-09-01) proved the wide predicate
   flags 12 real electorates and zero leaks. The leak signature is an
   en/em dash or a spaced hyphen.
9. `sudo systemctl start hansard-refresh.timer` again, then confirm the next
   `hansard-refresh.service` run is green end-to-end (mine-* stages included).
   `hansard fetch-portraits` now exits non-zero when it skips (empty API
   response, or zero matched members), so a frozen `is_current` shows up as a
   Slack notify from the non-fatal stage instead of silently succeeding.

**Test note:** `tests/web/test_fetch_portraits_db.py`'s `apply_pass` tests
commit a whole-table `is_current` rewrite, so they skip unless
`HANSARD_DESTRUCTIVE_DB_TESTS=1` is set. Point them at a scratch DB only —
`tests/web`'s default DSN is production totoro `:5433`.

### Bills, Sittings and the Ask cache

Three browse axes now exist beside search: **speaker** (`/members/<key>`, see
"Members pages" above), **day** (`/sittings/<date>`), and **bill**
(`/bills/<slug>`).

**Bills** (`web/app/bills.py`) are `section_header` values ending in `BILL <year>`
— 544 of them. Do **not** loosen this to "contains BILL": that matches condolence
motions for people named Bill (`BROTHER BILL FIRMAN`, `WILLIAM ‘BILL’ CHURCH, OAM`)
and year-less references. Bill identity needs **no** canonicalisation, unlike
speakers: the full title is the identity, and stripping the parenthetical merges
five different `JUSTICE LEGISLATION AMENDMENT (…) BILL 2025` bills into one.

`activity_type` supplies the legislative lifecycle. Only values in `STAGE_ORDER`
count as passage; anything else (question time, members statements, petitions)
renders under "Also raised in" so the record stays complete without being
mislabelled.

**No page asserts whether a bill passed.** Royal assent is recorded for 157 of 568
bills while 392 reached third reading, so absence of assent is not evidence of
failure. A test asserts no bill page contains a passed/defeated claim; keep it.

**Ask answers are cached** (`web/app/ask_cache.py`, `ask_answers` table) on
(normalised question, corpus fingerprint). Revisiting a question serves the stored
answer — `?refresh=1` is the only thing that regenerates. The fingerprint means a
refresh that adds speeches retires cached answers automatically.

### AI-native interface (llms.txt, format=md/json, /mcp)

Spec: `docs/superpowers/specs/2026-08-18-hansard-ai-interface-design.md` (hansard-a7e).

Three surfaces, **one formatter** (`web/app/aiformat.py`) — ?format=md|json on
`/search`, `/members/<key>`, `/debate/…`, `/sittings/<date>`, `/bills` and `/bills/<slug>`;
`/llms.txt`; and an MCP server at `/mcp` (`web/app/mcp_server.py`, FastMCP,
stateless streamable HTTP, retrieval-only — 11 tools, shared SQL in
`web/app/queries.py`). hansard-7pk (copy-for-AI) must reuse `aiformat`, not
grow a second formatter.

Rules that tests enforce — keep them:
- Every machine-readable output opens with the coverage envelope (window,
  counts, "This block: …", verbatim-not-fact caveat).
- Out-of-coverage is a first-class answer (`resolve_speaker("Steve Bracks")`
  says "not in the corpus window", never an empty list).
- No bill output claims passed/defeated — same rule as the bill pages.
- MCP tools never leak tracebacks; errors are guidance text.
- `/search`'s machine surface takes `speaker=` as an **exact canonical-key
  match**, not a substring: the value is run through `hansard.names.canonical_key`
  and compared to `speeches.speaker_key`, so "Allan" matches nothing and
  "jacinta allan" matches. Resolve a name with `resolve_speaker` (or take the
  `key:` field from `/members?format=md`) before filtering on it.
- `aggregate` counts keyword matches only — semantic similarity has no match
  cutoff, so counting it would fabricate numbers.

Gotchas: the mounted MCP sub-app's lifespan never runs, so `main.py`'s
lifespan runs `mcp.session_manager.run()` (and the mount call at import time
is what creates the session manager — don't reorder). DNS-rebinding host
whitelisting is disabled (public endpoint behind nginx; it 421s unknown Host
headers otherwise). `/mcp` is open but rate-limited per client (token bucket:
burst 10, 2 req/s sustained — an MCP handshake is a burst, so a min-interval
limiter 429s every real client; key from CF-Connecting-IP/X-Forwarded-For
because behind cloudflared the socket peer is always localhost —
`web/app/rate_limit.py`).

## Corpus refresh (scheduled)

```
scripts/refresh_corpus.sh   extract -> rebuild-speakers -> mine-roles -> mine-interjections
                             -> fetch-portraits -> embed -> generate-summaries
web/hansard-refresh.timer   daily 04:00, Persistent, 20m jitter
```

Install on totoro:

```bash
sudo cp web/hansard-refresh.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now hansard-refresh.timer
systemctl list-timers hansard-refresh.timer     # confirm it is armed
sudo systemctl start hansard-refresh.service    # run once now
journalctl -u hansard-refresh.service -n 50
```

Ordering is load-bearing: embeddings must not run before the day's speeches are
committed, and speaker identities must be rebuilt before the web app joins on
`speaker_key`. `mine-roles`/`mine-interjections`/`fetch-portraits` also read
`speakers`/`speaker_key`, so they run right after rebuild-speakers (before or
after embed doesn't matter — they don't touch chunks). Summaries and the three
mine-* stages are all deliberately non-fatal. The script uses a 21-day
lookback rather than "since last date" because Hansard corrects proofs after first
publication; re-reading is cheap (cached) and the upsert is keyed on date+position.

**Every stage writes the `refresh_runs` ledger** (migration 006) via
`hansard log-stage`, ||-absorbed so a ledger failure can never break the
refresh. `hansard status` (or `curl /health`) reads it back — did last night
go green, which non-fatal stage has been failing — so check that before
journalctl. The Slack alert carries the run_id that keys the ledger rows.

**Before this existed the corpus went 4.5 months stale silently** — only the PDF
mirror was scheduled. If `/about-data` shows a stale "record last updated", check
`hansard status`, then `systemctl list-timers`.

## Scraper (`download_hansard/`)

Idempotent. Single entry point. Spec: `docs/superpowers/specs/2026-04-27-idempotent-hansard-download-design.md`.

```bash
./sync.sh                 # normal cron-safe run
./sync.sh --full          # refetch all listing pages
./sync.sh --allow-shrink  # bypass shrink guard
```

### Scraper gotchas

- **Vic Parliament API field is `.result.totalMatching`** — not `totalCount`.
- **API is reverse-chronological**: page 1 = newest debates, last page = 1851.
- **Pre-2000 historical archive (1851–1999) is ~4060 PDFs** that are not on disk and probably not wanted.

## Extract (`src/hansard/extract/`)

Spec: `docs/superpowers/specs/2026-04-28-api-extraction-pipeline-design.md`.
Plan: `docs/superpowers/plans/2026-04-28-api-extraction-pipeline.md`.

```bash
hansard extract --since 2016-01-01 --end today           # full extraction
hansard extract --since 2024-01-01 --end today --dry-run-no-write  # smoke
hansard reset-day 2024-08-14                              # clear one day's cache + DB rows
hansard verify                                            # extraction_log summary
```

`extract_range` commits per day so a multi-day run is restartable from `extraction_log`. Mid-run failures leave that day pending; the next invocation resumes.

### Extract gotchas (deployment-time discoveries)

- **API search index only covers 2018-12 onwards.** Despite the form offering 1991–2026 in the year filter, queries before 2019 return zero results. The 2016–2018 PDFs exist on disk but aren't in the search index — that material is reachable only through the docling pipeline, which we retired.
- **Pagination is path-based**: `/isysquery/<uuid>/<start>-<end>/list/`, NOT `/<page>/results/`.
- **`IW_BATCHSIZE=100` is silently clamped to 50 on `/search`** but honoured on the path endpoint.
- **No-sitting calendar days are bulk-marked complete** at run start by joining against PDF filenames in `download_hansard/hansard_pdfs/`. Walking 3,650 calendar days at 5 sec each was burning 5 hours of probes; PDF-derived sitting list cuts that to ~400 actual queries.
- **Postgres tables are owned by `postgres`, not `hansard_svc`.** Schema migrations need `sudo -n -u postgres psql`. Day-to-day DML is fine on `hansard_svc`. The `web/db/migrations/001_api_extraction_schema.sql` header documents this.

## Tests

```bash
bats tests/download_hansard/        # 31 tests covering the bash scraper
uv run pytest tests/unit/           # ~89 pure-logic tests, no DB needed
uv run pytest tests/extract/        # ~45 tests: extract package
uv run pytest tests/web/            # web app tests (need live DB)
```

`tests/e2e/test_ui.py` needs playwright, which is not installed — it errors on
collection, so exclude it or install playwright:
`uv run pytest tests/unit tests/web tests/extract tests/integration`.

`tests/unit/` holds the display and identity logic (`names`, `display`, `feed`) as
pure functions precisely so it runs without Postgres or the encoder.

### Running extract tests off-box

`tests/extract/test_store.py` and the integration tests hit Postgres on totoro `:5433`. That port is intentionally localhost-only — direct `host=totoro port=5433 ...` from dewlap4 fails with "no route to host". Use an SSH tunnel:

```bash
ssh -f -N -L 15433:localhost:5433 totoro
HANSARD_PG_DSN="host=localhost port=15433 dbname=hansard user=hansard_svc password=hansard_dev" \
  uv run pytest tests/extract/
pkill -f "ssh -f -N -L 15433"
```

Tests skip silently if `HANSARD_PG_DSN` is unset.

**An aborted tests/web run can leak fixture rows into the production DB**:
several web tests commit fixture speakers/speeches (then delete at teardown),
so a run killed mid-test leaves them behind. Found 2026-09-01 as four 2099-
dated speeches and two fixture speaker identities live in prod (`hansard
status` showed coverage ending 2099-03-20). `hansard status`/`doctor` surface
this; the wholesale `rebuild-speakers` in the nightly refresh clears the
speaker side once the speeches are deleted.

## Web service config (`web/.env` on totoro)

Read by `web/app/config.py` (pydantic-settings, `HANSARD_` prefix):

| Var | Notes |
|---|---|
| `HANSARD_LLM_MODEL` | `anthropic/claude-haiku-4-5-20251001`. Switched off OpenAI 2026-08-18 when that account hit `credit_balance_exhausted` and every `/ask` answer became a 429 dump. Auth comes from the `anthropic` key already in the `llm` keystore on totoro — no env var needed. |
| `HANSARD_SLACK_WEBHOOK_URL` | Ops alerts for `/ask` failures and refresh-stage failures. **Empty = alerting disabled** (best-effort, never breaks a response). Configured in prod 2026-08-18. Source of truth is 1Password: `op read "op://RMAI_Tools/Slack Bot - RMAI/Webhook URL - rmai-service-health"`. Do not paste it into a unit file or commit it; `web/.env` is mode 600 and gitignored. |
| `HANSARD_CSP_ENFORCE` | `false` (default) sends `Content-Security-Policy-Report-Only`; `true` sends the same policy as enforcing `Content-Security-Policy`. Bead security-89v. The policy and the reason for every directive live in `web/app/csp.py` — that module is its one home; don't restate the directives here. Promote only after watching a browser console against the real UI report no violations; unsetting it is an instant rollback with no deploy. |
| `HANSARD_PG_DSN`, `HANSARD_EMBED_URL`, `HANSARD_EMBED_MODEL`, `HANSARD_DEBUG` | See `config.py` for defaults. |

`/ask` never renders a provider exception to the page — `routers/rag.py` logs the
traceback, fires the Slack webhook, and emits a JSON-encoded `FRIENDLY_ERROR`
through the same SSE path as normal tokens. The client JSON-parses payloads, so an
error path that yields bare HTML renders as escaped-entity soup (that was the
original bug). Both failure points are covered: the pre-stream `hybrid_search` call
and the in-stream LLM iteration. Regression tests: `tests/web/test_rag_errors.py`
(these mock the LLM and Slack deliberately — see the module docstring for why that
doesn't violate the no-mocks rule in `tests/web/conftest.py`).

## Commit convention

Imperative, concrete subject lines under ~70 chars. Spec/plan-style commits use `Co-Authored-By: Claude Opus 4.7`.

The repo `.gitignore` is aggressive: `*.md`, `*.json`, `*.txt`, `*.py`, `*.csv`, `hansard_*/` are all gitignored. **Use `git add -f`** for files git refuses to track.

## Pushing changes that hit totoro

Totoro periodically has its own commits (gazette work). Before pushing big work:

```bash
git fetch origin
git rebase origin/master       # keep history linear
git push
```

Then on totoro: `git pull --ff-only` (stash uncommitted `uv.lock` first if needed).

## Subagent-driven dev caveats

- aria2c hangs cause subagents to timeout silently. If you spawn a subagent that runs the bash pipeline tests, install aria2/flock first or pass mocked URLs.
- The Vic Parliament search API IP-throttles on burst (we got 500s after ~50 requests from dewlap4 in one window). Run any new bulk extractions from totoro, not from the dev box.
- The local SSH agent on dewlap4 sometimes wedges on a specific key (`louisa_rsync`) and refuses signing for new connections. Restart it with `launchctl stop com.openssh.ssh-agent && launchctl start com.openssh.ssh-agent` if `ssh totoro` starts asking for a password.

## What this CLAUDE.md does NOT cover

- Web UI v2 redesign — see `docs/superpowers/specs/2026-04-25-hansard-v2-redesign-design.md`.
- Pre-2018 corpus — out of scope for Phase 1; the search API doesn't have it.
- Agent-native operations layer rationale (`hansard status`/`doctor`,
  `refresh_runs` ledger, triage `/health`, llms.txt recipes) — built and
  deployed 2026-09-01. Spec:
  `docs/superpowers/specs/2026-09-01-agent-native-system-design.md`; plan:
  `docs/superpowers/plans/2026-09-01-agent-native-system.md`. See "System
  model" at the top of this file for the orientation map.
