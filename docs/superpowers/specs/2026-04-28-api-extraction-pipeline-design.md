# API Extraction Pipeline — Design

**Date:** 2026-04-28
**Status:** Draft, pending review
**Codebase:** `/Users/dewoller/code/personal/hansard/` (local), `/tank/code/hansard/` (totoro production)
**Live web UI:** `https://hansard.realmindsai.com.au` (served by `web/app/main.py` on totoro port 8200, Postgres-backed)

---

## Overview

Replace the docling+parser+classifier pipeline with direct extraction from the Vic Parliament Hansard search API at `https://hansard.parliament.vic.gov.au/`. The API exposes per-speech-turn enumeration with full canonical metadata and full speech text on detail pages — making it a strictly better source than re-deriving the same data from PDFs through an unreliable LLM-based classifier.

**Why now:** an audit of the existing 53-file Postgres corpus (212k speeches) revealed that the speech-continuation classifier (`src/hansard/llm/decision_engine.py` + `qwen3:14b`) has a polarity-flip bug — the model's prose reasoning correctly identifies section headers but its YES/NO answer is inverted. Roughly 96% of historical decisions are stored as "continuation" when they should be "section break", silently merging headers and procedural events into trailing speech text. The corpus is contaminated; the classifier is unsalvageable; the API is canonical.

This spec covers Phase 1 (the most recent 10 years). Earlier years and pre-1991 PDFs are deferred to follow-up specs.

---

## Scope

### In Phase 1
- Date range: **2016-01-01 to today** (~150k speech turns, ~2,500 sitting days probed).
- Wipe the 53 contaminated files from `speeches`/`chunks`/`speakers`, re-extract those dates fresh from the API.
- Populate `speeches`/`speakers` with **all** API-derivable fields (party, electorate, time-of-day, activity type, debate title, external URL, PDF URL, raw HTML path, etc.). New schema columns added now, not later — this work is one-shot, no second pass.
- Cache every HTTP response on disk; never re-fetch.
- Backfill `chunks` + embeddings via existing `web/db/embed.py`.
- Delete the obsolete docling/parser/classifier branches of the codebase.

### Out of scope (Phase 2 specs)
- 1991–2015 backfill (~350k more speeches; same code path, longer scrape).
- Pre-1991 PDFs (would require keeping docling alive).
- Steady-state cron orchestration (extract since today-14d weekly).
- Proof→Final refresh semantics.
- Parsing inline interjections out of body text into a separate `interjections` table (kept inline as canonical).
- Web UI changes — separate spec already exists (`2026-04-25-hansard-v2-redesign-design.md`).

---

## Architecture

### Pipeline shape

```
For each calendar day in [2016-01-01, today]:
  1. enumerate(date)
       Paginated empty-phrase search scoped to year/month/day.
       Each page cached on disk under enum/<date>_pNN.html.
       Returns ordered list of SpeechRef (api_uuid, doc_index, summary metadata).
       "No results" → mark as non-sitting day in extraction_log, skip.

  2. For each ref in the day's list:
       fetch detail page /isysquery/<uuid>/<n>/doc/
       Cache under detail/<date>/<NNN>.html.
       Parse → SpeechDetail (full body text + speaker_formal + electorate + time_of_day).

  3. UPSERT into speeches (key: (date, sequence_id) where source_method='api').

  4. End of day: mark sitting_date completed in extraction_log.

After all days complete:
  5. (Speakers rebuild + embeddings happen in the migration sequence — see Phase 1c step 10 and Phase 1b step 7. The orchestrator itself does not touch speakers or chunks.)
```

### Cache layout

```
$HANSARD_CACHE_DIR/                  # configurable; default /tank/hansard_cache/
  enum/2024-08-14_p01.html           # search-result page 1 for that day
  enum/2024-08-14_p02.html           # ... and so on for additional pages
  detail/2024-08-14/001.html         # 1st speech in the day's enumeration
  detail/2024-08-14/002.html         # 2nd speech, etc.
```

Date+position-based naming, not URL-hash. The cache is human-inspectable and selectively invalidatable (`rm -rf detail/2024-08-14/`). It survives the API's session-scoped UUID rotation: re-issuing the search returns a fresh UUID, but our cached HTML files don't depend on it. Atomic writes (write-tmp + rename) so crashes never leave partial files.

### Module structure

```
src/hansard/extract/
  __init__.py
  client.py        — httpx client + on-disk cache + token-bucket rate limiter
  parser.py        — selectolax: parse_enum_page, parse_detail_page
  models.py        — @dataclass SpeechRef, SpeechDetail
  store.py         — psycopg2 UPSERTs, extraction_log management, speakers refresh
  orchestrator.py  — day-by-day loop with resume from extraction_log

src/hansard/cli/
  __init__.py
  main.py          — Click CLI: `hansard extract`, `hansard reset-day`, `hansard verify`
```

The new `src/hansard/cli/main.py` replaces the deleted SQLite-era CLI. The package name `hansard` is unchanged so the existing `[project.scripts]` entrypoint in `pyproject.toml` (`hansard = "hansard.cli.main:cli"`) continues to work.

---

## Data Model

### Schema additions

```sql
ALTER TABLE speeches
    ADD COLUMN api_uuid           TEXT,
    ADD COLUMN api_doc_index      INTEGER,
    ADD COLUMN speaker_formal     TEXT,           -- "David DAVIS"
    ADD COLUMN speaker_party      TEXT,           -- "LIB"
    ADD COLUMN speaker_electorate TEXT,           -- "Southern Metropolitan"
    ADD COLUMN house              TEXT,           -- "Legislative Council" / "Legislative Assembly"
    ADD COLUMN time_of_day        TEXT,           -- "17:17", parsed from speaker prefix in body
    ADD COLUMN activity_type      TEXT,           -- "Budget papers 2024–25"
    ADD COLUMN debate_title       TEXT,           -- "DEPARTMENT OF TREASURY AND FINANCE"
    ADD COLUMN external_url       TEXT,           -- canonical isysquery URL
    ADD COLUMN pdf_url            TEXT,           -- daily-PDF download link
    ADD COLUMN raw_html_path      TEXT,           -- relative path under HANSARD_CACHE_DIR
    ADD COLUMN fetched_at         TIMESTAMPTZ;

-- legacy data marker; backfilled in migration step before default applied
ALTER TABLE speeches ADD COLUMN source_method TEXT;
UPDATE speeches SET source_method = 'sqlite_migration_legacy' WHERE source_method IS NULL;
ALTER TABLE speeches ALTER COLUMN source_method SET DEFAULT 'api';

-- stable identity for idempotent upsert
CREATE UNIQUE INDEX uq_speeches_date_position
    ON speeches (date, sequence_id) WHERE source_method = 'api';

ALTER TABLE speakers
    ADD COLUMN formal_name TEXT,
    ADD COLUMN party       TEXT,
    ADD COLUMN electorate  TEXT,
    ADD COLUMN houses      TEXT[];                -- members can serve in both chambers over time

CREATE TABLE extraction_log (
    sitting_date     DATE PRIMARY KEY,
    enumerated_at    TIMESTAMPTZ,
    pages_total      INTEGER,
    speech_count     INTEGER,
    detail_fetched   INTEGER,
    completed        BOOLEAN DEFAULT FALSE,
    last_error       TEXT,
    last_attempt_at  TIMESTAMPTZ,
    attempt_count    INTEGER DEFAULT 0    -- distinguishes transient from stuck days
);
```

The existing `speeches` columns `text`, `speaker`, `date`, `section_header`, `filename` are reused. `section_header` ≈ `debate_title` (kept for compatibility); `filename` becomes the relative cache path. `page_no`, `external_page` stay nullable for API-sourced rows.

**FK confirmed:** the existing `chunks.speech_id` FK already declares `ON DELETE CASCADE` (per `web/db/schema.sql`), so the legacy-purge in step 9 of the migration sequence cleanly cascades chunk deletes. No additional ALTER needed.

### Stable identity

Upserts key on `(date, sequence_id) WHERE source_method='api'`. `sequence_id` is the position in the day's enumeration, 1-indexed. This is stable as long as the API enumerates speeches in deterministic order — believed to be true based on the default sort, but a Proof→Final flip on a date *could* shift it. Mitigation: log a warning when re-extracting a completed day with a different speech count; fail loudly rather than silently. Full proof→final refresh semantics deferred to Phase 2.

---

## Extraction Internals

### HTTP client (`extract/client.py`)

```python
class HansardClient:
    def __init__(self, cache_dir, sleep_s=1.0, timeout_s=30, max_retries=3,
                 user_agent="hansard-extract/1.0 (dewoller@gmail.com)"):
        ...

    def get_cached(self, cache_key: str, params: dict) -> str:
        """Return HTML from disk if present, else fetch + cache + sleep."""
```

- `cache_key` is a caller-supplied relative path (`enum/2024-08-14_p01.html`, `detail/2024-08-14/001.html`).
- Token-bucket rate limiter shared across worker threads, default 5 req/s sustained.
- Cache hits don't consume tokens or sleep — only live requests do.
- Retries: 3× exponential backoff (1s, 2s, 4s) on network errors and 5xx.
- HTTP 429 → halve worker count for the rest of the run, log a warning.
- HTTP 4xx (other) → log, raise; orchestrator decides whether to fail the day.

### Parsers (`extract/parser.py`)

```python
@dataclass
class SpeechRef:
    api_uuid: str          # from /isysquery/<uuid>/<n>/doc/ href
    api_doc_index: int     # the <n>
    sequence_id: int       # 1-indexed running counter across all enum pages of the day; assigned by orchestrator, not parser
    house: str
    speaker_name: str
    speaker_party: str
    activity_type: str
    debate_title: str
    pdf_url: str
    sitting_date: date

@dataclass
class SpeechDetail:
    body_text: str         # full canonical text, search-highlight markup stripped
    speaker_formal: str    # "David DAVIS"
    speaker_electorate: str
    time_of_day: str
```

- `parse_enum_page(html, sitting_date) -> list[SpeechRef]` — selectolax CSS over `table#searchresultstable`. Each result block contains `span.result-member`, `span.activity`, `div#titlestyle a`, the chamber via icon-class colour, and the PDF link.
- `parse_detail_page(html, ref) -> SpeechDetail` — selectolax over `div.speech-content`. The probe showed two such nodes; the second contains the body text. Regex over `^([A-Z][A-Z]+)\s+([A-Z][A-Za-z]+)\s+\(([^)]+)\)\s+\((\d{1,2}:\d{2})\):` for the speaker prefix.
- Pure functions over HTML strings; trivially unit-testable from cached fixtures.

### Pagination

Set `IW_BATCHSIZE=100` to fit typical sitting days (≤300 speeches) into 3 pages. The exact pagination URL pattern (session-uuid path vs. query parameter) is not yet confirmed. **Build-time probe**: hit page 2 of a known busy day, document the URL pattern, then implement. The cache layout supports any number of pages.

If `IW_BATCHSIZE=100` is rejected by the server, fall back to default 10 with proportionally more pagination.

### Concurrency

```
day-by-day loop      (sequential — keeps per-day state simple)
  enumerate pages    (sequential — typically 1–3 pages)
  detail fetches     (5 worker threads, pulling from per-day queue)
```

5 workers × shared rate-limiter at 5 req/s = ~5 req/s sustained net rate. One sitting day's detail fetches (100–300 requests) finishes in 20–60 s. ~2,500 sitting days × ~40 s ≈ **3 hours** for full extraction once enumeration is done.

### Failure & resume

- **Day-level atomicity**: if any detail fetch fails after retries, leave `extraction_log.completed=false`, record `last_error`, increment `attempt_count`, move on. Re-runs pick it up.
- **Per-speech parse failures**: log + skip the speech, continue. Day completes only if the per-day parse-success ratio is ≥ `HANSARD_MIN_PARSE_RATE` (env var, default `0.8`). A wholesale parser breakage (e.g., site redesign) fails the day loudly.
- **Speech UPSERTs are idempotent** on `(date, sequence_id)`. Re-running over a completed day is a no-op (cache hits + UPSERT no-ops).
- The `--dry-run-no-write` flag (CLI-level, intercepted before the orchestrator's `store.upsert` call) lets the smoke E2E exercise the full enumeration + detail-parse path without touching Postgres.

### Politeness

- Fixed 1.0 s sleep between live requests; cache hits skip it.
- 5 req/s cap is conservative — `download_hansard/sync.sh` already operates at higher rates without issues.
- All cache writes atomic.
- Honour `Retry-After` if ever sent.

---

## Migration Sequence

### Phase 1a — Build & validate

1. **Pre-flight checks**:
   - Disk space: `df -h $HANSARD_CACHE_DIR` shows ≥ 50 GB free (38 GB estimated cache + headroom).
   - FK confirmed: `\d chunks` in psql shows `"chunks_speech_id_fkey" FOREIGN KEY (speech_id) REFERENCES speeches(id) ON DELETE CASCADE`.
   - **Schema migration**: run the additive `ALTER TABLE`s above. Order matters: mark legacy rows *before* setting the `source_method` default.
2. **Backup**: `pg_dump --table=speeches --table=speakers --table=chunks --file=backup_pre_extract_2026-04-28.sql` on totoro. Insurance for the wipe in step 9.
3. **Build** `src/hansard/extract/` + new `src/hansard/cli/main.py`.
4. **Unit + integration tests pass.**
5. **Smoke E2E**: `hansard extract --since 2024-08-14 --end 2024-08-14 --dry-run-no-write` on totoro. Expect ~309 refs enumerated, all detail pages fetched and parsed. Run again without `--dry-run-no-write` against a scratch table; verify row count and 5 random speeches by hand.

### Phase 1b — Production extraction

6. `hansard extract --since 2016-01-01 --end today` on totoro inside tmux. ~3–4 hours wall-clock.
7. `python web/db/embed.py` to populate `chunks` for new speeches.
8. **Spot-check via web UI**: load 5 random sitting days, confirm speakers and text render.

### Phase 1c — Cleanup

9. `DELETE FROM speeches WHERE source_method='sqlite_migration_legacy';` — chunks cascade-delete via existing FK.
10. `TRUNCATE speakers; INSERT INTO speakers SELECT ... FROM speeches GROUP BY ...;` — rebuild from canonical data.
11. **Delete obsolete code** in one commit:
    - `src/hansard/parsers/`, `src/hansard/llm/`, `src/hansard/storage/`, `src/hansard/core/`
    - `src/hansard/web/` (dead SQLite web app)
    - `src/hansard/cli/{batch_processor,analyzers,commands}.py` (old contents)
    - `web/db/migrate.py`
    - `deploy/hansard.service`, `deploy/hansard.env` (stale: never installed on totoro; the live unit is `web/hansard.service`)
    - `parliament_hansard.db` on totoro and locally
    - `hansard2db.py`, `run_hansard2db.py`, `download_pdfs.sh` at repo root
12. Update `CLAUDE.md` to reflect the new architecture.

---

## Testing

Per the project rule "every project must have unit, integration, and e2e tests."

### Unit (`tests/extract/`)

- `test_parser_enum_page.py` — pin 3 cached enum HTML fixtures (busy day, quiet day, "No results" day); assert speech-ref count and field values.
- `test_parser_detail_page.py` — pin 5 cached detail HTML fixtures spanning Council/Assembly, with/without time-of-day, with/without electorate; assert extracted fields.
- `test_client_cache.py` — disk hit, disk miss (mocked transport), retry-with-backoff, rate-limiter token bucket, atomic-write behaviour under simulated crash.

### Integration (`tests/extract/integration/`)

Reuse the fixture-HTTP-server pattern from `tests/download_hansard/`.

- `test_orchestrator_full_day.py` — 3 fake sitting days served from fixture HTTP; orchestrator runs end-to-end; assert `speeches` populated, `extraction_log` marked complete, `speakers` aggregated correctly.
- `test_orchestrator_resume.py` — kill mid-day, restart, verify no re-fetches and table consistency.
- `test_orchestrator_cache_invalidate.py` — delete a day's cache files, re-run, verify re-fetch.

### E2E (`tests/e2e/test_extract_live.py`)

Real extraction against `2024-08-14` (the day used for probing — ground truth: David Davis exists in the day's speeches; one speech body contains "transitioning from coal to gas"). Guarded by `pytest -m e2e` (env var `HANSARD_E2E=1`); not part of the default `pytest` run.

---

## Verification Gates

| After step | Check |
|------------|-------|
| 5 (smoke E2E) | One day extracts cleanly; sample speeches inspectable. |
| 6 (production extract) | `extraction_log` shows expected sitting-day count; sanity-compare to count of distinct PDF dates in `download_hansard/hansard_pdfs/` for the period. |
| 7 (embeddings) | `chunks` row count is roughly 5–15× `speeches` count (sanity for chunking). |
| 8 (UI spot check) | Web UI renders 5 random sitting days without errors. |
| 9 (legacy purge) | `SELECT count(*) FROM speeches WHERE source_method != 'api'` returns 0. |
| 10 (speakers rebuild) | Speakers count plausible (~200–400 distinct members for 10 years). |

---

## Rollback

- Phase 1a + 1b are additive only. If extraction produces bad data: `DELETE FROM speeches WHERE source_method='api';` — the SQLite-derived corpus is intact (step 9 hasn't run).
- After step 9, rollback = restore from `backup_pre_extract_2026-04-28.sql` (single `psql < backup.sql`).
- Code deletion (step 11) is reversible via `git revert` until pushed; afterward, `git revert <commit>` still works.

---

## Open Build-Time Decisions

These are deliberate spec gaps to be resolved by short probes during implementation rather than guessed at now:

1. **Pagination URL pattern** for `IW_BATCHSIZE=100` (or fallback to 10): determine by hitting page 2 of a known-busy sitting day and documenting the actual URL.
2. **Maximum tolerated `IW_BATCHSIZE`**: confirmed working at 10 in probes; 100 is aspirational. Probe to verify.
3. **Empty-phrase search semantics**: probe showed `IW_FIELD_ADVANCE_PHRASE=` returns "all results"; if that's unreliable, use `IW_FIELD_ADVANCE_AND=the` (309 vs 302 in probes — close enough).

---

## Risks & Mitigations

| Risk | Mitigation |
|------|------------|
| API rate-limits or blocks the scraper | 5 req/s cap; honour `Retry-After`; halve workers on 429; identify in User-Agent. |
| Site HTML structure changes mid-extraction | Per-speech parse failures logged + skipped; ≥80% per-day success threshold catches systemic breakage. |
| Proof→Final flip changes a day's enumeration order | `(date, sequence_id)` upsert: speech count change on re-extract logs a warning; deferred to Phase 2 for full handling. |
| API returns incomplete results for some queries | E2E test against known day catches this; spot-check web UI catches it; cross-reference against PDF count for sanity. |
| Cache disk fills up | At ~250KB per HTML, 2,500 enum pages + 150k detail pages ≈ 38 GB. Worth confirming `/tank/hansard_cache/` has space. |
| Wipe step 9 destroys data we still need | Backup in step 2; rollback documented. |

---

## What This Spec Does Not Cover

- Web UI changes — see `2026-04-25-hansard-v2-redesign-design.md`.
- PDF scraper (`download_hansard/`) — kept as-is for historical-reference purposes; no longer feeds the parsing pipeline.
- Steady-state weekly cron orchestration — Phase 2 spec.
- 1991–2015 backfill — Phase 2 spec, identical code path with wider date range.
- Pre-1991 PDFs — would require keeping docling alive; not currently planned.
