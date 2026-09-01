# Agent-Native System Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the operating agent the same first-class self-description the consuming agent already has: `hansard status` (system state in one call), `hansard doctor` (invariants as executable checks), a `refresh_runs` ledger written by the nightly script, a triage-grade `/health`, and freshness/recipe text on the consumer surface.

**Spec:** `docs/superpowers/specs/2026-09-01-agent-native-system-design.md`

## Batch Execution Order

| Batch | Task | Create | Modify | Remove | Depends on |
|-------|------|--------|--------|--------|------------|
| 1 | Task 1: refresh ledger + log-stage | `web/db/migrations/006_refresh_runs.sql`, `tests/extract/test_status_doctor.py` | `src/hansard/cli/main.py` | — | none |
| 2 | Task 2: `hansard status` | `src/hansard/status.py`, `tests/unit/test_status_render.py` | `src/hansard/cli/main.py`, `tests/extract/test_status_doctor.py` | — | Batch 1 |
| 3 | Task 3: `hansard doctor` | `src/hansard/doctor.py`, `tests/unit/test_doctor_render.py` | `src/hansard/cli/main.py`, `tests/extract/test_status_doctor.py` | — | Batch 1 |
| 4 | Task 4: refresh script writes the ledger | — | `scripts/refresh_corpus.sh` | — | Batch 1 |
| 5 | Task 5: web surfaces (health, coverage cadence, recipes) | `tests/web/test_health.py` | `web/app/queries.py`, `web/app/main.py`, `web/app/mcp_server.py`, `tests/web/test_machine_formats.py` | — | Batch 1 |
| 6 | Task 6: lore migration in CLAUDE.md | — | `CLAUDE.md` | — | Batches 2, 3 |

Batches 2, 3, 4, 5 are mutually independent once Batch 1 lands (all four only consume the `refresh_runs` table and the `log-stage` command).

## Global Constraints

- Read-only throughout except the ledger: `log-stage` is the ONLY new write path, and it writes only to `refresh_runs`.
- `hansard status` never judges (exit 0 = reported, 2 = DB unreachable, never 1); `hansard doctor` judges (0 pass / 1 violation / 2 could-not-check). No traceback ever reaches stdout — message text only, mirroring the MCP `_safe` discipline.
- Human renderings are pure functions of the `--json` dict, tested without a DB (`tests/unit/`); DB behaviour is tested against a live DB with the `tests/extract/test_store.py` skip-without-`HANSARD_PG_DSN` convention. No mocks of Postgres.
- Migration 006 runs as `postgres` (tables are postgres-owned — see the 001 header) and must GRANT INSERT/UPDATE/SELECT on `refresh_runs` to `hansard_svc`. After applying on totoro, re-run the tablespace shape audit (CLAUDE.md "Storage").
- `git add -f` for new files (gitignore eats `*.py`/`*.sql`/`*.md`). No new dependencies expected; if one appears, install with `uvi add`.

---

### Task 1: `refresh_runs` ledger + `hansard log-stage`

**Files:**
- Create: `web/db/migrations/006_refresh_runs.sql`, `tests/extract/test_status_doctor.py`
- Modify: `src/hansard/cli/main.py`

**Migration** (exact shape from the spec, D3):

```sql
BEGIN;
CREATE TABLE IF NOT EXISTS refresh_runs (
    run_id      TEXT NOT NULL,
    stage       TEXT NOT NULL,
    started_at  TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ,
    exit_code   INTEGER,
    detail      TEXT,
    PRIMARY KEY (run_id, stage)
);
GRANT SELECT, INSERT, UPDATE ON refresh_runs TO hansard_svc;
COMMIT;
```

**CLI:** `hansard log-stage RUN_ID STAGE --started-at ISO [--finished-at ISO] [--exit-code N] [--detail TEXT]` — a single upsert (`INSERT … ON CONFLICT (run_id, stage) DO UPDATE`). Called twice per stage by the script (start: no exit yet; finish: exit + timestamp), so the upsert must let the second call fill in `finished_at`/`exit_code` without clobbering `started_at`.

- [ ] Write failing tests in `tests/extract/test_status_doctor.py` (module-level skip when `HANSARD_PG_DSN` unset; use a throwaway `run_id` prefixed `test-` and delete it in teardown): (a) start-then-finish produces exactly one row with both timestamps and the exit code; (b) running the identical finish call twice still leaves one row (idempotent); (c) exit code of the CLI itself is 0 on success.
- [ ] Run `HANSARD_PG_DSN=… uv run pytest tests/extract/test_status_doctor.py -q` → FAIL (table/command missing). Apply 006 to the test-target DB, implement `log-stage` in `src/hansard/cli/main.py` (follow the `verify` command's `open_db()` pattern) → PASS.
- [ ] Commit `feat(ops): refresh_runs ledger + hansard log-stage`.

### Task 2: `hansard status`

**Files:**
- Create: `src/hansard/status.py`, `tests/unit/test_status_render.py`
- Modify: `src/hansard/cli/main.py`, `tests/extract/test_status_doctor.py`

**Interfaces:**
- `collect_status(conn) -> dict` — one dict with four keys, in layer order: `record` (coverage_start/end, speech_count, max_fetched_at, extraction_log {done, pending, errored}), `derived` (chunk_backlog, speakers/roles/interjections row counts, summary_coverage_pct, stage_freshness from the ledger: for each of rebuild-speakers/mine-roles/mine-interjections/embed, last successful finished_at and whether it postdates the last successful extract), `refresh` (last run_id, its stages with exit codes and timestamps, or `None` when the ledger is empty), `storage` (tablespace audit rows: the CLAUDE.md shape query, verbatim).
- `render_status(report: dict) -> str` — pure; section per key; renders `None`s as explicit "no refresh recorded" / em dashes, never invented numbers (same rule as `web/app/corpus.py`'s `_EMPTY`).
- CLI: `hansard status [--json]`. DB unreachable → one-line message to stderr, exit 2.

- [ ] Write failing tests in `tests/unit/test_status_render.py` with hand-built report dicts: all four section headers present; empty-ledger dict renders "no refresh recorded"; a failed stage renders its exit code; `json.dumps(report)` round-trips (dates already stringified by `collect_status` — assert the renderer never calls `.isoformat()`).
- [ ] Write failing DB tests in `tests/extract/test_status_doctor.py`: `collect_status` on the live DB returns a coverage window matching `SELECT min(date), max(date) FROM speeches`; `chunk_backlog` matches the `NOT EXISTS` count the refresh script's embed stage uses.
- [ ] Run both → FAIL. Implement → PASS.
- [ ] Commit `feat(ops): hansard status — whole-system state in one call`.

### Task 3: `hansard doctor`

**Files:**
- Create: `src/hansard/doctor.py`, `tests/unit/test_doctor_render.py`
- Modify: `src/hansard/cli/main.py`, `tests/extract/test_status_doctor.py`

**Interfaces:**
- `CHECKS: list[Check]` where `Check` = (name, description, fn(conn) -> CheckResult); `CheckResult` = (status: "pass"|"fail"|"skipped", detail: str). The six checks and their exact predicates, from spec D2:
  - `speaker-join`: `SELECT count(*) FROM speeches s LEFT JOIN speakers sp ON sp.name = s.speaker_key WHERE sp.name IS NULL AND s.speaker_key <> ''` = 0.
  - `dash-parse`: `SELECT count(*) FROM speakers WHERE electorate ~ '[–—-]'` = 0.
  - `interjection-attribution`: per-house unattributed share (the CLAUDE.md rollout query); **fail iff** Council share − Assembly share > 0.25 AND Council total ≥ 500 (constant `COUNCIL_GAP_MAX = 0.25` with a comment: anonymous "Members interjecting" rows make both shares nonzero legitimately; only a systematic gap between houses signals a resolution bug). `skipped` when either house has < 500 interjections.
  - `tablespace`: the CLAUDE.md shape query returns exactly one row and its `loc` = `nvme`.
  - `chunk-integrity`: `SELECT count(*) FROM chunks c LEFT JOIN speeches s ON s.id = c.speech_id WHERE s.id IS NULL` = 0.
  - `derived-freshness`: latest successful (`exit_code = 0`) `rebuild-speakers` `finished_at` ≥ latest successful `extract` `finished_at`; `skipped` when the ledger has neither.
- `run_checks(conn) -> dict`, `render_doctor(report) -> str` (pure). CLI: `hansard doctor [--json]`; exit 0 all pass/skipped, 1 any fail, 2 could-not-check (DB unreachable).

- [ ] Write failing tests in `tests/unit/test_doctor_render.py` with hand-built reports: a fail renders the check name + detail; all-pass renders every check name; skipped is neither pass nor fail in the summary counts; exit-code mapping function returns 1 iff any fail.
- [ ] Write failing DB tests in `tests/extract/test_status_doctor.py`: `run_checks` executes all six against the live DB without raising; `speaker-join` and `chunk-integrity` pass on production data (they are true today — if this test fails, that is a real finding, stop and report it, per superpowers:systematic-debugging).
- [ ] Run both → FAIL. Implement → PASS.
- [ ] Commit `feat(ops): hansard doctor — data invariants as executable checks`.

### Task 4: the refresh script writes the ledger

**Files:**
- Modify: `scripts/refresh_corpus.sh`

Changes, and nothing else (spec: no ordering/fatality changes):
- `RUN_ID="$(date -Is)"` once at the top.
- A `ledger()` shell function wrapping `"$BIN/hansard" log-stage "$RUN_ID" "$1" …`; **every call suffixed `|| log "ledger write failed (ignored)"`** — the ledger must never break the refresh (same discipline as the Slack webhook).
- `run_stage` and each non-fatal block call `ledger <stage>` at start and at finish with the exit code. The final "corpus now current to" block logs a synthetic `report` stage so a green run is a complete ledger row set.
- `notify_failure` message gains the `run_id` so a Slack alert correlates to ledger rows.

- [ ] `bash -n scripts/refresh_corpus.sh` clean; run the script once on totoro (or with `HANSARD_REPO`/`HANSARD_PG_DSN` pointed at a dev checkout + tunnel) and verify `SELECT stage, exit_code FROM refresh_runs WHERE run_id = '<that run>'` shows every stage with exit 0.
- [ ] Verify the never-breaks rule: `HANSARD_PG_DSN=host=nowhere … hansard log-stage` fails, but a stage wrapped by `ledger` still runs (temporarily point the DSN wrong for one manual `ledger` call, confirm the `|| log` path).
- [ ] Commit `feat(ops): refresh script records every stage in refresh_runs`.

### Task 5: web surfaces — `/health`, coverage cadence, `/llms.txt` recipes

**Files:**
- Create: `tests/web/test_health.py`
- Modify: `web/app/queries.py`, `web/app/main.py`, `web/app/mcp_server.py`, `tests/web/test_machine_formats.py`

**Interfaces:**
- `queries.last_refresh(conn) -> dict | None` — newest `run_id`'s rows folded to `{run_id, finished_at, failed_stages: [...]}`; `None` on an empty ledger. `queries.chunk_backlog(conn) -> int`.
- `/health` (in `web/app/main.py`) adds `corpus_current_to`, `last_refresh`, `chunk_backlog`; keeps `{status, db}`; **must not 500** when the ledger table is empty or absent (pre-006 DB: catch and return `last_refresh: null`).
- `corpus_coverage` (in `web/app/mcp_server.py`) and `llms_txt` (in `web/app/main.py`) gain the cadence paragraph (spec D5: nightly refresh, ~3-week proof-revision window, last refresh timestamp from `last_refresh`, omitted gracefully when `None`).
- `llms_txt` gains the Recipes section (spec D6): six one-line recipes for use cases 1, 2, 3, 4, 7, 12 of the 2026-08-18 spec.

- [ ] Write failing tests: `tests/web/test_health.py` — payload has the three new keys; `last_refresh` is `null` after `DELETE FROM refresh_runs` in the test transaction; response is 200 either way. Extend `tests/web/test_machine_formats.py` — `/llms.txt` contains "Recipes" and "nightly"; `corpus_coverage` output (via the existing in-process MCP client in `tests/web/test_mcp.py` fixtures) mentions proof revision.
- [ ] Run → FAIL. Implement → PASS. Full suite: `uv run pytest tests/unit tests/web tests/extract -q` clean.
- [ ] Commit `feat(ai): freshness + recipes on the self-description surfaces`.

### Task 6: lore migration in CLAUDE.md

**Files:**
- Modify: `CLAUDE.md`

Only after Tasks 2–3 are deployed on totoro (the pointers must not lie):

- [ ] Add the five-layer tower (spec, "The system, stated once") as a short orientation section near the top, linking to the spec.
- [ ] Replace the inline tablespace-audit SQL in "Storage" and the two verification queries in members-pages rollout step 8 with: "run `hansard doctor` — checks `tablespace` / `dash-parse` / `interjection-attribution`" (the SQL's one home is now `src/hansard/doctor.py`). Keep every surrounding *why* paragraph — only the pasted SQL moves.
- [ ] Add `hansard status` / `hansard doctor` rows to the pipeline-stage table's neighbourhood and mention `status --json` in the corpus-refresh section ("check this before journalctl").
- [ ] Commit `docs: CLAUDE.md points at executable checks; adds the layer tower`.

## Rollout (totoro, after Batch 5)

1. `git pull --ff-only`; apply 006 as postgres: `sudo -n -u postgres psql -p 5433 -d hansard -f web/db/migrations/006_refresh_runs.sql`.
2. Tablespace shape audit (one row, `nvme`) — 006 creates a table, so this is mandatory per the storage rules.
3. `hansard status --json | jq .` and `hansard doctor` by hand; doctor exit 0 expected (a nonzero here is a real pre-existing finding — investigate before proceeding).
4. Restart the web service; `curl -s https://hansard.realmindsai.com.au/health | jq .` shows the new keys; `/llms.txt` shows Recipes.
5. Next morning: confirm the 04:00 refresh populated `refresh_runs` for every stage, then execute Task 6.

## Readiness Gates

| Gate | Result |
|------|--------|
| **Context** | Written against: spec 2026-09-01-agent-native-system-design.md; `src/hansard/cli/main.py` (verify command's `open_db()` pattern, confirmed present), `web/db/migrations/001` (postgres ownership + extraction_log columns, read), `web/app/corpus.py` (stats fields, read), `web/app/mcp_server.py` (read in full), `scripts/refresh_corpus.sh` (read in full), test conventions from `tests/extract/test_store.py` skip rule and `tests/web/conftest.py` no-mock rule. **Pass.** |
| **Assumptions** | (1) `open_db()` importable in `cli/main.py` — verified at `src/hansard/cli/main.py:113`. (2) Migration numbering: 005 is the latest — verified by listing `web/db/migrations/`. (3) `hansard_svc` can be GRANTed by postgres — same pattern as prior migrations. (4) `tests/web` runs against a DB that may predate 006 — handled: `/health` tolerates a missing table. **Pass.** |
| **Edge cases** | Empty ledger (status render test, health test); DB unreachable (exit-2 behaviour, both CLIs); run-it-twice (log-stage idempotency test); doctor on sparse data (`skipped` status + test); ledger write failure mid-refresh (Task 4 `\|\| log` check); pre-006 DB under `/health` (test). **Pass.** |
| **Clarity** | The one judgement call — the interjection-attribution threshold — is pinned to concrete numbers (gap > 0.25, min 500 rows) with its rationale in the task. Exit-code semantics stated once in Global Constraints. **Pass.** |
| **Soundness** | Batches 1→{2,3,4,5}→6 produce exactly the spec's D1–D7; D7 is Task 6 and gated on deployment so pointers never precede the commands. **Pass.** |
| **Testing** | Every task names concrete cases; pure renderers in `tests/unit`, DB behaviour in `tests/extract`/`tests/web` per house convention. **Pass.** |
| **Success criteria** | `hansard status --json \| jq .` one-call answer on totoro; `hansard doctor` exit 0; `curl /health` shows `last_refresh`; morning-after ledger complete (Rollout 5). All observable commands. **Pass.** |
| **Batch order** | Every cell a real path; dependency walk closed (only Batch 1 is a prerequisite; 2–5 independent; 6 last). **Pass.** |
