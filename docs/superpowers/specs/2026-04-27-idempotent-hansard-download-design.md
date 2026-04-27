# Idempotent Hansard Download Pipeline

**Date:** 2026-04-27
**Status:** Draft — awaiting review
**Scope:** `download_hansard/` — Victorian Parliament Hansard scraper
**Runs on:** totoro (server-side; raw data lives there)

---

## Overview

Make the existing three-stage Hansard scraper safe to re-run any time. Today the pipeline is a one-shot: `a.sh` is hardcoded to a stale `TOTAL_ITEMS=4167`, the wget script in `download_pdfs.sh` always re-downloads every PDF in the URL list, and there is no integrity verification anywhere. A weekly cron run, or a manual catch-up, currently means full re-fetch or silent staleness.

The goal is a single command — `./sync.sh` — that can be run on any cadence (cron weekly, by hand whenever) and:

1. Discovers the API's true current page count dynamically.
2. Refetches only missing or invalid JSON listing pages, plus the most-recent 20 pages every run (to catch Proof → Final status flips).
3. Downloads only PDFs that are missing or fail integrity checks.
4. Exits cleanly with a "nothing new" log on a no-op run; performs the minimum work otherwise.

State is the filesystem. No manifest file, no SQLite, no external state store. A file present on disk and passing its integrity check is the definition of "downloaded".

---

## Constraints (decided during brainstorming)

| # | Decision |
|---|---|
| 1 | Scope is the full pipeline end-to-end (JSON listings + URL extraction + PDFs). |
| 2 | Runs on totoro. State is whatever is on totoro's filesystem. |
| 3 | Must support both manual invocation and a scheduled cron — `flock` makes both safe to interleave. |
| 4 | "Already downloaded" = file exists, non-zero size, content sanity check (`%PDF-` for PDFs, `jq empty` for JSON). |
| 5 | Stale-content handling: refetch the tail-20 most recent pages every run; `--full` flag forces a full refetch. |
| 6 | Implementation stays in bash — surgical edits, no rewrite. Three existing scripts modified in place; one new orchestrator and one new shared helper added. |

---

## Architecture

```
download_hansard/
├── sync.sh                 # NEW — orchestrator + flock + cron entry-point
├── fetch_listings.sh       # was a.sh — paginates the search API into JSON
├── extract_pdf_urls.sh     # was j.sh — JSON pages → pdf_urls.txt
├── download_pdfs.sh        # was w.sh, replaces auto-generated wget version
└── integrity_checks.sh     # NEW — sourced helper: is_valid_json, is_valid_pdf
```

**Renames:**
- `a.sh` → `fetch_listings.sh`
- `j.sh` → `extract_pdf_urls.sh`
- `w.sh` → `download_pdfs.sh`
- The pre-existing auto-generated `download_pdfs.sh` (a wget-based duplicate emitted by `j.sh`) is deleted; the keeper at this name is the aria2c-based one.

**Single entry point:** `./sync.sh [--full]`. Cron calls plain `./sync.sh` weekly. Manual catch-up uses `./sync.sh` or `./sync.sh --full`.

---

## Components

### `sync.sh` (new, ~40 lines)

- Parses `--full`; exports `HANSARD_FULL_REFETCH=1` for downstream scripts when set.
- Acquires `flock -n /tmp/hansard_sync.lock` around the whole body. Second invocation while one is running logs "another sync running" and exits 0 (cron-friendly).
- Sources `integrity_checks.sh` and re-exports the helper functions for sub-scripts.
- Runs in order: `fetch_listings.sh` → `extract_pdf_urls.sh` → `download_pdfs.sh`. Each non-zero exit aborts the run.
- Emits a final summary line: `pages_fetched=N pages_skipped=K pdfs_downloaded=M pdfs_skipped=L elapsed=Ts`.
- Sanity assertion: if `wc -l < pdf_urls.txt` drops below 90% of the previous value (stored as `pdf_urls.txt.prev_count` after each successful run), abort and require `--allow-shrink`. Catches API schema drift that would otherwise silently produce an empty URL list.

### `fetch_listings.sh` (modified)

- **Dynamic total discovery.** First request is `?page=1&pageSize=10`; the response's total-count field (`.result.totalCount` per current API shape — verified during implementation) computes `TOTAL_PAGES`. Hardcoded `TOTAL_ITEMS=4167` removed.
- **Skip-if-valid.** For each page, if `hansard_pages/page_NNNN.json` exists and `is_valid_json` returns 0, skip. Otherwise fetch.
- **Tail refetch.** Unconditionally refetches the highest-numbered 20 pages even if valid (catches Proof → Final and other in-place updates). When `HANSARD_FULL_REFETCH=1`, the unconditional set widens to all pages.
- **Atomic write.** Writes to `page_NNNN.json.tmp`, validates, then `mv` into place. A crashed run never leaves a half-written file passing existence-only checks.
- **Sleep preserved** — 2 seconds between requests (current behaviour).
- **Exit non-zero** if any page in the requested set is still missing/invalid after the loop. Stops `sync.sh` from running extraction over an incomplete listing.

### `extract_pdf_urls.sh` (modified)

- Idempotent by construction — pure transform from `hansard_pages/` to `pdf_urls.txt`.
- Validates each input with `is_valid_json`; logs and skips invalid files rather than aborting the pipeline (the broken JSON page will be re-fetched on the next stage-1 run anyway).
- **Atomic write** of `pdf_urls.txt` (`.tmp` + `mv`).
- The auto-generation block that emits the wget-style `download_pdfs.sh` is **deleted** — that path is now a permanent, hand-maintained file.

### `download_pdfs.sh` (modified, was `w.sh`)

- Reads `pdf_urls.txt`. Builds `aria2_input.txt` containing **only PDFs whose target file is missing or fails `is_valid_pdf`**.
- If `aria2_input.txt` is empty: log "no PDFs to fetch" and exit 0. The fast no-op path.
- Invokes `aria2c` with existing flags (`--max-concurrent-downloads=3`, `--max-download-limit=50000k`, `--max-tries=3`, `--retry-wait=5`, `--auto-file-renaming=false`, `--continue=true`).
- After aria2c returns, sweeps the just-touched files through `is_valid_pdf`. Any that still fail are deleted (so the next run re-fetches them) and logged.
- Exits 0 even if some PDFs failed — partial progress is real progress; the next run picks up the remainder.

### `integrity_checks.sh` (new, sourced)

- `is_valid_json <path>`: file exists, size > 0, `jq empty <path>` succeeds.
- `is_valid_pdf <path>`: file exists, size > 0, first 4 bytes are `%PDF`.
- That is the entire library. No PDF page-count parsing, no checksumming. Cheap enough to run over every file every run (~4000 files takes seconds).

---

## Data flow

```
                  ┌─────────────────────────────┐
                  │  Vic Parliament search API  │
                  └──────────────┬──────────────┘
                                 │ HTTP (curl, 2s sleep)
                                 ▼
sync.sh ──► fetch_listings.sh ──► hansard_pages/page_NNNN.json
   │              │                       │
   │ (flock)      │                       │ (read)
   │              ▼                       ▼
   │                          extract_pdf_urls.sh ──► pdf_urls.txt
   │                                                       │
   │                                                       │ (read, filter missing/invalid)
   │                                                       ▼
   └──────────────────────────────────────────► download_pdfs.sh
                                                          │
                                                          │ aria2c (3 concurrent)
                                                          ▼
                                                  hansard_pdfs/<file>.pdf
```

### State transitions per file

| File | Triggers fetch | Triggers re-fetch | Never refetched |
|---|---|---|---|
| `page_NNNN.json` (N in tail-20) | missing OR invalid | always (tail policy) | — |
| `page_NNNN.json` (older) | missing OR invalid | only with `--full` | otherwise |
| `pdf_urls.txt` | always rebuilt | every run | — |
| `*.pdf` | missing OR invalid | invalid → deleted, then refetched | once valid on disk |

### Convergence guarantee

If the API state is unchanged between runs, run N+1 makes zero PDF writes. The tail-20 JSON refetches produce content-equal files; the atomic `mv` is benign. If the API has new debates or Proof → Final flips, those propagate through tail refetch → URL extraction → PDF download in one run.

---

## Error handling

**Network/transient errors during JSON fetch.** curl non-zero or response failing `is_valid_json` → log, do NOT promote `.tmp`, do NOT touch the existing good file. Continue to next page. Pages still missing/invalid after the loop cause `fetch_listings.sh` to exit non-zero, aborting `sync.sh` before extraction (a stale `pdf_urls.txt` would mislead the next stage).

**Network/transient errors during PDF fetch.** aria2c handles its own retries (`--max-tries=3 --retry-wait=5`). Survivors are left as partial files that `--continue=true` resumes next run. The post-fetch `is_valid_pdf` sweep deletes anything corrupt; the standard "missing or invalid" path picks them up next run. `download_pdfs.sh` exits 0 even on partial failure — partial progress is real progress.

**API schema drift.** If `extract_pdf_urls.sh` produces a `pdf_urls.txt` with substantially fewer URLs than the previous run, `sync.sh`'s shrink-guard fires (90% threshold) and aborts. `--allow-shrink` is the intentional override after a confirmed real change.

**Lock contention.** `flock -n` → exit 0 with "another sync running". Cron treats as success; no spam.

**Disk full / write errors.** Atomic-write pattern (`.tmp` + `mv`) means a half-written file never appears as if complete. The script aborts with the underlying error.

**Corrupt files in place.** `is_valid_*` catches them on the next run. PDFs are deleted and re-fetched; JSON pages are re-fetched in place via the same atomic-write path.

---

## Testing

Tests live under `tests/download_hansard/` using `bats` (idiomatic shell test runner). Pristine output is mandatory — expected errors are captured and asserted on.

### Unit tests — `integrity_checks.sh`

| Function | Cases |
|---|---|
| `is_valid_json` | valid → 0; missing → 1; empty → 1; HTML-served-as-JSON → 1 |
| `is_valid_pdf` | valid `%PDF-` fixture → 0; missing → 1; empty → 1; HTML-served-as-PDF → 1; wrong magic bytes → 1 |

### Integration tests

A local Python `http.server` on a high port serves canned responses from `tests/fixtures/`. Each script is exercised in isolation:

- **`fetch_listings.sh`:** discovers correct total from fixture; skips existing valid pages; tail-refetches the last 20 even when valid; corrupted pages are re-fetched; aborts non-zero if any page can't be obtained after retry.
- **`extract_pdf_urls.sh`:** correct `pdf_urls.txt` produced from a `hansard_pages/` fixture set; skips invalid JSON inputs with a logged warning; `.tmp` files never linger.
- **`download_pdfs.sh`:** skips existing valid PDFs; deletes-and-refetches invalid ones; survives an HTTP-500 on a subset of URLs; no leftover `.tmp` artefacts.

### End-to-end tests

One bats test exercises `sync.sh` four times against the fixture server:

1. **Empty start.** Expected page count and PDF count produced from scratch.
2. **No-op re-run.** No fixture changes; assert zero new PDF writes (the idempotency assertion).
3. **API gains one new debate + one Proof → Final flip.** Assert exactly two new PDFs; no others touched.
4. **One existing PDF corrupted by hand.** Assert that one PDF re-downloaded; all others untouched.

A separate test asserts the `flock` behaviour: a long-running first invocation + a second invocation completes immediately with exit 0 and the "another sync running" log line.

---

## Deployment & operations

- **Cron (totoro):** weekly `./sync.sh >> /var/log/hansard_sync.log 2>&1`. Day/time TBD by user; suggested Sunday 02:00 local.
- **Manual catch-up:** `./sync.sh` from `download_hansard/` on totoro at any time.
- **Forced full refresh:** `./sync.sh --full` (refetches every JSON page, useful after suspected drift).
- **Schema-shrink override:** `./sync.sh --allow-shrink` after a verified API change reduces the URL count legitimately.
- **Logs:** stdout/stderr — caller is responsible for redirection. The script does not manage its own log files.

---

## Out of scope

- Migration of existing data (assume totoro already holds the historical scrape; the new system catches up from there).
- Anything past PDF download — `hansard2db.py` ingestion is a separate concern and unchanged.
- Other parliaments (this is Victoria-only, matching the current scraper).
- Notifications — failures are surfaced via cron mail / log inspection, not built-in alerting.
