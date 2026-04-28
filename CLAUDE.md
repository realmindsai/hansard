# CLAUDE.md

Project-specific notes for Claude Code working in this repo. User-global rules live in `~/.claude/CLAUDE.md`.

## What this is

Pipeline that turns Victorian Parliament Hansard PDFs into a searchable corpus.

```
scrape (bash)  →  PDF→JSON (docling)  →  JSON→DB (Python)  →  web UI (FastAPI)
```

Production runs on **totoro** (`/tank/code/hansard/`). Local dev on dewlap4 stays in sync via `git pull` on totoro after pushing here.

## Pipeline stages — current state

| Stage | Code | Output | Status |
|---|---|---|---|
| 1. Scrape | `download_hansard/` (bash, idempotent) | `hansard_pdfs/*.pdf` | **Working.** Weekly cron Sun 02:00 on totoro. |
| 2. PDF→JSON | _missing — script not in repo_ | `docling_json/*.json` | Last batch hand-run 2024-11-07. New PDFs accumulate un-converted. |
| 3. JSON→DB | `src/hansard/cli/` (`hansard batch <dir>`) | SQLite `parliament_hansard.db` then mirrored to PG `hansard` | Production has only **53 hand-curated files** out of 1160 JSONs. |
| 4. Web | `src/hansard/web/` + `deploy/hansard.service` | FastAPI on totoro | Reads the 53-file SQLite. |

## Key paths

**This repo (local dev):** `~/code/personal/hansard/`
**Production checkout:** totoro `/tank/code/hansard/`

On totoro:
- `download_hansard/` — scraper + integrity helpers
- `download_hansard/hansard_pages/` — 652 listing-page JSONs
- `download_hansard/hansard_pdfs/` — 1314 PDFs (caught up to 2026-04-02)
- `docling_json/` — 1160 JSONs, last conversion 2024-11
- `parliament_hansard.db` — SQLite (production, per `deploy/hansard.env`)
- `parliament.db` — older prototype, ignore
- Postgres `hansard` DB on `:5433` — `speeches` (212k), `chunks` (212k with `vector(1024)` HNSW + tsvector GIN), `speakers` (663). Same 53-file corpus as SQLite.

## Scraper (`download_hansard/`)

Idempotent. Single entry point. Spec: `docs/superpowers/specs/2026-04-27-idempotent-hansard-download-design.md`.

```bash
./sync.sh                 # normal cron-safe run
./sync.sh --full          # refetch all listing pages
./sync.sh --allow-shrink  # bypass shrink guard
```

Stages chain under a `flock`. State is the filesystem (no manifest). All `HANSARD_*` env vars are forwarded to children — see `download_hansard/README.md` for the full table.

### Gotchas (deployment-time discoveries)

- **Vic Parliament API field is `.result.totalMatching`** — not `totalCount`. Spec hedged this; real probe at deploy time confirmed.
- **API is reverse-chronological**: page 1 = newest debates, last page = 1851. `HANSARD_TAIL_REFETCH=N` refetches pages 1..N (the head), not the high-numbered end. There's a regression test for this direction.
- **Pre-2000 historical archive (1851–1999) is ~4060 PDFs** that are *not* on disk and probably not wanted. The cron downloads everything in `pdf_urls.txt`; if you ever need to scope to post-2000, filter `pdf_urls.txt` and point `HANSARD_URLS_FILE` at the filtered file before running `download_pdfs.sh`.

## Tests

```bash
bats tests/download_hansard/   # 31 tests covering the bash pipeline
```

Local dev needs `bats-core`, `jq`, `aria2c`, `flock`, `python3`. On macOS the last two need `brew install aria2 flock` (not present by default).

```bash
pytest                          # python ingest pipeline tests
```

### Running extract tests off-box

Tests under `tests/extract/test_store.py` (and forthcoming integration tests) hit Postgres on totoro at `:5433`. That port is intentionally bound to `localhost` only — direct `host=totoro port=5433 ...` from dewlap4 will fail with "no route to host". Use an SSH tunnel:

```bash
ssh -f -N -L 15433:localhost:5433 totoro                                              # open tunnel
HANSARD_PG_DSN="host=localhost port=15433 dbname=hansard user=hansard_svc password=hansard_dev" \
  uv run pytest tests/extract/test_store.py -v
pkill -f "ssh -f -N -L 15433"                                                          # tear down
```

Tests skip silently if `HANSARD_PG_DSN` is unset, so the default `pytest` run on a laptop without the tunnel is harmless.

## Commit convention

Imperative, concrete subject lines under ~70 chars. Spec/plan-style commits use `Co-Authored-By: Claude Opus 4.7`.

The repo `.gitignore` is aggressive: `*.md`, `*.json`, `*.txt`, `*.py`, `*.csv`, `hansard_*/` are all gitignored. **Use `git add -f`** for files git refuses to track (it'll tell you).

## Pushing changes that hit totoro

Totoro periodically has its own commits (gazette work). Before pushing big work:

```bash
git fetch origin
git rebase origin/master       # keep history linear
git push
```

Then on totoro: `git pull --ff-only` (stash uncommitted `uv.lock` first if needed).

## Subagent-driven dev caveat

aria2c hangs cause subagents to timeout silently. If you spawn a subagent that runs the bash pipeline tests, install aria2/flock first or pass mocked URLs.

## What this CLAUDE.md does NOT cover

- Web UI details — see `AGENTS.md` on totoro and `docs/superpowers/specs/2026-04-25-hansard-v2-redesign-design.md`
- Stage 2 (docling) — script doesn't exist; would need to be (re)written
- Stage 3 details — `src/hansard/cli/` is well-organised; read it when needed
