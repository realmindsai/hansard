# download_hansard

Idempotent scraper for Victorian Parliament Hansard. Run as often as you like;
it discovers what's missing and fetches only that.

## Usage

```bash
./sync.sh                  # normal run (cron-safe, manual-safe)
./sync.sh --full           # force refetch of all listing pages
./sync.sh --allow-shrink   # bypass shrink guard (after a verified API change)
```

## Pipeline

1. `fetch_listings.sh` — paginates the search API into `hansard_pages/page_NNNN.json`.
2. `extract_pdf_urls.sh` — collapses those pages into `pdf_urls.txt`.
3. `download_pdfs.sh` — runs aria2c against URLs whose target PDF is missing or invalid.

`sync.sh` chains all three under a `flock` lock. State is the filesystem.

## Environment overrides

Used mainly by tests; production defaults are sensible.

| Var | Default |
|---|---|
| `HANSARD_API_BASE` | `https://www.parliament.vic.gov.au` |
| `HANSARD_PAGES_DIR` | `./hansard_pages` |
| `HANSARD_URLS_FILE` | `./pdf_urls.txt` |
| `HANSARD_PDFS_DIR` | `./hansard_pdfs` |
| `HANSARD_ARIA_INPUT` | `./aria2_input.txt` |
| `HANSARD_LOCK_FILE` | `/tmp/hansard_sync.lock` |
| `HANSARD_SLEEP` | `2` (seconds between API requests) |
| `HANSARD_TAIL_REFETCH` | `20` (always-refetch tail size) |
| `HANSARD_FULL_REFETCH` | unset (set non-empty to refetch all) |
| `HANSARD_ARIA_FLAGS` | empty (e.g. `--quiet` for tests) |
| `HANSARD_CONCURRENT` | `3` |
| `HANSARD_RATE_LIMIT` | `50000k` |
| `HANSARD_PREV_COUNT_FILE` | `./pdf_urls.txt.prev_count` |

## Tests

```bash
bats tests/download_hansard/
```

Requires `bats-core`, `jq`, `aria2c`, `flock`, and Python 3 (fixture HTTP server).
On macOS: `brew install bats-core jq aria2 flock`.

## Design

Spec: `docs/superpowers/specs/2026-04-27-idempotent-hansard-download-design.md`
Implementation plan: `docs/superpowers/plans/2026-04-27-idempotent-hansard-download.md`
