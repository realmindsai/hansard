# Idempotent Hansard Download Pipeline — Implementation Plan

> **For agentic workers:** REQUIRED: Use superpowers:subagent-driven-development (if subagents available) or superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `download_hansard/` safe to re-run on cron or by hand. One command (`./sync.sh`) discovers what's missing/stale, fetches only that, and exits cleanly when there's nothing to do.

**Architecture:** Bash, surgical fixes. Three existing scripts renamed to meaningful names and made idempotent in place; one new orchestrator (`sync.sh`) and one new sourced helper (`integrity_checks.sh`). State is the filesystem — no manifest. See spec at `docs/superpowers/specs/2026-04-27-idempotent-hansard-download-design.md` for full design.

**Tech stack:** bash, `curl`, `jq`, `aria2c`, `flock`. Tests in `bats` (`brew install bats-core` if missing). Integration tests use a small Python `http.server` on a high port.

**Where things run:**
- **Development & tests:** local machine (current host).
- **Production cron:** totoro (`ssh totoro_ts`). Deployment is the last chunk.

**Conventions:**
- Each step is a single 2–5 minute action.
- TDD: failing test first, then minimal code to green, then commit.
- Pristine test output. No stray `set -x`, no leaked stderr.
- Atomic writes everywhere: `.tmp` then `mv`.

---

## Chunk 1: Foundations — renames, helper, fixture server

**Files:**
- Rename: `download_hansard/a.sh` → `download_hansard/fetch_listings.sh`
- Rename: `download_hansard/j.sh` → `download_hansard/extract_pdf_urls.sh`
- Rename: `download_hansard/w.sh` → `download_hansard/download_pdfs.sh` (overwrites the old auto-generated wget version)
- Create: `download_hansard/integrity_checks.sh`
- Create: `tests/download_hansard/test_integrity_checks.bats`
- Create: `tests/download_hansard/helpers/setup.bash`
- Create: `tests/download_hansard/fixtures/api_server.py`
- Create: `tests/download_hansard/fixtures/pages/page_0001.json`
- Create: `tests/download_hansard/fixtures/pages/page_0002.json`
- Create: `tests/download_hansard/fixtures/pdfs/sample.pdf`
- Create: `tests/download_hansard/fixtures/pdfs/sample_html_error.pdf`

### Task 1.1: Delete the auto-generated `download_pdfs.sh`, then rename scripts

The current `download_pdfs.sh` is an auto-generated wget script — a duplicate of `w.sh`'s job using a worse tool. It will be replaced by the renamed `w.sh`. Do the deletion *before* the rename so git records a clean rename rather than a modify.

- [ ] **Step 1: Delete the old auto-generated downloader**

```bash
git rm download_hansard/download_pdfs.sh
```

Expected: `rm 'download_hansard/download_pdfs.sh'`

- [ ] **Step 2: Rename the three meaningful scripts**

```bash
git mv download_hansard/a.sh download_hansard/fetch_listings.sh
git mv download_hansard/j.sh download_hansard/extract_pdf_urls.sh
git mv download_hansard/w.sh download_hansard/download_pdfs.sh
```

Expected: no output. `git status` shows three renames.

- [ ] **Step 3: Verify renames are detected as renames**

```bash
git status -s
```

Expected: lines starting with `R ` (rename) for all three files. If they show as `D` + `??`, run `git add -A` and re-check.

- [ ] **Step 4: Commit the renames alone**

```bash
git commit -m "Rename download_hansard scripts to meaningful names

Pre-step for idempotency rework. No behavior change. Old
auto-generated download_pdfs.sh removed; w.sh takes that name."
```

Expected: `4 files changed` summary — three renames (zero insertions/deletions for those because the file contents are identical pre/post-rename) plus the deletion of the old auto-generated `download_pdfs.sh` (whose lines show as deletions).

---

### Task 1.2: Create `integrity_checks.sh` via TDD

Sourced helper. Two functions: `is_valid_json` and `is_valid_pdf`. Each returns 0 on valid, 1 on anything wrong.

- [ ] **Step 1: Create the test directory layout**

```bash
mkdir -p tests/download_hansard/fixtures/pages tests/download_hansard/fixtures/pdfs tests/download_hansard/helpers
```

Expected: directories created. Verify with `ls tests/download_hansard/`.

- [ ] **Step 2: Create a minimal valid PDF fixture**

Use a real, tiny, valid PDF. Easiest: write the smallest valid PDF as raw bytes.

```bash
printf '%%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Count 0/Kids[]>>endobj\nxref\n0 3\n0000000000 65535 f\n0000000010 00000 n\n0000000053 00000 n\ntrailer<</Size 3/Root 1 0 R>>\nstartxref\n100\n%%EOF\n' > tests/download_hansard/fixtures/pdfs/sample.pdf
```

Verify it starts with `%PDF`:

```bash
head -c 4 tests/download_hansard/fixtures/pdfs/sample.pdf
```

Expected output: `%PDF`

- [ ] **Step 3: Create an HTML-error-page-saved-as-PDF fixture**

```bash
printf '<html><body>404 Not Found</body></html>\n' > tests/download_hansard/fixtures/pdfs/sample_html_error.pdf
```

- [ ] **Step 4: Create the test helpers file**

Path: `tests/download_hansard/helpers/setup.bash`

```bash
# Common setup for download_hansard bats tests.

# Resolve repo root regardless of cwd.
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
export REPO_ROOT
export DH_DIR="$REPO_ROOT/download_hansard"
export FIXTURES="$REPO_ROOT/tests/download_hansard/fixtures"

# Source the helper under test.
load_integrity_checks() {
    # shellcheck disable=SC1091
    . "$DH_DIR/integrity_checks.sh"
}

# Make a temp working dir, export TEST_TMP, register cleanup.
mk_tmp() {
    TEST_TMP="$(mktemp -d -t hansard_test.XXXXXX)"
    export TEST_TMP
}
rm_tmp() {
    [ -n "${TEST_TMP:-}" ] && [ -d "$TEST_TMP" ] && rm -rf "$TEST_TMP"
}
```

- [ ] **Step 5: Write the failing test**

Path: `tests/download_hansard/test_integrity_checks.bats`

```bash
#!/usr/bin/env bats

load 'helpers/setup'

setup() {
    mk_tmp
    load_integrity_checks
}

teardown() {
    rm_tmp
}

@test "is_valid_json: returns 0 for valid JSON" {
    echo '{"a":1}' > "$TEST_TMP/ok.json"
    run is_valid_json "$TEST_TMP/ok.json"
    [ "$status" -eq 0 ]
}

@test "is_valid_json: returns 1 for missing file" {
    run is_valid_json "$TEST_TMP/does_not_exist.json"
    [ "$status" -eq 1 ]
}

@test "is_valid_json: returns 1 for empty file" {
    : > "$TEST_TMP/empty.json"
    run is_valid_json "$TEST_TMP/empty.json"
    [ "$status" -eq 1 ]
}

@test "is_valid_json: returns 1 for HTML masquerading as JSON" {
    echo '<html>oops</html>' > "$TEST_TMP/bad.json"
    run is_valid_json "$TEST_TMP/bad.json"
    [ "$status" -eq 1 ]
}

@test "is_valid_pdf: returns 0 for fixture starting with %PDF-" {
    run is_valid_pdf "$FIXTURES/pdfs/sample.pdf"
    [ "$status" -eq 0 ]
}

@test "is_valid_pdf: returns 1 for missing file" {
    run is_valid_pdf "$TEST_TMP/no.pdf"
    [ "$status" -eq 1 ]
}

@test "is_valid_pdf: returns 1 for empty file" {
    : > "$TEST_TMP/empty.pdf"
    run is_valid_pdf "$TEST_TMP/empty.pdf"
    [ "$status" -eq 1 ]
}

@test "is_valid_pdf: returns 1 for HTML masquerading as PDF" {
    run is_valid_pdf "$FIXTURES/pdfs/sample_html_error.pdf"
    [ "$status" -eq 1 ]
}

@test "is_valid_pdf: returns 1 for wrong magic bytes" {
    printf 'XXXX rest of file' > "$TEST_TMP/wrong.pdf"
    run is_valid_pdf "$TEST_TMP/wrong.pdf"
    [ "$status" -eq 1 ]
}
```

- [ ] **Step 6: Run the failing test**

```bash
bats tests/download_hansard/test_integrity_checks.bats
```

Expected: every test fails (the helper script doesn't exist yet). Failure output should mention `integrity_checks.sh` not found.

- [ ] **Step 7: Write the minimal implementation**

Path: `download_hansard/integrity_checks.sh`

```bash
# Sourced helper. Functions return 0 on valid, 1 otherwise.
# Do NOT set -e here; the file is sourced into long-running scripts.

is_valid_json() {
    local path="$1"
    [ -s "$path" ] || return 1
    jq empty "$path" >/dev/null 2>&1
}

is_valid_pdf() {
    local path="$1"
    [ -s "$path" ] || return 1
    local magic
    magic="$(head -c 4 "$path" 2>/dev/null)"
    [ "$magic" = "%PDF" ]
}
```

- [ ] **Step 8: Run the tests, verify they pass**

```bash
bats tests/download_hansard/test_integrity_checks.bats
```

Expected: `9 tests, 0 failures`. Output is otherwise silent (no leaked stderr from `jq`).

- [ ] **Step 9: Commit**

```bash
git add download_hansard/integrity_checks.sh tests/download_hansard/
git commit -m "Add integrity_checks.sh helper and unit tests

Two functions: is_valid_json (uses jq empty) and is_valid_pdf
(checks %PDF magic bytes). Sourced by the rest of the pipeline.
Bats unit tests cover happy path, missing, empty, wrong-content,
and wrong-magic-bytes for both."
```

---

### Task 1.3: Build the fixture HTTP server

A small Python script that serves canned API responses and PDF fixtures on a high port, used by integration tests. Mirrors the shape of the real Vic Parliament API closely enough for our scripts to be unable to tell the difference.

- [ ] **Step 1: Create two minimal API page fixtures**

Path: `tests/download_hansard/fixtures/pages/page_0001.json`

```json
{
  "result": {
    "totalCount": 25,
    "hits": [
      {
        "date1": "2025-12-01T00:00:00Z",
        "category": "Legislative Assembly",
        "status": "Final",
        "downloadButton": { "href": "/pdfs/2025-12-01_Assembly_Final.pdf" }
      },
      {
        "date1": "2025-12-02T00:00:00Z",
        "category": "Legislative Council",
        "status": "Proof",
        "downloadButton": { "href": "/pdfs/2025-12-02_Council_Proof.pdf" }
      }
    ]
  }
}
```

Path: `tests/download_hansard/fixtures/pages/page_0002.json`

```json
{
  "result": {
    "totalCount": 25,
    "hits": [
      {
        "date1": "2025-11-25T00:00:00Z",
        "category": "Legislative Assembly",
        "status": "Final",
        "downloadButton": { "href": "/pdfs/2025-11-25_Assembly_Final.pdf" }
      }
    ]
  }
}
```

(Three pages for `totalCount=25` with `pageSize=10` is the right shape; the fixture server returns an empty `hits` array for `page=3` to keep tests trivial.)

- [ ] **Step 2: Create the fixture server**

Path: `tests/download_hansard/fixtures/api_server.py`

```python
"""Tiny HTTP server that mimics the Vic Parliament search API.

Usage:
    python3 api_server.py <port> <fixture_dir>

- /api/search/debate?page=N&pageSize=10 -> serves pages/page_NNNN.json
- /pdfs/<name>.pdf -> serves pdfs/<name>.pdf
- Any unknown path -> 404
"""
import http.server
import sys
import os
import urllib.parse


def make_handler(fixture_dir: str):
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_args, **_kwargs):
            pass  # silent

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            if parsed.path == "/api/search/debate":
                page = int(qs.get("page", ["1"])[0])
                fp = os.path.join(fixture_dir, "pages", f"page_{page:04d}.json")
                if not os.path.exists(fp):
                    body = b'{"result":{"totalCount":25,"hits":[]}}'
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                with open(fp, "rb") as f:
                    body = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if parsed.path.startswith("/pdfs/"):
                fp = os.path.join(fixture_dir, parsed.path.lstrip("/"))
                if not os.path.exists(fp):
                    self.send_response(404)
                    self.end_headers()
                    return
                with open(fp, "rb") as f:
                    body = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

    return H


def main() -> None:
    port = int(sys.argv[1])
    fixture_dir = sys.argv[2]
    server = http.server.HTTPServer(("127.0.0.1", port), make_handler(fixture_dir))
    server.serve_forever()


if __name__ == "__main__":
    main()
```

- [ ] **Step 3: Smoke-test the fixture server by hand**

Pick an unused high port and run it briefly:

```bash
python3 tests/download_hansard/fixtures/api_server.py 18765 tests/download_hansard/fixtures &
SRV=$!
sleep 0.5
curl -s http://127.0.0.1:18765/api/search/debate?page=1 | jq -r '.result.totalCount'
kill $SRV
```

Expected: `25`

- [ ] **Step 4: Add a bats helper to start/stop the server**

Append to `tests/download_hansard/helpers/setup.bash`:

```bash
# Start fixture server on a free port; export FIXTURE_PORT and FIXTURE_PID.
start_fixture_server() {
    FIXTURE_PORT="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')"
    python3 "$FIXTURES/api_server.py" "$FIXTURE_PORT" "$FIXTURES" &
    FIXTURE_PID=$!
    export FIXTURE_PORT FIXTURE_PID
    # Wait up to 2s for the server to accept connections.
    for _ in $(seq 1 20); do
        if curl -fsS "http://127.0.0.1:$FIXTURE_PORT/api/search/debate?page=1" >/dev/null 2>&1; then
            return 0
        fi
        sleep 0.1
    done
    echo "fixture server failed to start" >&2
    return 1
}

stop_fixture_server() {
    [ -n "${FIXTURE_PID:-}" ] && kill "$FIXTURE_PID" 2>/dev/null || true
    wait "$FIXTURE_PID" 2>/dev/null || true
}
```

- [ ] **Step 5: Commit fixture infrastructure**

```bash
git add -f tests/download_hansard/fixtures tests/download_hansard/helpers/setup.bash
git commit -m "Add fixture HTTP server and helpers for download_hansard tests

api_server.py mimics Vic Parliament search API: serves canned
pages/page_NNNN.json and pdfs/*.pdf. Bats helpers start it on a
free port for integration tests."
```

(Note: `*.json` and `*.py` may be gitignored. The `-f` is needed if so.)

---

## Chunk 2: Per-script idempotency fixes

**Files:**
- Modify: `download_hansard/fetch_listings.sh` (was `a.sh`)
- Modify: `download_hansard/extract_pdf_urls.sh` (was `j.sh`)
- Modify: `download_hansard/download_pdfs.sh` (was `w.sh`)
- Create: `tests/download_hansard/test_fetch_listings.bats`
- Create: `tests/download_hansard/test_extract_pdf_urls.bats`
- Create: `tests/download_hansard/test_download_pdfs.bats`

Each script gets its own integration test file. TDD throughout: tests first, fix the script, green, commit.

### Task 2.1: `fetch_listings.sh` — dynamic total, skip-if-valid, tail-20, atomic write

- [ ] **Step 1: Write the failing integration tests**

Path: `tests/download_hansard/test_fetch_listings.bats`

```bash
#!/usr/bin/env bats

load 'helpers/setup'

setup() {
    mk_tmp
    start_fixture_server
}

teardown() {
    stop_fixture_server
    rm_tmp
}

# fetch_listings.sh contract:
#   env: HANSARD_API_BASE (default https://www.parliament.vic.gov.au)
#        HANSARD_PAGES_DIR (default ./hansard_pages)
#        HANSARD_TAIL_REFETCH (default 20)
#        HANSARD_FULL_REFETCH (if set & non-empty, refetch all)
#        HANSARD_SLEEP (default 2; tests override to 0)
#   cwd: any
#   exit: 0 on success, non-zero if any page in the requested set is
#         still missing/invalid after retry.

@test "fetch_listings: discovers total from API and downloads all pages on empty start" {
    HANSARD_API_BASE="http://127.0.0.1:$FIXTURE_PORT" \
    HANSARD_PAGES_DIR="$TEST_TMP/pages" \
    HANSARD_SLEEP=0 \
        run "$DH_DIR/fetch_listings.sh"
    [ "$status" -eq 0 ]
    # totalCount=25, pageSize=10 -> 3 pages
    [ -s "$TEST_TMP/pages/page_0001.json" ]
    [ -s "$TEST_TMP/pages/page_0002.json" ]
    [ -s "$TEST_TMP/pages/page_0003.json" ]
}

@test "fetch_listings: skip-if-valid leaves existing valid pages alone" {
    mkdir -p "$TEST_TMP/pages"
    cp "$FIXTURES/pages/page_0001.json" "$TEST_TMP/pages/page_0001.json"
    cp "$FIXTURES/pages/page_0002.json" "$TEST_TMP/pages/page_0002.json"
    # Mark them with a sentinel mtime well in the past.
    touch -t 202001010000 "$TEST_TMP/pages/page_0001.json"
    touch -t 202001010000 "$TEST_TMP/pages/page_0002.json"
    OLD_MTIME="$(stat -f %m "$TEST_TMP/pages/page_0001.json" 2>/dev/null || stat -c %Y "$TEST_TMP/pages/page_0001.json")"

    # Tail refetch is 20, so with totalCount=25 (3 pages) tail is pages 1..3 -- all
    # of them. Force tail=0 to test pure skip-if-valid behavior on older pages.
    HANSARD_API_BASE="http://127.0.0.1:$FIXTURE_PORT" \
    HANSARD_PAGES_DIR="$TEST_TMP/pages" \
    HANSARD_TAIL_REFETCH=0 \
    HANSARD_SLEEP=0 \
        run "$DH_DIR/fetch_listings.sh"
    [ "$status" -eq 0 ]
    NEW_MTIME="$(stat -f %m "$TEST_TMP/pages/page_0001.json" 2>/dev/null || stat -c %Y "$TEST_TMP/pages/page_0001.json")"
    [ "$NEW_MTIME" = "$OLD_MTIME" ]
}

@test "fetch_listings: corrupted existing page is re-fetched" {
    mkdir -p "$TEST_TMP/pages"
    echo '<html>oops</html>' > "$TEST_TMP/pages/page_0001.json"

    HANSARD_API_BASE="http://127.0.0.1:$FIXTURE_PORT" \
    HANSARD_PAGES_DIR="$TEST_TMP/pages" \
    HANSARD_TAIL_REFETCH=0 \
    HANSARD_SLEEP=0 \
        run "$DH_DIR/fetch_listings.sh"
    [ "$status" -eq 0 ]
    run jq -r '.result.totalCount' "$TEST_TMP/pages/page_0001.json"
    [ "$status" -eq 0 ]
    [ "$output" = "25" ]
}

@test "fetch_listings: tail refetch overwrites existing valid recent pages" {
    mkdir -p "$TEST_TMP/pages"
    # Pre-seed pages 1-3 with stale-but-valid content.
    for n in 1 2 3; do
        printf '{"result":{"totalCount":25,"hits":[{"stale":true}]}}' \
            > "$TEST_TMP/pages/page_000${n}.json"
    done

    HANSARD_API_BASE="http://127.0.0.1:$FIXTURE_PORT" \
    HANSARD_PAGES_DIR="$TEST_TMP/pages" \
    HANSARD_TAIL_REFETCH=20 \
    HANSARD_SLEEP=0 \
        run "$DH_DIR/fetch_listings.sh"
    [ "$status" -eq 0 ]
    # After refetch, the stale marker should be gone (real fixtures don't have it).
    run jq -e '.result.hits[0].stale // false' "$TEST_TMP/pages/page_0001.json"
    [ "$output" = "false" ]
}

@test "fetch_listings: atomic write leaves no .tmp files behind" {
    HANSARD_API_BASE="http://127.0.0.1:$FIXTURE_PORT" \
    HANSARD_PAGES_DIR="$TEST_TMP/pages" \
    HANSARD_SLEEP=0 \
        run "$DH_DIR/fetch_listings.sh"
    [ "$status" -eq 0 ]
    run find "$TEST_TMP/pages" -name '*.tmp'
    [ -z "$output" ]
}
```

- [ ] **Step 2: Run the tests, confirm they fail**

```bash
bats tests/download_hansard/test_fetch_listings.bats
```

Expected: tests fail because the renamed `fetch_listings.sh` still uses the old hardcoded `TOTAL_ITEMS=4167`, doesn't read `HANSARD_*` env vars, and isn't reachable to the test API.

- [ ] **Step 3: Rewrite `fetch_listings.sh` body**

Path: `download_hansard/fetch_listings.sh`

```bash
#!/bin/bash
# Fetches the Vic Parliament Hansard search-API listing pages.
# Idempotent: skips already-valid pages, refetches the tail to catch
# Proof->Final flips, and (with HANSARD_FULL_REFETCH=1) refetches all.

set -uo pipefail

API_BASE="${HANSARD_API_BASE:-https://www.parliament.vic.gov.au}"
PAGES_DIR="${HANSARD_PAGES_DIR:-hansard_pages}"
PAGE_SIZE="${HANSARD_PAGE_SIZE:-10}"
TAIL_REFETCH="${HANSARD_TAIL_REFETCH:-20}"
SLEEP_SECONDS="${HANSARD_SLEEP:-2}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SCRIPT_DIR/integrity_checks.sh"

if ! command -v jq >/dev/null 2>&1; then
    echo "fetch_listings: jq is required" >&2
    exit 2
fi

mkdir -p "$PAGES_DIR"

# --- Discover total ----------------------------------------------------------
discover_total_pages() {
    local probe response total
    probe="$(mktemp)"
    if ! curl -fsS "$API_BASE/api/search/debate?page=1&pageSize=$PAGE_SIZE" -o "$probe"; then
        rm -f "$probe"
        echo "fetch_listings: probe request failed" >&2
        return 1
    fi
    if ! jq empty "$probe" >/dev/null 2>&1; then
        rm -f "$probe"
        echo "fetch_listings: probe response not valid JSON" >&2
        return 1
    fi
    total="$(jq -r '.result.totalCount // empty' "$probe")"
    rm -f "$probe"
    if [ -z "$total" ] || ! [[ "$total" =~ ^[0-9]+$ ]]; then
        echo "fetch_listings: could not read .result.totalCount from probe" >&2
        return 1
    fi
    response=$(( (total + PAGE_SIZE - 1) / PAGE_SIZE ))
    echo "$response"
}

TOTAL_PAGES="$(discover_total_pages)" || exit 1
echo "fetch_listings: total_pages=$TOTAL_PAGES"

# --- Decide tail set ---------------------------------------------------------
if [ -n "${HANSARD_FULL_REFETCH:-}" ]; then
    TAIL_START=1
else
    TAIL_START=$(( TOTAL_PAGES - TAIL_REFETCH + 1 ))
    [ "$TAIL_START" -lt 1 ] && TAIL_START=1
fi

# --- Fetch loop --------------------------------------------------------------
fetch_one() {
    local page="$1"
    local padded out tmp
    padded="$(printf '%04d' "$page")"
    out="$PAGES_DIR/page_${padded}.json"
    tmp="${out}.tmp"

    if ! curl -fsS \
            "$API_BASE/api/search/debate?page=${page}&pageSize=$PAGE_SIZE" \
            -o "$tmp"; then
        rm -f "$tmp"
        echo "fetch_listings: page=$page download failed" >&2
        return 1
    fi
    if ! is_valid_json "$tmp"; then
        rm -f "$tmp"
        echo "fetch_listings: page=$page response invalid" >&2
        return 1
    fi
    mv "$tmp" "$out"
    return 0
}

failures=0
for ((page=1; page<=TOTAL_PAGES; page++)); do
    padded="$(printf '%04d' "$page")"
    out="$PAGES_DIR/page_${padded}.json"

    must_refetch=0
    if [ "$page" -ge "$TAIL_START" ]; then
        must_refetch=1
    fi

    if [ "$must_refetch" -eq 0 ] && is_valid_json "$out"; then
        continue
    fi

    if ! fetch_one "$page"; then
        # Don't increment failures for tail refetches that already had valid content
        if ! is_valid_json "$out"; then
            failures=$((failures + 1))
        fi
    fi

    [ "$SLEEP_SECONDS" -gt 0 ] && sleep "$SLEEP_SECONDS"
done

if [ "$failures" -gt 0 ]; then
    echo "fetch_listings: $failures page(s) still missing/invalid" >&2
    exit 1
fi

echo "fetch_listings: complete"
```

- [ ] **Step 4: Run the tests, verify they pass**

```bash
bats tests/download_hansard/test_fetch_listings.bats
```

Expected: `5 tests, 0 failures`.

- [ ] **Step 5: Commit**

```bash
git add download_hansard/fetch_listings.sh tests/download_hansard/test_fetch_listings.bats
git commit -m "fetch_listings.sh: dynamic total, skip-if-valid, tail-20, atomic write

Discovers total via probe request to .result.totalCount instead of
using a hardcoded TOTAL_ITEMS=4167. Skips pages already on disk
that pass is_valid_json. Always refetches the highest-numbered
HANSARD_TAIL_REFETCH (default 20) pages to catch Proof->Final
flips. HANSARD_FULL_REFETCH=1 widens to all pages. Atomic .tmp+mv
write. Exits non-zero if any page still missing/invalid."
```

---

### Task 2.2: `extract_pdf_urls.sh` — validate inputs, atomic write, date-prefix filter, drop auto-gen

- [ ] **Step 1: Write the failing integration tests**

Path: `tests/download_hansard/test_extract_pdf_urls.bats`

```bash
#!/usr/bin/env bats

load 'helpers/setup'

setup() {
    mk_tmp
}

teardown() {
    rm_tmp
}

# extract_pdf_urls.sh contract:
#   env: HANSARD_PAGES_DIR (default ./hansard_pages)
#        HANSARD_URLS_FILE (default ./pdf_urls.txt)
#        HANSARD_API_BASE  (default https://www.parliament.vic.gov.au)
#   cwd: any
#   exit: 0 always (skips invalid inputs with a logged warning)

@test "extract_pdf_urls: produces expected sorted unique URL list" {
    mkdir -p "$TEST_TMP/pages"
    cp "$FIXTURES/pages/page_0001.json" "$TEST_TMP/pages/"
    cp "$FIXTURES/pages/page_0002.json" "$TEST_TMP/pages/"

    HANSARD_PAGES_DIR="$TEST_TMP/pages" \
    HANSARD_URLS_FILE="$TEST_TMP/pdf_urls.txt" \
    HANSARD_API_BASE="http://example.test" \
        run "$DH_DIR/extract_pdf_urls.sh"
    [ "$status" -eq 0 ]
    [ -s "$TEST_TMP/pdf_urls.txt" ]
    # 3 hits across the two pages.
    run wc -l < "$TEST_TMP/pdf_urls.txt"
    [ "$output" = "3" ]
    # All rows have the expected CSV shape: YYYY-MM-DD,category,status,url
    run grep -cE '^[0-9]{4}-[0-9]{2}-[0-9]{2},[^,]+,[^,]+,http://example\.test/' \
        "$TEST_TMP/pdf_urls.txt"
    [ "$output" = "3" ]
}

@test "extract_pdf_urls: drops rows with non-date-prefixed dates" {
    mkdir -p "$TEST_TMP/pages"
    cat >"$TEST_TMP/pages/page_0001.json" <<'JSON'
{"result":{"totalCount":2,"hits":[
  {"date1":"2025-12-01T00:00:00Z","category":"Assembly","status":"Final",
   "downloadButton":{"href":"/pdfs/good.pdf"}},
  {"date1":"unknown","category":"Assembly","status":"Final",
   "downloadButton":{"href":"/pdfs/bad.pdf"}}
]}}
JSON
    HANSARD_PAGES_DIR="$TEST_TMP/pages" \
    HANSARD_URLS_FILE="$TEST_TMP/pdf_urls.txt" \
    HANSARD_API_BASE="http://example.test" \
        run "$DH_DIR/extract_pdf_urls.sh"
    [ "$status" -eq 0 ]
    run wc -l < "$TEST_TMP/pdf_urls.txt"
    [ "$output" = "1" ]
    run grep -c 'good.pdf' "$TEST_TMP/pdf_urls.txt"
    [ "$output" = "1" ]
}

@test "extract_pdf_urls: skips invalid JSON inputs without aborting" {
    mkdir -p "$TEST_TMP/pages"
    cp "$FIXTURES/pages/page_0001.json" "$TEST_TMP/pages/"
    echo '<html>oops</html>' > "$TEST_TMP/pages/page_0002.json"

    HANSARD_PAGES_DIR="$TEST_TMP/pages" \
    HANSARD_URLS_FILE="$TEST_TMP/pdf_urls.txt" \
    HANSARD_API_BASE="http://example.test" \
        run "$DH_DIR/extract_pdf_urls.sh"
    [ "$status" -eq 0 ]
    # 2 hits from the one valid page.
    run wc -l < "$TEST_TMP/pdf_urls.txt"
    [ "$output" = "2" ]
}

@test "extract_pdf_urls: atomic write leaves no .tmp behind" {
    mkdir -p "$TEST_TMP/pages"
    cp "$FIXTURES/pages/page_0001.json" "$TEST_TMP/pages/"

    HANSARD_PAGES_DIR="$TEST_TMP/pages" \
    HANSARD_URLS_FILE="$TEST_TMP/pdf_urls.txt" \
    HANSARD_API_BASE="http://example.test" \
        run "$DH_DIR/extract_pdf_urls.sh"
    [ "$status" -eq 0 ]
    [ ! -e "$TEST_TMP/pdf_urls.txt.tmp" ]
}
```

- [ ] **Step 2: Run the tests, confirm they fail**

```bash
bats tests/download_hansard/test_extract_pdf_urls.bats
```

Expected: failures because the existing script ignores env vars, has no JSON validation, and writes the auto-gen `download_pdfs.sh`.

- [ ] **Step 3: Rewrite `extract_pdf_urls.sh`**

Path: `download_hansard/extract_pdf_urls.sh`

```bash
#!/bin/bash
# Pure transform: hansard_pages/page_*.json -> pdf_urls.txt.
# Idempotent. Skips invalid JSON inputs with a logged warning.

set -uo pipefail

PAGES_DIR="${HANSARD_PAGES_DIR:-hansard_pages}"
URLS_FILE="${HANSARD_URLS_FILE:-pdf_urls.txt}"
API_BASE="${HANSARD_API_BASE:-https://www.parliament.vic.gov.au}"
# Strip trailing slash from API_BASE so concat with leading-slash hrefs is clean.
API_BASE="${API_BASE%/}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SCRIPT_DIR/integrity_checks.sh"

if ! command -v jq >/dev/null 2>&1; then
    echo "extract_pdf_urls: jq is required" >&2
    exit 2
fi

if [ ! -d "$PAGES_DIR" ]; then
    echo "extract_pdf_urls: pages dir $PAGES_DIR does not exist" >&2
    exit 1
fi

TMP="${URLS_FILE}.tmp"
: > "$TMP"

dropped_invalid=0
dropped_dateshape=0

for json_file in "$PAGES_DIR"/page_*.json; do
    [ -e "$json_file" ] || continue
    if ! is_valid_json "$json_file"; then
        echo "extract_pdf_urls: skipping invalid input $json_file" >&2
        dropped_invalid=$((dropped_invalid + 1))
        continue
    fi
    jq -r --arg base "$API_BASE" '
        .result.hits[]
        | select(.downloadButton.href != null)
        | (.date1[0:10]) + ","
          + .category + ","
          + .status + ","
          + ($base + .downloadButton.href)
    ' "$json_file" >> "$TMP"
done

# Date-prefix filter: keep only rows whose first column is YYYY-MM-DD.
# Single awk pass: print kept rows to FILTERED, count drops to stderr.
FILTERED="${TMP}.filtered"
dropped_dateshape="$(awk -F, -v out="$FILTERED" '
    $1 ~ /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/ { print > out; next }
    { drop++ }
    END { print drop+0 }
' "$TMP")"

# Sort and dedup, then atomically swap into place.
sort -u -o "$FILTERED" "$FILTERED"
mv "$FILTERED" "$URLS_FILE"
rm -f "$TMP"

total="$(wc -l < "$URLS_FILE" | tr -d ' ')"
echo "extract_pdf_urls: wrote $total urls (dropped invalid_json=$dropped_invalid, bad_date=$dropped_dateshape)"
```

- [ ] **Step 4: Run the tests, verify they pass**

```bash
bats tests/download_hansard/test_extract_pdf_urls.bats
```

Expected: `4 tests, 0 failures`.

- [ ] **Step 5: Commit**

```bash
git add download_hansard/extract_pdf_urls.sh tests/download_hansard/test_extract_pdf_urls.bats
git commit -m "extract_pdf_urls.sh: validate inputs, atomic write, date filter

Validates each page_*.json with is_valid_json before reading;
invalid pages are skipped with a warning rather than crashing
the pipeline. Writes pdf_urls.txt atomically (.tmp + mv).
Migrates the implicit grep \"^2\" filter from the old w.sh into
this stage as an explicit YYYY-MM-DD prefix check, so pdf_urls.txt
is the canonical filtered list. Auto-generation of a wget-based
download_pdfs.sh is removed."
```

---

### Task 2.3: `download_pdfs.sh` — truncate aria2_input, skip valid PDFs, post-fetch sweep

- [ ] **Step 1: Write the failing integration tests**

Path: `tests/download_hansard/test_download_pdfs.bats`

```bash
#!/usr/bin/env bats

load 'helpers/setup'

setup() {
    mk_tmp
    start_fixture_server
    # Build a pdf_urls.txt that points at the fixture server.
    cat > "$TEST_TMP/pdf_urls.txt" <<EOF
2025-12-01,Assembly,Final,http://127.0.0.1:$FIXTURE_PORT/pdfs/sample.pdf
EOF
    # Two-row case for some tests.
    cat > "$TEST_TMP/pdf_urls_two.txt" <<EOF
2025-12-01,Assembly,Final,http://127.0.0.1:$FIXTURE_PORT/pdfs/sample.pdf
2025-12-02,Council,Proof,http://127.0.0.1:$FIXTURE_PORT/pdfs/sample.pdf
EOF
}

teardown() {
    stop_fixture_server
    rm_tmp
}

# download_pdfs.sh contract:
#   env: HANSARD_URLS_FILE (default ./pdf_urls.txt)
#        HANSARD_PDFS_DIR  (default ./hansard_pdfs)
#        HANSARD_ARIA_INPUT (default ./aria2_input.txt)
#        HANSARD_ARIA_FLAGS (additional flags; tests use this to silence aria2c)
#   cwd: any
#   exit: 0 even on partial failure (failures logged for next-run pickup)

@test "download_pdfs: empty input file -> no-op fast path" {
    : > "$TEST_TMP/pdf_urls.txt"
    HANSARD_URLS_FILE="$TEST_TMP/pdf_urls.txt" \
    HANSARD_PDFS_DIR="$TEST_TMP/pdfs" \
    HANSARD_ARIA_INPUT="$TEST_TMP/aria2_input.txt" \
        run "$DH_DIR/download_pdfs.sh"
    [ "$status" -eq 0 ]
    [ ! -d "$TEST_TMP/pdfs" ] || [ -z "$(ls "$TEST_TMP/pdfs")" ]
}

@test "download_pdfs: downloads missing PDF on first run" {
    HANSARD_URLS_FILE="$TEST_TMP/pdf_urls.txt" \
    HANSARD_PDFS_DIR="$TEST_TMP/pdfs" \
    HANSARD_ARIA_INPUT="$TEST_TMP/aria2_input.txt" \
        run "$DH_DIR/download_pdfs.sh"
    [ "$status" -eq 0 ]
    [ -s "$TEST_TMP/pdfs/2025-12-01_Assembly_Final.pdf" ]
}

@test "download_pdfs: skips already-valid PDFs on second run" {
    mkdir -p "$TEST_TMP/pdfs"
    cp "$FIXTURES/pdfs/sample.pdf" "$TEST_TMP/pdfs/2025-12-01_Assembly_Final.pdf"
    touch -t 202001010000 "$TEST_TMP/pdfs/2025-12-01_Assembly_Final.pdf"
    OLD_MTIME="$(stat -f %m "$TEST_TMP/pdfs/2025-12-01_Assembly_Final.pdf" 2>/dev/null \
        || stat -c %Y "$TEST_TMP/pdfs/2025-12-01_Assembly_Final.pdf")"

    HANSARD_URLS_FILE="$TEST_TMP/pdf_urls.txt" \
    HANSARD_PDFS_DIR="$TEST_TMP/pdfs" \
    HANSARD_ARIA_INPUT="$TEST_TMP/aria2_input.txt" \
        run "$DH_DIR/download_pdfs.sh"
    [ "$status" -eq 0 ]
    NEW_MTIME="$(stat -f %m "$TEST_TMP/pdfs/2025-12-01_Assembly_Final.pdf" 2>/dev/null \
        || stat -c %Y "$TEST_TMP/pdfs/2025-12-01_Assembly_Final.pdf")"
    [ "$NEW_MTIME" = "$OLD_MTIME" ]
}

@test "download_pdfs: aria2_input.txt is truncated each run, never grows" {
    HANSARD_URLS_FILE="$TEST_TMP/pdf_urls.txt" \
    HANSARD_PDFS_DIR="$TEST_TMP/pdfs" \
    HANSARD_ARIA_INPUT="$TEST_TMP/aria2_input.txt" \
        run "$DH_DIR/download_pdfs.sh"
    [ "$status" -eq 0 ]
    LINES_AFTER_RUN1="$(wc -l < "$TEST_TMP/aria2_input.txt" | tr -d ' ')"

    HANSARD_URLS_FILE="$TEST_TMP/pdf_urls.txt" \
    HANSARD_PDFS_DIR="$TEST_TMP/pdfs" \
    HANSARD_ARIA_INPUT="$TEST_TMP/aria2_input.txt" \
        run "$DH_DIR/download_pdfs.sh"
    [ "$status" -eq 0 ]
    LINES_AFTER_RUN2="$(wc -l < "$TEST_TMP/aria2_input.txt" | tr -d ' ')"

    # Run 2 had nothing new to do; aria2_input must be empty (or shorter than run 1).
    [ "$LINES_AFTER_RUN2" -lt "$LINES_AFTER_RUN1" ] || [ "$LINES_AFTER_RUN2" -eq 0 ]
}

@test "download_pdfs: corrupted existing PDF is deleted and re-fetched" {
    mkdir -p "$TEST_TMP/pdfs"
    echo '<html>oops</html>' > "$TEST_TMP/pdfs/2025-12-01_Assembly_Final.pdf"

    HANSARD_URLS_FILE="$TEST_TMP/pdf_urls.txt" \
    HANSARD_PDFS_DIR="$TEST_TMP/pdfs" \
    HANSARD_ARIA_INPUT="$TEST_TMP/aria2_input.txt" \
        run "$DH_DIR/download_pdfs.sh"
    [ "$status" -eq 0 ]
    run head -c 4 "$TEST_TMP/pdfs/2025-12-01_Assembly_Final.pdf"
    [ "$output" = "%PDF" ]
}
```

- [ ] **Step 2: Run the tests, confirm they fail**

```bash
bats tests/download_hansard/test_download_pdfs.bats
```

Expected: failures (current `w.sh` ignores env, appends to aria2_input, no integrity sweep, no skip-if-valid).

- [ ] **Step 3: Rewrite `download_pdfs.sh`**

Path: `download_hansard/download_pdfs.sh`

```bash
#!/bin/bash
# Reads pdf_urls.txt, downloads only PDFs that are missing or fail
# integrity check, runs aria2c, then sweeps results to delete corrupt
# files for next-run pickup.

set -uo pipefail

URLS_FILE="${HANSARD_URLS_FILE:-pdf_urls.txt}"
PDFS_DIR="${HANSARD_PDFS_DIR:-hansard_pdfs}"
ARIA_INPUT="${HANSARD_ARIA_INPUT:-aria2_input.txt}"
ARIA_FLAGS_EXTRA="${HANSARD_ARIA_FLAGS:-}"
CONCURRENT_DOWNLOADS="${HANSARD_CONCURRENT:-3}"
RATE_LIMIT="${HANSARD_RATE_LIMIT:-50000k}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SCRIPT_DIR/integrity_checks.sh"

if ! command -v aria2c >/dev/null 2>&1; then
    echo "download_pdfs: aria2c is required" >&2
    exit 2
fi

mkdir -p "$PDFS_DIR"

# Truncate the aria2 input on every run (current bug: append-only).
: > "$ARIA_INPUT"

# Build aria2 input with only missing/invalid targets.
queued=0
skipped=0
purged=0
if [ -s "$URLS_FILE" ]; then
    while IFS=, read -r date category status url; do
        [ -z "$url" ] && continue
        filename="${date}_${category// /_}_${status}.pdf"
        target="$PDFS_DIR/$filename"
        if [ -e "$target" ]; then
            if is_valid_pdf "$target"; then
                skipped=$((skipped + 1))
                continue
            else
                rm -f "$target"
                purged=$((purged + 1))
            fi
        fi
        printf '%s\n  out=%s\n  dir=%s\n' "$url" "$filename" "$PDFS_DIR" >> "$ARIA_INPUT"
        queued=$((queued + 1))
    done < "$URLS_FILE"
fi

if [ "$queued" -eq 0 ]; then
    echo "download_pdfs: no PDFs to fetch (skipped=$skipped purged=$purged)"
    exit 0
fi

echo "download_pdfs: queued=$queued skipped=$skipped purged=$purged"

# shellcheck disable=SC2086
aria2c \
    --input-file="$ARIA_INPUT" \
    --max-concurrent-downloads="$CONCURRENT_DOWNLOADS" \
    --max-download-limit="$RATE_LIMIT" \
    --max-tries=3 \
    --retry-wait=5 \
    --connect-timeout=60 \
    --timeout=60 \
    --auto-file-renaming=false \
    --continue=true \
    --console-log-level=warn \
    --summary-interval=15 \
    $ARIA_FLAGS_EXTRA || true

# Post-sweep: delete anything that still fails integrity, log it.
sweep_corrupt=0
while IFS=, read -r date category status url; do
    [ -z "$url" ] && continue
    filename="${date}_${category// /_}_${status}.pdf"
    target="$PDFS_DIR/$filename"
    [ -e "$target" ] || continue
    if ! is_valid_pdf "$target"; then
        echo "download_pdfs: corrupt after fetch, deleting $target" >&2
        rm -f "$target"
        sweep_corrupt=$((sweep_corrupt + 1))
    fi
done < "$URLS_FILE"

echo "download_pdfs: complete (post_sweep_deleted=$sweep_corrupt)"
exit 0
```

- [ ] **Step 4: Run the tests, verify they pass**

```bash
bats tests/download_hansard/test_download_pdfs.bats
```

Expected: `5 tests, 0 failures`. aria2c may write to stderr; that's fine as long as test assertions pass and output is clean (use `HANSARD_ARIA_FLAGS="--quiet"` in tests if needed for pristine output).

- [ ] **Step 5: Commit**

```bash
git add download_hansard/download_pdfs.sh tests/download_hansard/test_download_pdfs.bats
git commit -m "download_pdfs.sh: skip valid PDFs, truncate aria2_input, post-sweep

Three real defects fixed: (1) aria2_input.txt was appended-to with
>> across runs, growing unboundedly; now truncated each run.
(2) No skip-if-valid for existing PDFs; now uses is_valid_pdf to
skip already-good files. (3) No integrity check after fetch; now
sweeps target files and deletes any that still fail %PDF check so
the next run re-fetches them. Empty queue -> no-op fast path."
```

---

## Chunk 3: Orchestrator, e2e tests, and totoro deployment

**Files:**
- Create: `download_hansard/sync.sh`
- Create: `tests/download_hansard/test_sync.bats`
- Modify: `download_hansard/README.md` (create if absent)
- Modify: totoro crontab (production deployment)

### Task 3.1: `sync.sh` orchestrator

- [ ] **Step 1: Write the failing e2e tests**

Path: `tests/download_hansard/test_sync.bats`

```bash
#!/usr/bin/env bats

load 'helpers/setup'

setup() {
    mk_tmp
    start_fixture_server
}

teardown() {
    stop_fixture_server
    rm_tmp
}

# sync.sh contract:
#   args: [--full] [--allow-shrink]
#   env (forwarded to children): HANSARD_API_BASE, HANSARD_PAGES_DIR,
#        HANSARD_URLS_FILE, HANSARD_PDFS_DIR, HANSARD_ARIA_INPUT,
#        HANSARD_PREV_COUNT_FILE, HANSARD_LOCK_FILE, HANSARD_SLEEP,
#        HANSARD_TAIL_REFETCH, HANSARD_ARIA_FLAGS
#   exit: 0 on success or already-locked; non-zero on hard failure /
#         shrink-guard trip.

run_sync() {
    HANSARD_API_BASE="http://127.0.0.1:$FIXTURE_PORT" \
    HANSARD_PAGES_DIR="$TEST_TMP/pages" \
    HANSARD_URLS_FILE="$TEST_TMP/pdf_urls.txt" \
    HANSARD_PDFS_DIR="$TEST_TMP/pdfs" \
    HANSARD_ARIA_INPUT="$TEST_TMP/aria2_input.txt" \
    HANSARD_PREV_COUNT_FILE="$TEST_TMP/pdf_urls.txt.prev_count" \
    HANSARD_LOCK_FILE="$TEST_TMP/sync.lock" \
    HANSARD_SLEEP=0 \
        "$DH_DIR/sync.sh" "$@"
}

@test "sync: empty start -> downloads everything" {
    run run_sync
    [ "$status" -eq 0 ]
    # 3 pages from the fixture
    [ -s "$TEST_TMP/pages/page_0001.json" ]
    [ -s "$TEST_TMP/pages/page_0002.json" ]
    [ -s "$TEST_TMP/pages/page_0003.json" ]
    # 3 PDFs from the fixtures (across the two pages with hits)
    run ls "$TEST_TMP/pdfs"
    [ "$status" -eq 0 ]
    [ "$(echo "$output" | wc -l | tr -d ' ')" -ge 1 ]
    # prev_count file is created
    [ -s "$TEST_TMP/pdf_urls.txt.prev_count" ]
}

@test "sync: idempotent re-run with no fixture changes -> zero new PDFs" {
    run run_sync
    [ "$status" -eq 0 ]
    BEFORE="$(stat -f %m "$TEST_TMP/pdfs"/*.pdf 2>/dev/null | sort | head -n1 \
        || stat -c %Y "$TEST_TMP/pdfs"/*.pdf | sort | head -n1)"

    run run_sync
    [ "$status" -eq 0 ]
    AFTER="$(stat -f %m "$TEST_TMP/pdfs"/*.pdf 2>/dev/null | sort | head -n1 \
        || stat -c %Y "$TEST_TMP/pdfs"/*.pdf | sort | head -n1)"
    [ "$BEFORE" = "$AFTER" ]
}

@test "sync: corrupted PDF on disk is re-downloaded" {
    run run_sync
    [ "$status" -eq 0 ]
    # Pick the first PDF and corrupt it.
    target="$(ls "$TEST_TMP/pdfs"/*.pdf | head -n1)"
    echo '<html>broken</html>' > "$target"

    run run_sync
    [ "$status" -eq 0 ]
    run head -c 4 "$target"
    [ "$output" = "%PDF" ]
}

@test "sync: --full forces refetch of all pages" {
    run run_sync
    [ "$status" -eq 0 ]
    OLD_MTIME="$(stat -f %m "$TEST_TMP/pages/page_0001.json" 2>/dev/null \
        || stat -c %Y "$TEST_TMP/pages/page_0001.json")"

    sleep 1  # ensure mtime granularity
    run run_sync --full
    [ "$status" -eq 0 ]
    NEW_MTIME="$(stat -f %m "$TEST_TMP/pages/page_0001.json" 2>/dev/null \
        || stat -c %Y "$TEST_TMP/pages/page_0001.json")"
    [ "$NEW_MTIME" -gt "$OLD_MTIME" ]
}

@test "sync: flock -- second invocation while first holds lock exits 0" {
    # Hold the lock manually.
    (
        flock -x 9
        sleep 1.5
    ) 9>"$TEST_TMP/sync.lock" &
    LOCKER=$!
    sleep 0.2

    run run_sync
    [ "$status" -eq 0 ]
    echo "$output" | grep -q "another sync running"

    wait "$LOCKER" 2>/dev/null || true
}

@test "sync: shrink guard trips when URL count drops below 90%" {
    # Seed prev_count to a high value so the next run looks like a 100% drop.
    mkdir -p "$TEST_TMP/pages" "$TEST_TMP/pdfs"
    echo "100" > "$TEST_TMP/pdf_urls.txt.prev_count"

    run run_sync
    [ "$status" -ne 0 ]
    echo "$output" | grep -qi "shrink"
}

@test "sync: --allow-shrink bypasses shrink guard" {
    mkdir -p "$TEST_TMP/pages" "$TEST_TMP/pdfs"
    echo "100" > "$TEST_TMP/pdf_urls.txt.prev_count"

    run run_sync --allow-shrink
    [ "$status" -eq 0 ]
}
```

- [ ] **Step 2: Run the failing tests**

```bash
bats tests/download_hansard/test_sync.bats
```

Expected: every test fails (`sync.sh` doesn't exist).

- [ ] **Step 3: Implement `sync.sh`**

Path: `download_hansard/sync.sh`

```bash
#!/bin/bash
# Idempotent end-to-end Hansard download orchestrator.
# Safe to re-run on cron or by hand. flock-guarded.
#
# Flags:
#   --full          force refetch of all listing pages
#   --allow-shrink  bypass the URL-count shrink guard
#
# State: filesystem under HANSARD_PAGES_DIR / HANSARD_PDFS_DIR.
# See docs/superpowers/specs/2026-04-27-idempotent-hansard-download-design.md

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

URLS_FILE="${HANSARD_URLS_FILE:-pdf_urls.txt}"
PREV_COUNT_FILE="${HANSARD_PREV_COUNT_FILE:-${URLS_FILE}.prev_count}"
LOCK_FILE="${HANSARD_LOCK_FILE:-/tmp/hansard_sync.lock}"

# Re-export every HANSARD_* tunable so child scripts inherit them.
# (Callers using `VAR=foo ./sync.sh` set vars on sync.sh only; without
# this re-export, fetch_listings/extract/download see the defaults.)
export HANSARD_API_BASE="${HANSARD_API_BASE:-https://www.parliament.vic.gov.au}"
export HANSARD_PAGES_DIR="${HANSARD_PAGES_DIR:-hansard_pages}"
export HANSARD_PAGE_SIZE="${HANSARD_PAGE_SIZE:-10}"
export HANSARD_TAIL_REFETCH="${HANSARD_TAIL_REFETCH:-20}"
export HANSARD_SLEEP="${HANSARD_SLEEP:-2}"
export HANSARD_URLS_FILE="$URLS_FILE"
export HANSARD_PDFS_DIR="${HANSARD_PDFS_DIR:-hansard_pdfs}"
export HANSARD_ARIA_INPUT="${HANSARD_ARIA_INPUT:-aria2_input.txt}"
export HANSARD_ARIA_FLAGS="${HANSARD_ARIA_FLAGS:-}"
export HANSARD_CONCURRENT="${HANSARD_CONCURRENT:-3}"
export HANSARD_RATE_LIMIT="${HANSARD_RATE_LIMIT:-50000k}"

full_refetch=0
allow_shrink=0
for arg in "$@"; do
    case "$arg" in
        --full) full_refetch=1 ;;
        --allow-shrink) allow_shrink=1 ;;
        *) echo "sync: unknown flag $arg" >&2; exit 2 ;;
    esac
done

# --- flock ------------------------------------------------------------------
exec 9>"$LOCK_FILE"
if ! flock -n 9; then
    echo "sync: another sync running (lock=$LOCK_FILE)"
    exit 0
fi

START_TS="$(date +%s)"

[ "$full_refetch" -eq 1 ] && export HANSARD_FULL_REFETCH=1

# --- Stage 1: fetch_listings ------------------------------------------------
echo "sync: stage=fetch_listings"
if ! "$SCRIPT_DIR/fetch_listings.sh"; then
    echo "sync: fetch_listings failed" >&2
    exit 1
fi

# --- Stage 2: extract_pdf_urls ---------------------------------------------
echo "sync: stage=extract_pdf_urls"
if ! "$SCRIPT_DIR/extract_pdf_urls.sh"; then
    echo "sync: extract_pdf_urls failed" >&2
    exit 1
fi

# --- Shrink guard -----------------------------------------------------------
new_count="$(wc -l < "$URLS_FILE" 2>/dev/null | tr -d ' ' || echo 0)"
if [ -s "$PREV_COUNT_FILE" ]; then
    prev_count="$(tr -d ' \n' < "$PREV_COUNT_FILE")"
    if [ -n "$prev_count" ] && [ "$prev_count" -gt 0 ]; then
        threshold=$(( prev_count * 90 / 100 ))
        if [ "$new_count" -lt "$threshold" ] && [ "$allow_shrink" -ne 1 ]; then
            echo "sync: shrink guard tripped: new=$new_count prev=$prev_count threshold=$threshold" >&2
            echo "sync: re-run with --allow-shrink if this drop is intentional" >&2
            exit 1
        fi
    fi
fi

# --- Stage 3: download_pdfs -------------------------------------------------
echo "sync: stage=download_pdfs"
if ! "$SCRIPT_DIR/download_pdfs.sh"; then
    echo "sync: download_pdfs failed" >&2
    exit 1
fi

# --- Persist prev_count -----------------------------------------------------
echo "$new_count" > "$PREV_COUNT_FILE"

ELAPSED=$(( $(date +%s) - START_TS ))
echo "sync: complete urls=$new_count elapsed=${ELAPSED}s"
```

- [ ] **Step 4: Make all four scripts executable**

```bash
chmod +x download_hansard/sync.sh download_hansard/fetch_listings.sh \
         download_hansard/extract_pdf_urls.sh download_hansard/download_pdfs.sh
```

- [ ] **Step 5: Run the e2e tests, verify they pass**

```bash
bats tests/download_hansard/test_sync.bats
```

Expected: `7 tests, 0 failures`.

- [ ] **Step 6: Run the full bats suite to make sure nothing regressed**

```bash
bats tests/download_hansard/
```

Expected: all unit + integration + e2e tests green.

- [ ] **Step 7: Commit**

```bash
git add download_hansard/sync.sh tests/download_hansard/test_sync.bats
chmod +x download_hansard/*.sh
git add download_hansard/
git commit -m "Add sync.sh orchestrator with flock + shrink guard

Single entry point for the idempotent pipeline. flock-guarded
under /tmp/hansard_sync.lock; second invocation while another
is running exits 0 with a 'another sync running' log. Runs
fetch_listings -> extract_pdf_urls -> shrink_guard -> download_pdfs
in order, aborting on any non-zero. --full forces refetch of all
listing pages. --allow-shrink bypasses the 90% URL-count drop
guard. Persists pdf_urls.txt.prev_count after a successful run."
```

---

### Task 3.2: README in `download_hansard/`

- [ ] **Step 1: Create `download_hansard/README.md`**

Path: `download_hansard/README.md`

````markdown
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

## Tests

```bash
bats tests/download_hansard/
```

Requires `bats-core`, `jq`, `aria2c`, and Python 3 (fixture HTTP server).
````

- [ ] **Step 2: Commit**

```bash
git add -f download_hansard/README.md
git commit -m "Document download_hansard/ usage and pipeline shape"
```

---

### Task 3.3: Deploy to totoro and wire the cron

This is a production change on a shared server. **Each SSH-to-totoro step below requires explicit user confirmation before execution.** Do NOT batch these. Pause for "go" between every step that mutates totoro state (pull, smoke run, crontab edit). The reads (`ls`, `git status`) can be run without pausing.

- [ ] **Step 1: Confirm the totoro path with the user**

The previous spec mentioned `/tank/code/hansard/` on totoro. Confirm:

```bash
ssh totoro_ts 'ls -d /tank/code/hansard 2>/dev/null && cd /tank/code/hansard && git remote -v'
```

Expected: directory exists, remote points at the same repo we're working in. If not, ask the user where the production checkout lives.

- [ ] **Step 2: Pull the new code on totoro**

```bash
ssh totoro_ts 'cd /tank/code/hansard && git fetch && git status -sb'
```

Then, after confirming the branch:

```bash
ssh totoro_ts 'cd /tank/code/hansard && git pull --ff-only'
```

Expected: fast-forward to the master commit containing this work.

- [ ] **Step 3: Verify the scripts are present and executable**

```bash
ssh totoro_ts 'ls -l /tank/code/hansard/download_hansard/*.sh'
```

Expected: `sync.sh`, `fetch_listings.sh`, `extract_pdf_urls.sh`, `download_pdfs.sh`, `integrity_checks.sh` all present, with `x` bits on the four executable ones.

- [ ] **Step 4: Pick a log location BEFORE running sync**

Default to a user-writable location; only use `/var/log/` if you have permission to write there. Set `LOG_PATH` in the next steps from this decision:

```bash
ssh totoro_ts 'if touch /var/log/hansard_sync.log 2>/dev/null; then echo "/var/log/hansard_sync.log"; else echo "$HOME/hansard_sync.log"; fi'
```

Use whatever path that prints as `LOG_PATH` for the rest of Task 3.3. (E.g. record it as a shell variable in your local terminal, or just substitute it manually below.)

- [ ] **Step 5: PAUSE — confirm with user before smoke-run**

Tell the user the next step runs `sync.sh` against the live Vic Parliament API on totoro, with the log going to `$LOG_PATH` chosen in step 4. Wait for "go".

- [ ] **Step 6: Smoke-run sync once by hand on totoro**

This is the moment of truth — first real run against the actual API. Expect it to be a no-op (or near no-op) if totoro already has the historical scrape; if not, expect a long first run.

```bash
ssh totoro_ts "cd /tank/code/hansard/download_hansard && ./sync.sh 2>&1 | tee -a $LOG_PATH | tail -20"
```

Expected: stage logs, then `sync: complete urls=N elapsed=Ts`. Note: this will hold a flock for the duration of the run; re-running in another terminal should print "another sync running" and exit 0.

If it fails, do NOT proceed to crontab installation. Investigate the log.

- [ ] **Step 7: PAUSE — confirm with user before modifying crontab**

Tell the user the next step adds a weekly entry to totoro's crontab. Show them the exact line that will be added (substituting `$LOG_PATH`). Wait for "go".

- [ ] **Step 8: Install the weekly cron**

The cron line to add (Sunday 02:00 local, log to whatever `LOG_PATH` resolved to in Step 4):

```cron
# Weekly idempotent Hansard catch-up (Sunday 02:00 local)
0 2 * * 0 cd /tank/code/hansard/download_hansard && ./sync.sh >> $LOG_PATH 2>&1
```

Substitute `$LOG_PATH` into the cron line on the local side (the inner ssh command needs the resolved value, not the literal):

```bash
CRON_LINE="0 2 * * 0 cd /tank/code/hansard/download_hansard && ./sync.sh >> ${LOG_PATH} 2>&1"
ssh totoro_ts "crontab -l > /tmp/cron.bak 2>/dev/null || true; \
  crontab -l 2>/dev/null > /tmp/cron.new || true; \
  echo '' >> /tmp/cron.new; \
  echo '# Weekly idempotent Hansard catch-up (Sunday 02:00 local)' >> /tmp/cron.new; \
  echo '${CRON_LINE}' >> /tmp/cron.new; \
  crontab /tmp/cron.new && crontab -l | tail -3"
```

Expected output: the three new lines visible at the end of the crontab. The pre-existing crontab is preserved at `/tmp/cron.bak` so you can roll back with `ssh totoro_ts 'crontab /tmp/cron.bak'` if anything is wrong.

If the user wants a different time, edit the cron line accordingly.

- [ ] **Step 9: Final repo state — bump README at top of tree if needed**

If the top-level `README.md` documents the download pipeline, ensure it references `./sync.sh` rather than the old per-script invocation.

- [ ] **Step 10: Commit any docs follow-up**

```bash
# If anything was changed:
git add README.md
git commit -m "README: point to sync.sh as the canonical download entry point"
```

---

## Done state

- `bats tests/download_hansard/` is green.
- `./sync.sh` runs cleanly on totoro.
- Re-running `./sync.sh` immediately after a successful run does zero PDF downloads and exits 0.
- Cron entry installed for weekly catch-up.
- Spec at `docs/superpowers/specs/2026-04-27-idempotent-hansard-download-design.md` matches what was built.
