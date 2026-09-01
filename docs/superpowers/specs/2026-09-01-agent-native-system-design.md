# Hansard as an agent-native system — design

Date: 2026-09-01
Status: approved by dw 2026-09-01 ("approval, go until end"). Decisions were
proposed by Claude at dw's direction ("make the whole system agent-intuitive,
agent-ergonomic, agent-accretive").
Builds on: `2026-08-18-hansard-ai-interface-design.md` (consumer surface —
unchanged by this spec except where named below).

## The system, stated once

Hansard is a **provenance-preserving mirror with derived legibility layers**.
Everything in the repo is one of five layers, and every rule in this spec is a
property of a layer boundary:

```
L4  Self-description   corpus_coverage · /llms.txt · /about-data · /health
                        (this spec adds: hansard status · hansard doctor · refresh ledger)
L3  Surfaces           HTML · ?format=md|json · /mcp — ONE formatter (aiformat.py),
                        every output opens with the coverage envelope
L2  Derived legibility speakers · speaker_roles · interjections · chunks+vectors ·
                        summaries · portraits — pure functions of L1, rebuilt wholesale
L1  The Record         speeches + extraction_log (per-day journal) — verbatim,
                        provenance-carrying (fetched_at, pdf_url)
L0  Sources            Parliament search API (canonical, 2018-12+) · PDF mirror
                        (archival) · hansard_cache/ (immutable: fetched once, never refetched)
```

Cross-cutting invariants, each with the place that enforces it:

| # | Invariant | Enforced by (today) |
|---|-----------|---------------------|
| 1 | **Verbatim fidelity** — the system never invents text (no inferred paragraphs, whitespace-only backfills) | `is_whitespace_only_change` gate in `scripts/backfill_paragraphs.py` |
| 2 | **Rebuildability** — every L2 artifact is derivable from L1; wholesale rebuild is the only update path | `rebuild-speakers` / `mine-*` CLIs; refresh ordering in `scripts/refresh_corpus.sh` |
| 3 | **Envelope first** — no machine output without its scope | `aiformat.envelope`, unit tests in `tests/unit/test_aiformat.py` |
| 4 | **Absence ≠ evidence** — out-of-coverage is a first-class answer | `resolve_speaker` verdicts, `out_of_coverage_note`, tests in `tests/web/test_mcp.py` |
| 5 | **No assertions beyond the record** — no passed/defeated claims, no counts from semantic similarity | bill-page guard test, `aggregate` keyword-only rule |
| 6 | **Key discipline** — join on `speaker_key`, bill identity is the full title | `hansard.names.canonical_key`, `web/app/bills.py` regex, CLAUDE.md prose + two hand-run SQL checks |

## Problem

The system already serves **consuming** agents well (the 2026-08-18 interface
spec). It serves the **operating** agent — the one keeping it alive — almost
entirely through lore. Situational awareness today means: prose in CLAUDE.md,
two SQL snippets you must remember exist, `journalctl` spelunking on totoro,
`systemctl list-timers`, and a tablespace audit query pasted from a doc. An
agent dropped into an incident reconstructs system state from ~8 sources
before it can reason. Concretely:

- **No single answer to "what state is the system in?"** Corpus currency,
  chunk backlog, whether speakers were rebuilt after the last extract,
  whether last night's non-fatal mine-* stages actually ran — each is a
  separate query against a different table or log.
- **Non-fatal stage failures evaporate.** The refresh script deliberately
  continues past mine-roles/portraits/summaries failures (correct), but the
  only record is a scrolled journal line and a Slack ping. Three weeks later
  nothing can say "summaries have been failing since the 12th".
- **Invariant #6's checks are prose.** The dash-parse and
  interjection-attribution queries live in CLAUDE.md as text to paste. A
  check that lives in prose is run at rollouts and forgotten between them.
- **Freshness is undescribed at L4.** `corpus_coverage` states the window but
  not the cadence — a consuming agent cannot distinguish "corpus is stale"
  from "Parliament is in recess", and an operating agent cannot see the last
  refresh outcome without SSH.

## Principles (the design test for every decision below)

1. **One question, one call.** Any situational question — consumer or
   operator — is answerable by a single command/endpoint with machine-readable
   output. If answering requires assembling N sources, that assembly belongs
   in code, once.
2. **Lore hardens into checks.** Any prose invariant that can be verified
   mechanically becomes an executable check; the prose shrinks to a pointer.
   This is what "accretive" means here: each incident's lesson lands as a new
   named check, not a new paragraph an agent may not read in time.
3. **One vocabulary across roles.** The operator surface speaks the same
   envelope language as the consumer surface: coverage window, freshness,
   scope, stated limitations. `hansard status` and `corpus_coverage` are the
   same self-description at two altitudes.
4. **Reporting is not judging.** Status describes; doctor judges. A status
   command that exits nonzero because it dislikes what it sees can't be used
   to look at a broken system.

## Decisions

### D1. `hansard status [--json]` — the system in one call

New CLI command reporting, in layer order:

- **Record (L1):** coverage window, speech count, `max(fetched_at)`,
  extraction_log done/pending counts, days with `last_error` set.
- **Derived (L2):** per-artifact freshness and backlog — speeches without
  chunks (the embed backlog), speakers row count, roles/interjections row
  counts, summaries coverage (% of speeches with summary), and whether each
  derived stage's last successful run postdates the last successful extract
  (from the D3 ledger).
- **Refresh (ops):** last run's stages with outcomes and timestamps, from the
  D3 ledger; "no refresh recorded" is a valid report.
- **Storage:** the tablespace shape audit (expect one row, `nvme`) — the
  CLAUDE.md SQL, executed rather than pasted.

Exit codes: 0 = reported; 2 = could not reach the DB (message, no traceback).
Never 1 — judging is doctor's job (principle 4). `--json` emits the same
report as one JSON object; the human rendering is a pure function of that
object so the two cannot disagree.

### D2. `hansard doctor [--json]` — invariants as executable checks

Named checks, each traceable to the lore it replaces; exit 0 = all pass,
1 = violation(s), 2 = could not check. A check whose precondition is absent
(empty table on a scratch DB) reports `skipped`, not `fail`.

| Check | Verifies | Lore source |
|---|---|---|
| `speaker-join` | every `speeches.speaker_key` exists in `speakers.name` (0 orphans) | CLAUDE.md "two schema facts" |
| `dash-parse` | no `speakers.electorate` matches `[–—-]` | members-pages rollout step 8 |
| `interjection-attribution` | Council's unattributed rate not wildly above Assembly's (systematic resolution failure detector; threshold in code, with rationale) | rollout step 8 |
| `tablespace` | one row, `nvme`, nothing on `pg_default(HDD)` | CLAUDE.md storage section |
| `chunk-integrity` | no chunk references a missing speech | implicit until now |
| `derived-freshness` | last successful `rebuild-speakers` ≥ last successful `extract` (ledger) | refresh-ordering prose |

Doctor is DB-only and read-only. Surface-behaviour invariants (envelope
presence, no-passed-claims) stay where they are — in the test suite — because
they guard code, not data; doctor guards data, which changes nightly without
a test run.

### D3. `refresh_runs` — the refresh ledger (migration 006)

```sql
CREATE TABLE refresh_runs (
    run_id      TEXT NOT NULL,          -- e.g. 2026-09-01T04:00:13+10:00, one per script invocation
    stage       TEXT NOT NULL,          -- extract | rebuild-speakers | mine-roles | ...
    started_at  TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ,
    exit_code   INTEGER,
    detail      TEXT,
    PRIMARY KEY (run_id, stage)
);
```

Written by a new `hansard log-stage` subcommand called from
`scripts/refresh_corpus.sh` around each stage (upsert on the primary key, so
re-running is safe). Two disciplines carried over from the Slack webhook:
**logging failure never fails the refresh**, and the `run_id` is included in
Slack alerts so an alert correlates to a ledger row. This table is what makes
D1's "refresh" section, D2's `derived-freshness`, and D5's freshness lines
possible — it is the one new fact-home this spec creates, and everything else
reads it.

### D4. `/health` grows a triage payload

Today `/health` says `{status, db}`. It gains: `corpus_current_to`
(max speech date), `last_refresh` (`run_id`, `finished_at`, list of failed
stages — empty list when green, `null` when no ledger rows), and
`chunk_backlog`. Cheap (one ledger query + `corpus_stats`), read-only, and it
means triage-level questions need no SSH. Anything mutating stays SSH-only —
the HTTP surface never operates the system, it only describes it.

### D5. Freshness becomes part of self-description (L4, consumer side)

- `corpus_coverage` (MCP) and `/llms.txt` gain a cadence paragraph: refreshed
  nightly from the Parliament API; Hansard revises proofs, so days within the
  last ~3 weeks may change; last refresh completed `<ts>` (from the ledger,
  omitted gracefully when empty).
- This lets a consuming agent distinguish "stale corpus" from "Parliament in
  recess" — the coverage_end date plus the stated cadence answers it.

### D6. `/llms.txt` gains a Recipes section

The 2026-08-18 spec designed the tool surface against 12 use cases but never
published the compositions. Add ~6 recipes (one line each: question shape →
tool sequence), e.g. "Position synthesis: resolve_speaker →
search_hansard(speaker=key) → get_speech" and "Quote verification:
search_hansard(mode=exact) → get_speech → cite pdf_url". Calling agents stop
rediscovering the intended paths; costs a few hundred bytes of static text.

### D7. Lore migration in CLAUDE.md (after implementation, not before)

Once D1/D2 ship, the CLAUDE.md tablespace-audit SQL and the two rollout
verification queries are replaced by pointers to `hansard doctor` (one fact,
one home — the SQL's home becomes the code). The layer tower from this spec's
opening section is added to CLAUDE.md as the orientation map. CLAUDE.md keeps
owning current state; this spec, like all specs, freezes at approval.

## Out of scope

- **No new MCP tools, no tool renames.** The consumer surface is proven and
  stable; D5/D6 only add text to existing outputs.
- **No auth, no ops-over-HTTP.** `/health` describes; it never mutates.
- **No changes to refresh ordering or fatality decisions** — the script's
  ordering rationale stands; it only gains ledger writes.
- **No dashboard.** `status --json` is the interface; a human page over it is
  a later, separate decision.
- **No DAG engine.** Five stages in a shell script with documented ordering
  do not need an orchestrator; the ledger gives observability without one.

## Testing

- `tests/unit/test_status_render.py` — human rendering is a pure function of
  the report dict: layer sections present, "no refresh recorded" case, JSON
  round-trip equals the dict.
- `tests/extract/test_status_doctor.py` — against a live DB (skips without
  `HANSARD_PG_DSN`, same convention as `test_store.py`): status reports the
  real window; doctor's checks each runnable; `log-stage` upsert is
  idempotent (run twice, one row).
- `tests/web/test_health.py` — `/health` payload shape with and without
  ledger rows; never 500s when the ledger table is empty.
- `tests/web/test_machine_formats.py` (extend) — `/llms.txt` contains the
  Recipes section and the cadence paragraph.
- Acceptance: on totoro, `hansard status --json | jq .` answers "is the
  corpus current, is anything backlogged, did last night go green" in one
  call; `hansard doctor` exits 0 on the production DB.
