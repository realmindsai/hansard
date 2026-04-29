# CLAUDE.md

Project-specific notes for Claude Code working in this repo. User-global rules live in `~/.claude/CLAUDE.md`.

## What this is

Pipeline that turns Victorian Parliament Hansard speeches into a searchable corpus, sourced directly from the canonical Vic Parliament Hansard search API.

```
scrape PDFs (bash, archival)        →  hansard_pdfs/*.pdf
extract speeches (Python, primary)  →  Postgres speeches/speakers
embed chunks                        →  Postgres chunks (vector(1024) HNSW + tsvector GIN)
web UI (FastAPI)                    →  hansard.realmindsai.com.au
```

The PDF scraper still runs weekly as an archival mirror, but the speech corpus is built directly from the search API rather than re-derived from PDFs through OCR + classification. The earlier docling+parser+classifier path was retired in 2026-04 after the LLM continuation classifier was found to have a polarity bug contaminating ~96% of historical decisions.

Production runs on **totoro** (`/tank/code/hansard/`). Local dev on dewlap4 stays in sync via `git pull` on totoro after pushing here.

## Pipeline stages — current state

| Stage | Code | Output | Status |
|---|---|---|---|
| 1. Scrape PDFs | `download_hansard/` (bash, idempotent) | `hansard_pdfs/*.pdf` | Working. Weekly cron Sun 02:00 on totoro. Reference archive only — does not feed the speech corpus. |
| 2. API extract | `src/hansard/extract/` + `hansard extract` CLI | `speeches`/`speakers` rows in Postgres `hansard` | Working. Phase 1 = 2018-present (~94k speeches across 354 sitting days). Cache under `/tank/code/hansard/hansard_cache/`. |
| 3. Embeddings | `web/db/embed.py` | `chunks` rows + 1024-dim BGE embeddings | Working. Run after each extraction batch. ~156k chunks for the Phase 1 corpus. |
| 4. Web | `web/app/` + `web/hansard.service` | FastAPI on totoro:8200 (proxied to `hansard.realmindsai.com.au`) | Working. Reads Postgres `speeches`/`chunks`/`speakers`. |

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
uv run pytest tests/extract/        # ~45 tests: extract package
uv run pytest tests/web/            # web app tests (need live DB)
```

### Running extract tests off-box

`tests/extract/test_store.py` and the integration tests hit Postgres on totoro `:5433`. That port is intentionally localhost-only — direct `host=totoro port=5433 ...` from dewlap4 fails with "no route to host". Use an SSH tunnel:

```bash
ssh -f -N -L 15433:localhost:5433 totoro
HANSARD_PG_DSN="host=localhost port=15433 dbname=hansard user=hansard_svc password=hansard_dev" \
  uv run pytest tests/extract/
pkill -f "ssh -f -N -L 15433"
```

Tests skip silently if `HANSARD_PG_DSN` is unset.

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
