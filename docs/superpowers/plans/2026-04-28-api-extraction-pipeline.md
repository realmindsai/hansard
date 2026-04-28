# API Extraction Pipeline — Implementation Plan

> **For agentic workers:** REQUIRED: Use superpowers:subagent-driven-development (if subagents available) or superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the docling+parser+classifier pipeline with direct extraction from the Vic Parliament Hansard search API into the existing Postgres `speeches`/`speakers`/`chunks` schema.

**Architecture:** Day-by-day enumeration via paginated empty-phrase search; per-result detail page fetch; selectolax parsing into dataclasses; psycopg2 UPSERT into Postgres; on-disk HTML cache keyed by date+position; resumable via `extraction_log` table.

**Tech Stack:** Python 3.12 + uv, httpx (HTTP + cache), selectolax (HTML parsing), psycopg2 (Postgres), Click (CLI), pytest (test framework). Deps already in `[dependency-groups].dev`: `httpx>=0.28.1`, `selectolax>=0.4.7`.

**Spec:** `docs/superpowers/specs/2026-04-28-api-extraction-pipeline-design.md`

---

## Conventions used throughout

- All paths relative to repo root `/Users/dewoller/code/personal/hansard/` unless absolute.
- All Python invocations via `uv run` so they use the repo `.venv`.
- All commits use the project convention: imperative subject ≤70 chars, body explains why. Spec/plan-style commits include `Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>`.
- `git add -f` is required for files matching the aggressive `.gitignore` (e.g. `*.py`, `*.md`).
- Tests use `pytest` with the existing `pyproject.toml` config (`pythonpath=["src","."]`, `testpaths=["tests"]`).
- After each step that runs tests, the expected output is shown literally so the executor can compare.

---

## Chunk 1: Pre-flight probes + schema migration + package scaffolding

This chunk resolves the spec's three "Open Build-Time Decisions", lands the additive schema migration on totoro, and scaffolds the empty package structure with dataclasses (no behaviour yet).

### Task 1.1: Probe — pagination URL pattern + IW_BATCHSIZE

**Files:**
- Create: `explore/probes/api_pagination.sh`
- Create: `explore/probes/api_pagination_artifacts/` (directory of captured HTML)
- Create: `explore/probes/api_pagination_findings.md`

- [ ] **Step 1: Create artifact directory**

Run: `mkdir -p explore/probes/api_pagination_artifacts`

- [ ] **Step 2: Write the probe script**

```bash
#!/usr/bin/env bash
# Determine how the Hansard API exposes page 2+ of a multi-page result set,
# and whether IW_BATCHSIZE=100 is honoured.
# Captured HTML is preserved under explore/probes/api_pagination_artifacts/
# so the executor can inspect raw responses if anything looks unexpected.
set -eu
UA="Mozilla/5.0 hansard-research-probe (dewoller@gmail.com)"
ART="explore/probes/api_pagination_artifacts"
mkdir -p "$ART"

# 1. Page 1 baseline at BATCHSIZE=10 → ~309 results expected, multiple pages.
curl -fsS -G --user-agent "$UA" \
  --data-urlencode "IW_DATABASE=*" \
  --data-urlencode "IW_FILTER_CATEGORY_LIKE=59;60" \
  --data-urlencode "IW_FIELD_ADVANCE_AND=the" \
  --data-urlencode "IW_FIELD_IN_SittingYear=2024" \
  --data-urlencode "IW_FIELD_IN_SittingMonth=August" \
  --data-urlencode "IW_FIELD_IN_SittingDay=14" \
  --data-urlencode "IW_BATCHSIZE=10" \
  -o "$ART/p1_bs10.html" \
  "https://hansard.parliament.vic.gov.au/search"
UUID=$(grep -oE 'isysquery/[a-f0-9-]+' "$ART/p1_bs10.html" | head -1 | sed 's|isysquery/||' || true)
echo "page-1 UUID: ${UUID:-<not found>}"

# 2. Look for "next page" anchors in the HTML.
echo "--- candidate pagination anchors in p1_bs10.html ---"
grep -oE 'href="[^"]*"' "$ART/p1_bs10.html" | grep -iE "page|next|isysquery" | sort -u | head -30 \
  > "$ART/anchor_dump.txt"
cat "$ART/anchor_dump.txt"

# 3. Candidate A: /isysquery/<uuid>/<page>/results/
if [ -n "${UUID:-}" ]; then
  for p in 2 3; do
    curl -fsS -o "$ART/cand_path_p${p}.html" --user-agent "$UA" \
      "https://hansard.parliament.vic.gov.au/isysquery/$UUID/$p/results/" || echo "  cand path p$p failed"
    grep -oE '\b[0-9,]+\s+results?' "$ART/cand_path_p${p}.html" 2>/dev/null | head -1 || true
  done
fi

# 4. Candidate B: query-parameter pagination
for param in "IW_FIELD_TARGET=NEXT" "page=2" "IW_FIELD_PAGENO=2"; do
  safe=$(echo "$param" | tr '=' '_')
  curl -fsS -G --user-agent "$UA" \
    --data-urlencode "IW_DATABASE=*" \
    --data-urlencode "IW_FILTER_CATEGORY_LIKE=59;60" \
    --data-urlencode "IW_FIELD_ADVANCE_AND=the" \
    --data-urlencode "IW_FIELD_IN_SittingYear=2024" \
    --data-urlencode "IW_FIELD_IN_SittingMonth=August" \
    --data-urlencode "IW_FIELD_IN_SittingDay=14" \
    --data-urlencode "IW_BATCHSIZE=10" \
    --data-urlencode "$param" \
    -o "$ART/cand_q_${safe}.html" \
    "https://hansard.parliament.vic.gov.au/search" || echo "  cand $param failed"
done

# 5. BATCHSIZE=100 viability
curl -fsS -G --user-agent "$UA" \
  --data-urlencode "IW_DATABASE=*" \
  --data-urlencode "IW_FILTER_CATEGORY_LIKE=59;60" \
  --data-urlencode "IW_FIELD_ADVANCE_AND=the" \
  --data-urlencode "IW_FIELD_IN_SittingYear=2024" \
  --data-urlencode "IW_FIELD_IN_SittingMonth=August" \
  --data-urlencode "IW_FIELD_IN_SittingDay=14" \
  --data-urlencode "IW_BATCHSIZE=100" \
  -o "$ART/p1_bs100.html" \
  "https://hansard.parliament.vic.gov.au/search"

echo "--- artifact summary ---"
ls -la "$ART"
```

- [ ] **Step 3: Run the probe**

Run: `bash explore/probes/api_pagination.sh 2>&1 | tee explore/probes/api_pagination_artifacts/run_log.txt`
Expected: no `failed` lines for at least one of the candidates; `p1_bs100.html` exists.

- [ ] **Step 4: Compare result-member counts across batch sizes**

Run:
```bash
uv run python -c "
from selectolax.parser import HTMLParser
import os
art = 'explore/probes/api_pagination_artifacts'
for f in sorted(os.listdir(art)):
    if not f.endswith('.html'): continue
    h = open(f'{art}/{f}').read()
    n = len(HTMLParser(h).css('span.result-member'))
    print(f'  {f:40} result_member_count={n:>4} size={len(h):>7}')
"
```
Expected: `p1_bs10.html` shows ~10 result-member nodes; `p1_bs100.html` shows ≥50 if BATCHSIZE=100 is honoured (otherwise also ~10).

- [ ] **Step 5: Write the findings doc**

Create `explore/probes/api_pagination_findings.md` documenting:
- Which pagination form worked (path-based, query-param, or neither). Include the exact URL pattern used.
- Whether `IW_BATCHSIZE=100` was honoured (compare result-member counts from Step 4).
- Any 429 / rate-limit responses observed (`grep -i 429 explore/probes/api_pagination_artifacts/run_log.txt`).
- A one-line "decision" for the implementer: e.g. *"Use IW_BATCHSIZE=100; paginate via path /isysquery/<uuid>/<page>/results/"*.

- [ ] **Step 6: Commit**

```bash
git add -f explore/probes/api_pagination.sh \
            explore/probes/api_pagination_findings.md \
            explore/probes/api_pagination_artifacts/
git commit -m "$(cat <<'EOF'
extract: probe pagination + batchsize behaviour

Resolves two of the three open build-time decisions in the spec.
HTML artifacts preserved under api_pagination_artifacts/ for audit.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task 1.2: Pre-flight checks on totoro

**Files:**
- Create: `explore/probes/preflight_checklist.txt` (committed evidence that gates passed)

- [ ] **Step 1: Confirm disk space**

Run:
```bash
ssh totoro 'df -h /tank | tail -1' | tee -a explore/probes/preflight_checklist.txt
```
Expected: `Avail` ≥ 50G.

- [ ] **Step 2: Confirm chunks→speeches FK has ON DELETE CASCADE**

Run:
```bash
ssh totoro 'PGPASSWORD=hansard_dev psql -h localhost -p 5433 -U hansard_svc -d hansard -c "\d chunks"' 2>&1 \
  | grep -A1 fkey | tee -a explore/probes/preflight_checklist.txt
```
Expected output contains: `"chunks_speech_id_fkey" FOREIGN KEY (speech_id) REFERENCES speeches(id) ON DELETE CASCADE`.

- [ ] **Step 3: Take backup (date-stamped to today's date)**

Run on totoro. The backup filename uses today's date for clarity if the migration spans multiple days; the spec's reference to `backup_pre_extract_2026-04-28.sql` is the canonical name from spec authoring day, but any earlier-or-equal date is acceptable for rollback.

```bash
TODAY=$(date -I)
ssh totoro "cd /tank/code/hansard && PGPASSWORD=hansard_dev pg_dump -h localhost -p 5433 -U hansard_svc -d hansard \
  --table=speeches --table=speakers --table=chunks \
  --file=backup_pre_extract_${TODAY}.sql && ls -lh backup_pre_extract_${TODAY}.sql && \
  sha256sum backup_pre_extract_${TODAY}.sql" | tee -a explore/probes/preflight_checklist.txt
```
Expected: file size > 100 MB; sha256 line recorded for audit.

- [ ] **Step 4: Verify backup is restorable (smoke test, do not actually restore)**

Run on totoro:
```bash
TODAY=$(date -I)
ssh totoro "cd /tank/code/hansard && head -c 4096 backup_pre_extract_${TODAY}.sql | grep -E '^(CREATE TABLE|COPY)' | head -5" \
  | tee -a explore/probes/preflight_checklist.txt
```
Expected: at least one `CREATE TABLE` line for speeches and one `COPY speeches` (or similar) line.

- [ ] **Step 5: Commit the checklist**

```bash
git add -f explore/probes/preflight_checklist.txt
git commit -m "extract: pre-flight checks on totoro pass

Disk space, FK cascade, and backup verified. Backup sha256 recorded.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

### Task 1.3: Schema migration

**Files:**
- Create: `web/db/migrations/` (directory; may not yet exist)
- Create: `web/db/migrations/001_api_extraction_schema.sql`

- [ ] **Step 0: Create migrations directory if needed**

Run: `mkdir -p web/db/migrations && ssh totoro 'mkdir -p /tank/code/hansard/web/db/migrations'`

- [ ] **Step 1: Write the migration**

```sql
-- web/db/migrations/001_api_extraction_schema.sql
-- Idempotent additive schema for API-extraction pipeline.
-- Phase 1a step 1 of docs/superpowers/specs/2026-04-28-api-extraction-pipeline-design.md
BEGIN;

-- speeches: enrich with API-derived fields
ALTER TABLE speeches
    ADD COLUMN IF NOT EXISTS api_uuid           TEXT,
    ADD COLUMN IF NOT EXISTS api_doc_index      INTEGER,
    ADD COLUMN IF NOT EXISTS speaker_formal     TEXT,
    ADD COLUMN IF NOT EXISTS speaker_party      TEXT,
    ADD COLUMN IF NOT EXISTS speaker_electorate TEXT,
    ADD COLUMN IF NOT EXISTS house              TEXT,
    ADD COLUMN IF NOT EXISTS time_of_day        TEXT,
    ADD COLUMN IF NOT EXISTS activity_type      TEXT,
    ADD COLUMN IF NOT EXISTS debate_title       TEXT,
    ADD COLUMN IF NOT EXISTS external_url       TEXT,
    ADD COLUMN IF NOT EXISTS pdf_url            TEXT,
    ADD COLUMN IF NOT EXISTS raw_html_path      TEXT,
    ADD COLUMN IF NOT EXISTS fetched_at         TIMESTAMPTZ;

-- speeches.source_method: mark legacy rows BEFORE setting the new default
ALTER TABLE speeches ADD COLUMN IF NOT EXISTS source_method TEXT;
UPDATE speeches SET source_method = 'sqlite_migration_legacy' WHERE source_method IS NULL;
ALTER TABLE speeches ALTER COLUMN source_method SET DEFAULT 'api';

-- stable identity for idempotent upsert (only api-sourced rows)
CREATE UNIQUE INDEX IF NOT EXISTS uq_speeches_date_position
    ON speeches (date, sequence_id) WHERE source_method = 'api';

-- speakers: enrich
ALTER TABLE speakers
    ADD COLUMN IF NOT EXISTS formal_name TEXT,
    ADD COLUMN IF NOT EXISTS party       TEXT,
    ADD COLUMN IF NOT EXISTS electorate  TEXT,
    ADD COLUMN IF NOT EXISTS houses      TEXT[];

-- resume + audit table
CREATE TABLE IF NOT EXISTS extraction_log (
    sitting_date     DATE PRIMARY KEY,
    enumerated_at    TIMESTAMPTZ,
    pages_total      INTEGER,
    speech_count     INTEGER,
    detail_fetched   INTEGER,
    completed        BOOLEAN DEFAULT FALSE,
    last_error       TEXT,
    last_attempt_at  TIMESTAMPTZ,
    attempt_count    INTEGER DEFAULT 0
);

COMMIT;
```

- [ ] **Step 2: Apply migration on totoro**

Run:
```bash
scp web/db/migrations/001_api_extraction_schema.sql totoro:/tank/code/hansard/web/db/migrations/
ssh totoro 'PGPASSWORD=hansard_dev psql -h localhost -p 5433 -U hansard_svc -d hansard \
  -f /tank/code/hansard/web/db/migrations/001_api_extraction_schema.sql'
```
Expected: `BEGIN`, several `ALTER TABLE`/`CREATE INDEX`/`CREATE TABLE` lines, `COMMIT`. No errors.

- [ ] **Step 3: Verify migration**

Run:
```bash
ssh totoro 'PGPASSWORD=hansard_dev psql -h localhost -p 5433 -U hansard_svc -d hansard <<SQL
SELECT
  (SELECT count(*) FROM speeches WHERE source_method = '\''sqlite_migration_legacy'\'') AS legacy_count,
  (SELECT count(*) FROM speeches WHERE source_method = '\''api'\'')                     AS api_count,
  (SELECT count(*) FROM speeches WHERE source_method IS NULL)                           AS null_count;
\d extraction_log
SQL'
```
Expected:
- `legacy_count` ≥ 200000 and ≤ 220000 (currently 212,502 — the precise count, but treat ±10k as the verification band).
- `api_count = 0`.
- `null_count = 0` (the migration backfilled every existing row).
- `\d extraction_log` shows all 9 columns: `sitting_date, enumerated_at, pages_total, speech_count, detail_fetched, completed, last_error, last_attempt_at, attempt_count`.

If `null_count > 0` or `legacy_count` is outside the band, STOP and investigate before continuing.

- [ ] **Step 4: Commit migration file**

```bash
git add -f web/db/migrations/001_api_extraction_schema.sql
git commit -m "extract: schema migration adds API columns + extraction_log

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

### Task 1.4: Package scaffolding

**Files:**
- Create: `src/hansard/extract/__init__.py`
- Create: `src/hansard/extract/models.py`
- Create: `tests/extract/__init__.py`
- Create: `tests/extract/test_models.py`

- [ ] **Step 1: Write the failing test for SpeechRef + SpeechDetail dataclasses**

```python
# tests/extract/test_models.py
"""Dataclass round-trip and field defaults."""
from datetime import date

from hansard.extract.models import SpeechRef, SpeechDetail


def test_speech_ref_required_fields():
    r = SpeechRef(
        api_uuid="abc-123", api_doc_index=1, sequence_id=1,
        house="Legislative Council", speaker_name="David Davis",
        speaker_party="LIB", activity_type="Budget papers 2024–25",
        debate_title="DEPARTMENT OF TREASURY AND FINANCE",
        pdf_url="https://example.com/x.pdf",
        sitting_date=date(2024, 8, 14),
    )
    assert r.api_uuid == "abc-123"
    assert r.sequence_id == 1
    assert r.sitting_date == date(2024, 8, 14)


def test_speech_detail_required_fields():
    d = SpeechDetail(
        body_text="Today I want to draw attention...",
        speaker_formal="David DAVIS",
        speaker_electorate="Southern Metropolitan",
        time_of_day="17:17",
    )
    assert d.body_text.startswith("Today")
    assert d.speaker_formal == "David DAVIS"


def test_speech_detail_optional_fields_default_empty():
    """Detail pages may lack time_of_day or electorate."""
    d = SpeechDetail(
        body_text="Some procedural text.",
        speaker_formal="",
        speaker_electorate="",
        time_of_day="",
    )
    assert d.time_of_day == ""
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/extract/test_models.py -v`
Expected: `ModuleNotFoundError: No module named 'hansard.extract'`

- [ ] **Step 3: Create empty package + dataclasses**

```python
# src/hansard/extract/__init__.py
"""API extraction pipeline. See docs/superpowers/specs/2026-04-28-api-extraction-pipeline-design.md."""
```

```python
# src/hansard/extract/models.py
"""Dataclasses for API extraction. See spec section 'Extraction Internals'."""
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class SpeechRef:
    """Reference to one indexed speech turn from a search-result page.

    sequence_id is assigned by the orchestrator (1-indexed running counter
    across all enum pages of the day), NOT by the parser.
    """
    api_uuid: str
    api_doc_index: int
    sequence_id: int
    house: str
    speaker_name: str
    speaker_party: str
    activity_type: str
    debate_title: str
    pdf_url: str
    sitting_date: date


@dataclass(frozen=True)
class SpeechDetail:
    """Fields parsed from a /isysquery/<uuid>/<n>/doc/ detail page."""
    body_text: str
    speaker_formal: str
    speaker_electorate: str
    time_of_day: str
```

```python
# tests/extract/__init__.py
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/extract/test_models.py -v`
Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
git add -f src/hansard/extract/__init__.py src/hansard/extract/models.py \
            tests/extract/__init__.py tests/extract/test_models.py
git commit -m "extract: scaffold package with SpeechRef + SpeechDetail dataclasses

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

## Chunk 2: HTTP client with cache, rate limiter, retries

This chunk delivers `HansardClient`, the lone HTTP component every other module talks to. The contract: `get_cached(cache_key, params) -> str` returns HTML, hitting disk cache when possible and the network otherwise, never exceeding the configured rate limit, retrying transient failures, and writing cache files atomically.

**Single responsibility:** turning a `(cache_key, params)` tuple into an HTML string. Nothing about parsing, nothing about Postgres, nothing about which dates to fetch.

### Task 2.1: Token-bucket rate limiter

**Files:**
- Create: `src/hansard/extract/client.py` (initial: only the rate limiter)
- Create: `tests/extract/test_client.py`

The rate limiter is the trickiest piece to test, so it lands first as a small isolated class.

- [ ] **Step 1: Write failing test**

```python
# tests/extract/test_client.py
"""HansardClient tests: rate limiter, cache, fetch, retries."""
import time

from hansard.extract.client import TokenBucket


def test_token_bucket_initial_capacity_full():
    """A new bucket starts full."""
    b = TokenBucket(rate_per_sec=5, capacity=5)
    # 5 immediate consume() calls succeed without blocking.
    start = time.monotonic()
    for _ in range(5):
        b.consume()
    elapsed = time.monotonic() - start
    assert elapsed < 0.05, f"5 immediate consumes took {elapsed:.3f}s, expected <0.05"


def test_token_bucket_refill_blocks_until_token_available():
    """The 6th consume on a 5-cap bucket at 5 rps blocks ~0.2s for refill."""
    b = TokenBucket(rate_per_sec=5, capacity=5)
    for _ in range(5):
        b.consume()
    start = time.monotonic()
    b.consume()
    elapsed = time.monotonic() - start
    # 1 token at 5 rps = 0.2s wait. Wide window for slow CI / GIL contention.
    assert 0.15 < elapsed < 0.8, f"6th consume took {elapsed:.3f}s, expected 0.15–0.8"


def test_token_bucket_thread_safe():
    """Concurrent consumers share the bucket; total wall-clock respects rate."""
    import threading
    b = TokenBucket(rate_per_sec=10, capacity=2)
    start = time.monotonic()
    threads = [threading.Thread(target=b.consume) for _ in range(10)]
    for t in threads: t.start()
    for t in threads: t.join()
    elapsed = time.monotonic() - start
    # 10 tokens at 10 rps with cap 2 = first 2 free, then 8 more at 0.1s each ≈ 0.8s nominal.
    # Wide window for scheduler jitter on loaded CI.
    assert 0.5 < elapsed < 2.0, f"10 concurrent consumes took {elapsed:.3f}s, expected 0.5–2.0"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/extract/test_client.py -v`
Expected: `ImportError: cannot import name 'TokenBucket' from 'hansard.extract.client'` (the module doesn't exist yet).

- [ ] **Step 3: Implement TokenBucket**

Critical: the `while True` must enclose `with self._lock:` (not the other way around). Holding the lock during `time.sleep` deadlocks all other consumers.

```python
# src/hansard/extract/client.py
"""HTTP client with on-disk cache, rate limiter, and retries."""
from __future__ import annotations

import threading
import time


class TokenBucket:
    """Thread-safe token-bucket rate limiter.

    consume() blocks until a token is available, then atomically
    deducts one. Intended to be shared across worker threads.
    """

    def __init__(self, rate_per_sec: float, capacity: float | None = None):
        self.rate = float(rate_per_sec)
        self.capacity = float(capacity if capacity is not None else rate_per_sec)
        self._tokens = self.capacity
        self._last_refill = time.monotonic()
        self._lock = threading.Lock()

    def consume(self, n: float = 1.0) -> None:
        while True:
            with self._lock:
                now = time.monotonic()
                self._tokens = min(
                    self.capacity,
                    self._tokens + (now - self._last_refill) * self.rate,
                )
                self._last_refill = now
                if self._tokens >= n:
                    self._tokens -= n
                    return
                wait = (n - self._tokens) / self.rate
            time.sleep(wait)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/extract/test_client.py -v`
Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
git add -f src/hansard/extract/client.py tests/extract/test_client.py
git commit -m "extract: add token-bucket rate limiter

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

### Task 2.2: HansardClient cache layer (no network)

**Files:**
- Modify: `src/hansard/extract/client.py` (append)
- Modify: `tests/extract/test_client.py` (append)

The cache layer is testable without any network: write a file, fetch it, get the contents back.

- [ ] **Step 1: Write failing tests**

Append to `tests/extract/test_client.py`:

```python
import pytest
from pathlib import Path

from hansard.extract.client import HansardClient


@pytest.fixture
def cache_dir(tmp_path):
    return tmp_path / "cache"


def test_cache_hit_returns_disk_contents_without_network(cache_dir):
    """offline=True asserts no network call ever happens; cache hit must return disk."""
    cache_dir.mkdir()
    target = cache_dir / "enum" / "2024-08-14_p01.html"
    target.parent.mkdir(parents=True)
    target.write_text("<html>cached</html>", encoding="utf-8")

    client = HansardClient(cache_dir=cache_dir, offline=True, sleep_s=0)
    out = client.get_cached("enum/2024-08-14_p01.html", params={"x": "y"})
    assert out == "<html>cached</html>"


def test_offline_mode_raises_on_cache_miss(cache_dir):
    """offline=True with no cached file must raise — never reaches the network."""
    cache_dir.mkdir()
    client = HansardClient(cache_dir=cache_dir, offline=True, sleep_s=0)
    with pytest.raises(RuntimeError, match="cache miss"):
        client.get_cached("detail/missing.html", params={})


def test_cache_key_path_traversal_blocked(cache_dir):
    """A cache_key that escapes cache_dir must raise — not write outside the cache."""
    cache_dir.mkdir()
    client = HansardClient(cache_dir=cache_dir, offline=True, sleep_s=0)
    with pytest.raises(ValueError, match="outside cache_dir"):
        client.get_cached("../../etc/foo.html", params={})


def test_cache_miss_writes_atomically(cache_dir):
    """A cache miss writes via tmp+rename; verify no .tmp file remains on success."""
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>fetched</html>")

    transport = httpx.MockTransport(handler)
    client = HansardClient(cache_dir=cache_dir, transport=transport, sleep_s=0)
    out = client.get_cached("detail/2024-08-14/001.html", params={"q": "x"})
    assert out == "<html>fetched</html>"
    cached = cache_dir / "detail" / "2024-08-14" / "001.html"
    assert cached.read_text("utf-8") == "<html>fetched</html>"
    assert not list(cache_dir.rglob("*.tmp"))


def test_constructor_cleans_stale_tmp_files(cache_dir):
    """A leftover .tmp from a crashed prior run must be removed on construction."""
    cache_dir.mkdir()
    (cache_dir / "detail" / "2024-08-14").mkdir(parents=True)
    stale = cache_dir / "detail" / "2024-08-14" / "001.html.tmp"
    stale.write_text("partial garbage")

    HansardClient(cache_dir=cache_dir, offline=True, sleep_s=0)
    assert not stale.exists()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/extract/test_client.py::test_cache_hit_returns_disk_contents_without_network tests/extract/test_client.py::test_cache_miss_writes_atomically -v`
Expected: `ImportError: cannot import name 'HansardClient' from 'hansard.extract.client'`

- [ ] **Step 3: Implement HansardClient (cache + fetch only — no retry yet)**

Append to `src/hansard/extract/client.py`:

```python
import logging
import os
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)


class HansardClient:
    """HTTP client over the Vic Parliament Hansard search API.

    All responses cached to disk under ``cache_dir`` keyed by caller-supplied
    relative paths (``"enum/2024-08-14_p01.html"`` etc.). Cache hits never
    touch the network or consume rate-limit tokens. Cache writes are atomic
    (tmp + rename) so a crash mid-write never leaves a half-file.

    Pass ``offline=True`` to forbid all network calls — used by tests that
    assert cache-only behaviour, and by callers that want to fail loudly
    rather than fetch.
    """

    BASE_URL = "https://hansard.parliament.vic.gov.au/search"
    DEFAULT_USER_AGENT = "hansard-extract/1.0 (dewoller@gmail.com)"

    def __init__(
        self,
        cache_dir: Path,
        sleep_s: float = 1.0,
        timeout_s: float = 30.0,
        transport: httpx.BaseTransport | None = None,
        offline: bool = False,
        user_agent: str = DEFAULT_USER_AGENT,
        rate: TokenBucket | None = None,
    ):
        self.cache_dir = Path(cache_dir).resolve()
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.sleep_s = sleep_s
        self.timeout_s = timeout_s
        self.user_agent = user_agent
        self.rate = rate or TokenBucket(rate_per_sec=5.0)
        self.offline = offline
        self._explicit_transport = transport
        self._client: httpx.Client | None = None
        self._cleanup_stale_tmp()

    def _cleanup_stale_tmp(self) -> None:
        """Remove any *.tmp files left over from a crashed prior run."""
        for tmp in self.cache_dir.rglob("*.tmp"):
            try:
                tmp.unlink()
                logger.warning("removed stale cache tmpfile: %s", tmp)
            except OSError:
                pass

    def _ensure_client(self) -> httpx.Client:
        if self._client is None:
            kwargs: dict = {"headers": {"User-Agent": self.user_agent}, "timeout": self.timeout_s}
            if self._explicit_transport is not None:
                kwargs["transport"] = self._explicit_transport
            self._client = httpx.Client(**kwargs)
        return self._client

    def _resolve_cache_target(self, cache_key: str) -> Path:
        """Join cache_key onto cache_dir and verify the result stays inside."""
        target = (self.cache_dir / cache_key).resolve()
        try:
            target.relative_to(self.cache_dir)
        except ValueError:
            raise ValueError(f"cache_key {cache_key!r} resolves outside cache_dir")
        return target

    def get_cached(self, cache_key: str, params: dict) -> str:
        target = self._resolve_cache_target(cache_key)
        if target.exists():
            return target.read_text("utf-8", errors="replace")
        if self.offline:
            raise RuntimeError(f"cache miss for {cache_key} and offline=True")
        target.parent.mkdir(parents=True, exist_ok=True)
        self.rate.consume()
        client = self._ensure_client()
        r = client.get(self.BASE_URL, params=params)
        r.raise_for_status()
        body = r.text
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(body, encoding="utf-8")
        os.replace(tmp, target)
        if self.sleep_s > 0:
            time.sleep(self.sleep_s)
        return body
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/extract/test_client.py -v`
Expected: 8 passed (3 from 2.1 + 5 new).

- [ ] **Step 5: Commit**

```bash
git add -f src/hansard/extract/client.py tests/extract/test_client.py
git commit -m "extract: HansardClient cache layer with atomic writes

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

### Task 2.3: Retries with exponential backoff + 429 handling

**Files:**
- Modify: `src/hansard/extract/client.py`
- Modify: `tests/extract/test_client.py` (append)

- [ ] **Step 1: Write failing tests**

Append to `tests/extract/test_client.py`:

```python
def test_retry_on_5xx_then_succeeds(cache_dir):
    """Server returns 503 twice, then 200; client succeeds with the 200 body."""
    import httpx
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(503, text="busy")
        return httpx.Response(200, text="ok")

    transport = httpx.MockTransport(handler)
    client = HansardClient(cache_dir=cache_dir, transport=transport, sleep_s=0,
                           rate=TokenBucket(rate_per_sec=1000),  # don't slow tests
                           backoff_base_s=0.001)  # tight backoff for the test
    out = client.get_cached("enum/x.html", params={})
    assert out == "ok"
    assert calls["n"] == 3


def test_retry_exhausts_then_raises(cache_dir):
    """After max_retries failures, get_cached raises."""
    import httpx
    transport = httpx.MockTransport(lambda r: httpx.Response(503, text="still busy"))
    client = HansardClient(cache_dir=cache_dir, transport=transport, sleep_s=0,
                           max_retries=2, backoff_base_s=0.001,
                           rate=TokenBucket(rate_per_sec=1000))
    with pytest.raises(httpx.HTTPStatusError):
        client.get_cached("enum/y.html", params={})


def test_429_triggers_retry_with_warning(cache_dir, caplog):
    """429 is retried (with backoff) and emits a warning so operators see throttling."""
    import logging
    import httpx
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(200, text="ok") if calls["n"] >= 2 else httpx.Response(429, text="slow down")

    transport = httpx.MockTransport(handler)
    client = HansardClient(cache_dir=cache_dir, transport=transport, sleep_s=0,
                           backoff_base_s=0.001,
                           rate=TokenBucket(rate_per_sec=1000))
    with caplog.at_level(logging.WARNING):
        out = client.get_cached("enum/z.html", params={})
    assert out == "ok"
    assert any("429" in r.getMessage() for r in caplog.records)


def test_429_honours_retry_after_header(cache_dir):
    """If 429 includes Retry-After, sleep that many seconds before retry."""
    import httpx
    calls = {"n": 0, "first_t": None, "second_t": None}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            calls["first_t"] = time.monotonic()
            return httpx.Response(429, text="slow down", headers={"Retry-After": "1"})
        calls["second_t"] = time.monotonic()
        return httpx.Response(200, text="ok")

    transport = httpx.MockTransport(handler)
    client = HansardClient(cache_dir=cache_dir, transport=transport, sleep_s=0,
                           backoff_base_s=0.001,  # tiny so we know 1s came from header
                           rate=TokenBucket(rate_per_sec=1000))
    out = client.get_cached("enum/z.html", params={})
    assert out == "ok"
    gap = calls["second_t"] - calls["first_t"]
    assert 0.9 < gap < 1.5, f"expected ~1s gap from Retry-After, got {gap:.3f}s"


def test_4xx_other_does_not_retry(cache_dir):
    """A 404 is permanent; client raises immediately without retry."""
    import httpx
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(404, text="not found")

    transport = httpx.MockTransport(handler)
    client = HansardClient(cache_dir=cache_dir, transport=transport, sleep_s=0,
                           max_retries=5, backoff_base_s=0.001,
                           rate=TokenBucket(rate_per_sec=1000))
    with pytest.raises(httpx.HTTPStatusError):
        client.get_cached("enum/missing.html", params={})
    assert calls["n"] == 1, f"expected 1 call (no retry on 404), got {calls['n']}"


def test_on_throttle_callback_fires_on_429(cache_dir):
    """The orchestrator hooks on_throttle to halve worker count; verify it fires."""
    import httpx
    fired: list[int] = []

    def handler(request):
        return httpx.Response(429, text="slow down")

    transport = httpx.MockTransport(handler)
    client = HansardClient(
        cache_dir=cache_dir, transport=transport, sleep_s=0,
        max_retries=0,                      # don't retry; just fire callback once
        backoff_base_s=0.001,
        rate=TokenBucket(rate_per_sec=1000),
        on_throttle=lambda: fired.append(1),
    )
    with pytest.raises(httpx.HTTPStatusError):
        client.get_cached("enum/q.html", params={})
    assert fired == [1], f"on_throttle should fire exactly once on 429, got {fired}"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/extract/test_client.py -k "retry or 429 or 4xx or throttle" -v`
Expected: failures because `HansardClient.__init__` doesn't accept `max_retries`, `backoff_base_s`, or `on_throttle`.

- [ ] **Step 3: Implement retries**

Use the Edit tool (don't naively append) to update `src/hansard/extract/client.py`. There are two changes:

**a) Update the `__init__` signature** to add `max_retries`, `backoff_base_s`, `on_throttle`. Also add `from collections.abc import Callable` to the import block at the top of `client.py`.

```python
    def __init__(
        self,
        cache_dir: Path,
        sleep_s: float = 1.0,
        timeout_s: float = 30.0,
        transport: httpx.BaseTransport | None = None,
        offline: bool = False,
        user_agent: str = DEFAULT_USER_AGENT,
        rate: TokenBucket | None = None,
        max_retries: int = 3,
        backoff_base_s: float = 1.0,
        on_throttle: Callable[[], None] | None = None,
    ):
        self.cache_dir = Path(cache_dir).resolve()
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.sleep_s = sleep_s
        self.timeout_s = timeout_s
        self.user_agent = user_agent
        self.rate = rate or TokenBucket(rate_per_sec=5.0)
        self.offline = offline
        self.max_retries = max_retries
        self.backoff_base_s = backoff_base_s
        self.on_throttle = on_throttle
        self._explicit_transport = transport
        self._client: httpx.Client | None = None
        self._cleanup_stale_tmp()
```

**b) Add `_is_retryable` and `_fetch_with_retry`, and update `get_cached` to use them:**

```python
    @staticmethod
    def _is_retryable(exc: Exception) -> bool:
        if isinstance(exc, httpx.TransportError):
            return True
        if isinstance(exc, httpx.HTTPStatusError):
            code = exc.response.status_code
            return code == 429 or code >= 500
        return False

    def _fetch_with_retry(self, params: dict) -> str:
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                self.rate.consume()
                client = self._ensure_client()
                r = client.get(self.BASE_URL, params=params)
                if r.status_code == 429:
                    logger.warning(
                        "429 from upstream on attempt %d; backing off", attempt + 1
                    )
                    if self.on_throttle is not None:
                        self.on_throttle()
                    raise httpx.HTTPStatusError(
                        "rate limited", request=r.request, response=r
                    )
                r.raise_for_status()
                return r.text
            except (httpx.TransportError, httpx.HTTPStatusError) as e:
                last_exc = e
                if not self._is_retryable(e):
                    raise
                if attempt < self.max_retries:
                    # Honour Retry-After if upstream sent one, else exponential backoff.
                    wait = self.backoff_base_s * (2 ** attempt)
                    if isinstance(e, httpx.HTTPStatusError):
                        ra = e.response.headers.get("Retry-After")
                        if ra and ra.isdigit():
                            wait = float(ra)
                    time.sleep(wait)
                    continue
                raise
        assert last_exc is not None  # unreachable
        raise last_exc

    def get_cached(self, cache_key: str, params: dict) -> str:
        target = self._resolve_cache_target(cache_key)
        if target.exists():
            return target.read_text("utf-8", errors="replace")
        if self.offline:
            raise RuntimeError(f"cache miss for {cache_key} and offline=True")
        target.parent.mkdir(parents=True, exist_ok=True)
        body = self._fetch_with_retry(params)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(body, encoding="utf-8")
        os.replace(tmp, target)
        if self.sleep_s > 0:
            time.sleep(self.sleep_s)
        return body
```

(Note: the `on_throttle` callback exists so the orchestrator — which manages the worker pool — can react to 429 by halving concurrency. The client itself doesn't manage workers; it just notifies. Wired up in Chunk 5.)

- [ ] **Step 4: Run all client tests**

Run: `uv run pytest tests/extract/test_client.py -v`
Expected: 14 passed (3 from 2.1 + 5 from 2.2 + 6 from 2.3).

- [ ] **Step 5: Commit**

```bash
git add -f src/hansard/extract/client.py tests/extract/test_client.py
git commit -m "extract: HansardClient retries + 429 backoff + Retry-After

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

### Task 2.4: Cache invalidation helper

**Files:**
- Modify: `src/hansard/extract/client.py` (append)
- Modify: `tests/extract/test_client.py` (append)

A small helper to invalidate one date's cache so the orchestrator can offer `reset-day` semantics later.

- [ ] **Step 1: Write failing test**

Append to `tests/extract/test_client.py`:

```python
def test_invalidate_date_removes_enum_and_detail_files(cache_dir):
    """invalidate_date(date) deletes enum/<date>_*.html and detail/<date>/*.html."""
    cache_dir.mkdir()
    (cache_dir / "enum").mkdir()
    (cache_dir / "enum" / "2024-08-14_p01.html").write_text("a")
    (cache_dir / "enum" / "2024-08-14_p02.html").write_text("b")
    (cache_dir / "enum" / "2024-08-15_p01.html").write_text("c")  # different date — must be kept
    (cache_dir / "detail" / "2024-08-14").mkdir(parents=True)
    (cache_dir / "detail" / "2024-08-14" / "001.html").write_text("x")
    (cache_dir / "detail" / "2024-08-15").mkdir()
    (cache_dir / "detail" / "2024-08-15" / "001.html").write_text("y")

    from datetime import date as date_t
    client = HansardClient(cache_dir=cache_dir, transport=None, sleep_s=0)
    client.invalidate_date(date_t(2024, 8, 14))

    assert not (cache_dir / "enum" / "2024-08-14_p01.html").exists()
    assert not (cache_dir / "enum" / "2024-08-14_p02.html").exists()
    assert (cache_dir / "enum" / "2024-08-15_p01.html").exists()
    assert not (cache_dir / "detail" / "2024-08-14").exists()
    assert (cache_dir / "detail" / "2024-08-15" / "001.html").exists()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/extract/test_client.py::test_invalidate_date_removes_enum_and_detail_files -v`
Expected: `AttributeError: 'HansardClient' object has no attribute 'invalidate_date'`.

- [ ] **Step 3: Implement invalidate_date**

Two edits required (use the Edit tool, not raw append):

**a) Add imports near the top of `src/hansard/extract/client.py`** (after the existing `import os` line):

```python
import shutil
from datetime import date
```

**b) Add `invalidate_date` as a new method on `HansardClient`** (immediately after `get_cached`, with consistent indentation):

```python
    def invalidate_date(self, sitting_date: date) -> None:
        """Remove all cached enum + detail files for a sitting date.

        After this, the next get_cached() for that date will hit the network.
        """
        iso = sitting_date.isoformat()
        enum_dir = self.cache_dir / "enum"
        if enum_dir.is_dir():
            for f in enum_dir.glob(f"{iso}_*.html"):
                f.unlink()
        detail_day = self.cache_dir / "detail" / iso
        if detail_day.is_dir():
            shutil.rmtree(detail_day)
```

If the executor uses raw text append instead of Edit, the method definition will land at module scope after a top-level statement and produce a `SyntaxError`. Always use Edit to insert into the class body.

- [ ] **Step 4: Run all client tests**

Run: `uv run pytest tests/extract/test_client.py -v`
Expected: 15 passed (14 from prior tasks + 1 new).

- [ ] **Step 5: Commit**

```bash
git add -f src/hansard/extract/client.py tests/extract/test_client.py
git commit -m "extract: HansardClient.invalidate_date for selective re-fetch

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

## Chunk 3: Parsers (enum + detail) with cached HTML fixtures

`parser.py` turns cached HTML strings into `SpeechRef` lists and `SpeechDetail` objects. Pure functions over strings — no I/O, no Postgres, no rate limiting. Trivially testable from pinned fixtures.

The fixtures are real HTML captured during the probe phase. They live under `tests/extract/fixtures/` and are committed to the repo (force-added through `.gitignore`) so the tests are reproducible without hitting the network.

### Task 3.1: Capture parser fixtures

**Files:**
- Create: `tests/extract/fixtures/enum_2024-08-14_p01_bs10.html` (busy sitting day, 10 results)
- Create: `tests/extract/fixtures/enum_no_results.html` (date with no sitting)
- Create: `tests/extract/fixtures/detail_davis_council.html` (Council, with electorate + time)
- Create: `tests/extract/fixtures/README.md` (provenance for each fixture)

- [ ] **Step 1: Reuse cached probe HTML**

The pagination probe (Task 1.1) wrote `explore/probes/api_pagination_artifacts/p1_bs10.html` for the 2024-08-14 sitting day. The earlier-stage probes also produced detail HTML. Copy them into the fixtures directory and rename to be self-describing.

```bash
mkdir -p tests/extract/fixtures
cp explore/probes/api_pagination_artifacts/p1_bs10.html tests/extract/fixtures/enum_2024-08-14_p01_bs10.html
# detail_davis_council.html captured during the brainstorming probe — re-fetch one if not present:
if [ ! -f tests/extract/fixtures/detail_davis_council.html ]; then
  UA="Mozilla/5.0 hansard-research-probe (dewoller@gmail.com)"
  curl -fsS -G --user-agent "$UA" -c /tmp/jar.txt \
    --data-urlencode "IW_DATABASE=*" --data-urlencode "IW_FILTER_CATEGORY_LIKE=59;60" \
    --data-urlencode "IW_FIELD_ADVANCE_PHRASE=transitioning from coal to gas can now reduce our carbon footprint" \
    --data-urlencode "IW_BATCHSIZE=10" \
    -o /tmp/search_for_detail.html "https://hansard.parliament.vic.gov.au/search"
  UUID=$(grep -oE 'isysquery/[a-f0-9-]+' /tmp/search_for_detail.html | head -1 | sed 's|isysquery/||')
  curl -fsS --user-agent "$UA" -b /tmp/jar.txt \
    "https://hansard.parliament.vic.gov.au/isysquery/$UUID/1/doc/" \
    -o tests/extract/fixtures/detail_davis_council.html
fi
```

- [ ] **Step 2: Capture a no-results fixture**

```bash
UA="Mozilla/5.0 hansard-research-probe (dewoller@gmail.com)"
curl -fsS -G --user-agent "$UA" \
  --data-urlencode "IW_DATABASE=*" --data-urlencode "IW_FILTER_CATEGORY_LIKE=59;60" \
  --data-urlencode "IW_FIELD_ADVANCE_AND=the" \
  --data-urlencode "IW_FIELD_IN_SittingYear=2024" --data-urlencode "IW_FIELD_IN_SittingMonth=December" \
  --data-urlencode "IW_FIELD_IN_SittingDay=25" \
  -o tests/extract/fixtures/enum_no_results.html \
  "https://hansard.parliament.vic.gov.au/search"
grep -c "No results" tests/extract/fixtures/enum_no_results.html
```
Expected: count ≥ 1 (string "No results" present in the page).

- [ ] **Step 3: Write the fixtures README**

```markdown
# tests/extract/fixtures — provenance

| File | Source | Captured |
|------|--------|----------|
| enum_2024-08-14_p01_bs10.html | empty-phrase + date(2024-08-14) + IW_BATCHSIZE=10 | 2026-04-28 |
| enum_no_results.html          | empty-phrase + date(2024-12-25) (no sitting)    | 2026-04-28 |
| detail_davis_council.html     | /isysquery/<uuid>/1/doc/ for the David Davis "transitioning from coal to gas" speech (Council, 14/08/2024) | 2026-04-28 |

If the upstream HTML structure changes (e.g. site redesign), re-capture by following the curl commands in plan Task 3.1.
```

- [ ] **Step 4: Commit fixtures**

```bash
git add -f tests/extract/fixtures/
git commit -m "extract: pin HTML parser fixtures captured from live API

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

### Task 3.2: parse_enum_page

**Files:**
- Create: `src/hansard/extract/parser.py`
- Create: `tests/extract/test_parser_enum.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/extract/test_parser_enum.py
"""Parser tests for enumeration (search-result) pages."""
from datetime import date
from pathlib import Path

import pytest

from hansard.extract.parser import parse_enum_page

FIX = Path(__file__).parent / "fixtures"


def test_busy_day_returns_speech_refs():
    html = (FIX / "enum_2024-08-14_p01_bs10.html").read_text("utf-8")
    refs = parse_enum_page(html, sitting_date=date(2024, 8, 14), starting_sequence_id=1)
    # The fixture is a BATCHSIZE=10 page; expect ~10 result rows.
    assert 5 <= len(refs) <= 12, f"expected ~10 refs, got {len(refs)}"
    first = refs[0]
    assert first.sitting_date == date(2024, 8, 14)
    assert first.sequence_id == 1
    assert first.api_uuid           # non-empty
    assert first.api_doc_index >= 1
    assert first.house in {"Legislative Council", "Legislative Assembly"}
    assert first.pdf_url.startswith("https://")


def test_sequence_id_increments_within_page():
    html = (FIX / "enum_2024-08-14_p01_bs10.html").read_text("utf-8")
    refs = parse_enum_page(html, sitting_date=date(2024, 8, 14), starting_sequence_id=11)
    # Second page would start at 11; verify monotonic increase.
    seqs = [r.sequence_id for r in refs]
    assert seqs == list(range(11, 11 + len(refs)))


def test_no_results_returns_empty_list():
    html = (FIX / "enum_no_results.html").read_text("utf-8")
    refs = parse_enum_page(html, sitting_date=date(2024, 12, 25), starting_sequence_id=1)
    assert refs == []


def test_result_member_party_split():
    """speaker_name and speaker_party are split out of '<name>\\xa0(PARTY)' format."""
    html = (FIX / "enum_2024-08-14_p01_bs10.html").read_text("utf-8")
    refs = parse_enum_page(html, sitting_date=date(2024, 8, 14), starting_sequence_id=1)
    members_with_party = [r for r in refs if r.speaker_party]
    # At least some refs should have a parsed party (LIB / ALP / NAT / GRN / IND).
    assert members_with_party, "expected at least one ref with parsed party"
    assert all(r.speaker_party in {"ALP", "LIB", "NAT", "GRN", "IND", ""} or len(r.speaker_party) <= 6
               for r in members_with_party)


def test_speaker_optional_for_procedural_rows():
    """Some result rows (e.g. NOTICES OF MOTION) have no speaker — speaker_name='' is OK."""
    html = (FIX / "enum_2024-08-14_p01_bs10.html").read_text("utf-8")
    refs = parse_enum_page(html, sitting_date=date(2024, 8, 14), starting_sequence_id=1)
    # Don't assert any specific procedural row exists in this fixture; just verify
    # that empty speaker_name is permitted and doesn't crash the parser.
    for r in refs:
        assert isinstance(r.speaker_name, str)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/extract/test_parser_enum.py -v`
Expected: `ImportError: cannot import name 'parse_enum_page' from 'hansard.extract.parser'`

- [ ] **Step 3: Implement parse_enum_page**

The parser anchors on a per-result *container* element and reads each field scoped to that container. Parallel-array `zip()` over independent CSS queries is **not** safe — a row missing a `span.result-member` (e.g. procedural `NOTICES OF MOTION` rows) shifts the alignment of every subsequent row's house and pdf. The correct approach: walk each result block, then run scoped CSS selectors inside it.

The HTML probe shows each result rendered as a sequence of sibling `<tr>` rows inside `<table id="searchresultstable">`, with an outer block delimited by the title `<div id="titlestyle">`. We use the title `<div>` as the anchor and walk forward to the next title (or end of table) to scope each block.

```python
# src/hansard/extract/parser.py
"""Pure HTML → dataclass parsers. No I/O, no Postgres."""
from __future__ import annotations

import re
from datetime import date
from typing import List

from selectolax.parser import HTMLParser, Node

from .models import SpeechRef, SpeechDetail

_ISYSQUERY_RE = re.compile(r"/isysquery/([a-f0-9-]+)/(\d+)/doc/")
_PARTY_RE = re.compile(r"\(([A-Z]{2,5})\)\s*$")


def _clean_member(text: str) -> tuple[str, str]:
    """Split '<name>\\xa0\\xa0(PARTY)' into (name, party). Trim NBSP and whitespace."""
    if not text:
        return "", ""
    t = text.replace("\xa0", " ").strip()
    m = _PARTY_RE.search(t)
    if m:
        party = m.group(1)
        name = _PARTY_RE.sub("", t).strip()
        return name, party
    return t, ""


def _collect_per_block(tree: HTMLParser) -> List[dict]:
    """Walk the result table once and emit a dict per result block.

    A result block starts at a <div id="titlestyle"> and ends just before the
    next titlestyle (or end of table). Within each block we scope CSS selectors
    so a missing field in one block does NOT shift fields in the next block.
    """
    blocks: List[dict] = []
    table = tree.css_first("table#searchresultstable")
    if table is None:
        return blocks

    # Walk descendants in document order, segmenting at each titlestyle.
    current: dict | None = None
    for node in table.iter(include_text=False):
        if node.tag == "div" and node.attributes.get("id") == "titlestyle":
            if current is not None:
                blocks.append(current)
            current = {"title_node": node}
        elif current is not None:
            # Stash relevant nodes seen between this title and the next.
            cls = node.attributes.get("class", "") or ""
            if node.attributes.get("title") == "House":
                current.setdefault("house_node", node)
            elif "result-member" in cls:
                current.setdefault("member_node", node)
            elif "activity" in cls:
                current.setdefault("activity_node", node)
            elif node.tag == "a" and "isysquery" not in (node.attributes.get("href") or ""):
                # PDF link is the non-isysquery anchor inside #pdficon.
                parent = node.parent
                if parent is not None and parent.attributes.get("id") == "pdficon":
                    current.setdefault("pdf_node", node)
    if current is not None:
        blocks.append(current)
    return blocks


def parse_enum_page(html: str, sitting_date: date, starting_sequence_id: int = 1) -> List[SpeechRef]:
    """Parse a search-results HTML page into a list of SpeechRef.

    sequence_id is assigned 1-indexed starting from ``starting_sequence_id``,
    so the orchestrator can stitch multi-page enumerations into a single
    monotonic sequence per sitting day.

    Returns empty list if the page contains "No results".
    """
    if "No results" in html:
        return []

    tree = HTMLParser(html)
    refs: List[SpeechRef] = []
    seq = starting_sequence_id

    for block in _collect_per_block(tree):
        title_node = block["title_node"]
        a = title_node.css_first("a")
        if a is None:
            continue
        href = a.attributes.get("href") or ""
        m = _ISYSQUERY_RE.search(href)
        if m is None:
            continue
        api_uuid = m.group(1)
        api_doc_index = int(m.group(2))
        debate_title = a.text(strip=True)

        house_node = block.get("house_node")
        member_node = block.get("member_node")
        activity_node = block.get("activity_node")
        pdf_node = block.get("pdf_node")

        speaker_name, speaker_party = (
            _clean_member(member_node.text(strip=True)) if member_node else ("", "")
        )
        refs.append(SpeechRef(
            api_uuid=api_uuid, api_doc_index=api_doc_index,
            sequence_id=seq,
            house=house_node.text(strip=True) if house_node else "",
            speaker_name=speaker_name,
            speaker_party=speaker_party,
            activity_type=activity_node.text(strip=True) if activity_node else "",
            debate_title=debate_title,
            pdf_url=(pdf_node.attributes.get("href") if pdf_node else "") or "",
            sitting_date=sitting_date,
        ))
        seq += 1

    return refs


def parse_detail_page(html: str) -> SpeechDetail:
    """Stub — implemented in Task 3.3."""
    raise NotImplementedError
```

If the iter-and-segment approach fails on a particular fixture (e.g. selectolax's `iter` semantics differ from expectations), the fallback is to walk `<tr>` rows directly: each result block in the observed HTML spans 9 rows, the first containing a chamber colour bar and the last containing the snippet. Document the alternative in `tests/extract/fixtures/README.md` if you have to use it.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/extract/test_parser_enum.py -v`
Expected: 5 passed.

If any test fails because the fixture HTML's structure differs from the assumptions (e.g. the result-member NBSP is two NBSPs instead of one), inspect with:
```bash
uv run python -c "
from selectolax.parser import HTMLParser
h = open('tests/extract/fixtures/enum_2024-08-14_p01_bs10.html').read()
t = HTMLParser(h)
print('titlestyle count:', len(t.css('div#titlestyle')))
print('result-member count:', len(t.css('span.result-member')))
print('first member raw:', repr(t.css_first('span.result-member').text()))
"
```
…then adjust the parser and re-run.

- [ ] **Step 5: Commit**

```bash
git add -f src/hansard/extract/parser.py tests/extract/test_parser_enum.py
git commit -m "extract: parse_enum_page over selectolax

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

### Task 3.3: parse_detail_page

**Files:**
- Modify: `src/hansard/extract/parser.py`
- Create: `tests/extract/test_parser_detail.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/extract/test_parser_detail.py
"""Parser tests for speech detail pages."""
from pathlib import Path

from hansard.extract.parser import parse_detail_page

FIX = Path(__file__).parent / "fixtures"


def test_davis_council_full_speech_extracted():
    html = (FIX / "detail_davis_council.html").read_text("utf-8")
    detail = parse_detail_page(html)
    # The body should contain the speech text (≥ 1000 chars for a full speech turn).
    assert len(detail.body_text) >= 1000, f"body too short: {len(detail.body_text)}"
    # Highlighted search-term markup must be stripped from body_text.
    assert "<a href" not in detail.body_text
    assert "<b style" not in detail.body_text
    # The recognisable opening phrase from this speech.
    assert "draw attention to the budget papers" in detail.body_text


def test_davis_speaker_prefix_parsed():
    html = (FIX / "detail_davis_council.html").read_text("utf-8")
    detail = parse_detail_page(html)
    assert detail.speaker_formal == "David DAVIS"
    assert detail.speaker_electorate == "Southern Metropolitan"
    assert detail.time_of_day == "17:17"


def test_optional_fields_default_empty_when_absent():
    """A speech without an obvious speaker prefix yields empty speaker_formal etc.,
    but body_text is still extracted."""
    # Synthesise a minimal detail page with body but no speaker prefix.
    minimal = """
    <html><body>
      <div class="speech-content">
        <a>Search term</a>
      </div>
      <div class="speech-content">
        Procedural text without a typical 'NAME (Electorate) (HH:MM):' opener.
        Just plain body.
      </div>
    </body></html>
    """
    detail = parse_detail_page(minimal)
    assert "Procedural text" in detail.body_text
    assert detail.speaker_formal == ""
    assert detail.speaker_electorate == ""
    assert detail.time_of_day == ""
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/extract/test_parser_detail.py -v`
Expected: `NotImplementedError` (parse_detail_page is a stub from Task 3.2).

- [ ] **Step 3: Implement parse_detail_page**

Use the Edit tool to replace the `parse_detail_page` stub in `src/hansard/extract/parser.py`:

```python
_SPEAKER_PREFIX_RE = re.compile(
    r"^\s*([A-Z][A-Za-z]+\s+[A-Z][A-Z]+)"      # First Last (formal name in mixed-case + ALL-CAPS surname)
    r"\s+\(([^)]+)\)"                            # (Electorate or other parenthetical)
    r"(?:\s+\((\d{1,2}:\d{2})\))?"              # optional (HH:MM)
    r"\s*[:\-]"                                  # colon or dash separator
)


def parse_detail_page(html: str) -> SpeechDetail:
    """Extract body + speaker prefix from a /isysquery/<uuid>/<n>/doc/ page.

    The detail page shows two ``div.speech-content`` nodes; the second one
    contains the actual speech body. Search-highlight markup (``<a>``/``<b>``)
    is stripped because we want canonical text, not the highlighted view.
    """
    tree = HTMLParser(html)
    nodes = tree.css("div.speech-content")
    body_text = ""
    if nodes:
        # Prefer the last speech-content node (it holds the actual body
        # in the layout we observed; the first is a search-term banner).
        body_text = nodes[-1].text(separator=" ")
    body_text = re.sub(r"\s+", " ", body_text).strip()

    m = _SPEAKER_PREFIX_RE.match(body_text)
    if m:
        speaker_formal = m.group(1).strip()
        speaker_electorate = m.group(2).strip()
        time_of_day = (m.group(3) or "").strip()
    else:
        speaker_formal = ""
        speaker_electorate = ""
        time_of_day = ""

    return SpeechDetail(
        body_text=body_text,
        speaker_formal=speaker_formal,
        speaker_electorate=speaker_electorate,
        time_of_day=time_of_day,
    )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/extract/test_parser_detail.py -v`
Expected: 3 passed.

If `test_davis_speaker_prefix_parsed` fails because the regex doesn't match the actual body text shape, dump the first 200 chars of the body and adjust:
```bash
uv run python -c "
from hansard.extract.parser import parse_detail_page
h = open('tests/extract/fixtures/detail_davis_council.html').read()
d = parse_detail_page(h)
print('body[:300]:', repr(d.body_text[:300]))
print('formal/elec/time:', repr(d.speaker_formal), repr(d.speaker_electorate), repr(d.time_of_day))
"
```

- [ ] **Step 5: Commit**

```bash
git add -f src/hansard/extract/parser.py tests/extract/test_parser_detail.py
git commit -m "extract: parse_detail_page extracts body + speaker prefix

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

### Task 3.4: Discover total result count from enum page

The orchestrator needs to know how many pages exist for a given date. The enum page header includes a `"<N> results"` string. Tiny standalone helper for testability.

**Files:**
- Modify: `src/hansard/extract/parser.py`
- Modify: `tests/extract/test_parser_enum.py`

- [ ] **Step 1: Write failing test**

Append to `tests/extract/test_parser_enum.py`:

```python
from hansard.extract.parser import parse_total_result_count


def test_total_result_count_busy_day():
    html = (FIX / "enum_2024-08-14_p01_bs10.html").read_text("utf-8")
    n = parse_total_result_count(html)
    # 14 August 2024 returned 309 results in our probes — accept a window in case
    # the upstream index is updated between probe time and test time.
    assert 250 <= n <= 400, f"expected ~309 results, got {n}"


def test_total_result_count_no_results():
    html = (FIX / "enum_no_results.html").read_text("utf-8")
    assert parse_total_result_count(html) == 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/extract/test_parser_enum.py::test_total_result_count_busy_day -v`
Expected: `ImportError: cannot import name 'parse_total_result_count'`.

- [ ] **Step 3: Implement parse_total_result_count**

Add to `src/hansard/extract/parser.py` (use Edit; insert after `_PARTY_RE`):

```python
_RESULT_COUNT_RE = re.compile(r"\b(\d[\d,]*)\s+results?\b", re.IGNORECASE)


def parse_total_result_count(html: str) -> int:
    """Return the integer 'X results' count from an enum page, or 0 if no results."""
    if "No results" in html:
        return 0
    m = _RESULT_COUNT_RE.search(html)
    return int(m.group(1).replace(",", "")) if m else 0
```

- [ ] **Step 4: Run all parser tests**

Run: `uv run pytest tests/extract/test_parser_enum.py tests/extract/test_parser_detail.py -v`
Expected: 10 passed (5 enum + 3 detail + 2 count).

- [ ] **Step 5: Commit**

```bash
git add -f src/hansard/extract/parser.py tests/extract/test_parser_enum.py
git commit -m "extract: parse_total_result_count for paginating enumeration

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

## Chunk 4: Store (Postgres UPSERTs + extraction_log + speakers refresh)

`store.py` is the only module that talks to Postgres. Two responsibilities:
1. `upsert_speech(conn, ref, detail)` — idempotent insert into `speeches` keyed on `(date, sequence_id) WHERE source_method='api'`.
2. `extraction_log` reads/writes (`mark_started`, `mark_completed`, `mark_failed`, `pending_dates`).

Speakers are rebuilt from `speeches` aggregation in a separate function called once at end of run (matches spec).

### Task 4.1: psycopg2 dependency + connection helper

**Files:**
- Modify: `pyproject.toml`
- Create: `src/hansard/extract/store.py` (initial)

- [ ] **Step 1: Add psycopg2 to project deps**

Run: `uv add psycopg2-binary`
Expected: `pyproject.toml` updated; `uv.lock` regenerated. `psycopg2-binary` is the wheel-friendly variant.

- [ ] **Step 2: Write the connection helper**

```python
# src/hansard/extract/store.py
"""Postgres reads/writes for the extraction pipeline. The only Pg-aware module."""
from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Iterator

import psycopg2
import psycopg2.extras

DEFAULT_DSN = "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev"


@contextmanager
def open_db(dsn: str | None = None) -> Iterator[psycopg2.extensions.connection]:
    """Open a Postgres connection (DSN from arg, env HANSARD_PG_DSN, or default)."""
    dsn = dsn or os.environ.get("HANSARD_PG_DSN", DEFAULT_DSN)
    conn = psycopg2.connect(dsn)
    try:
        yield conn
    finally:
        conn.close()
```

- [ ] **Step 3: Commit**

```bash
git add -f pyproject.toml uv.lock src/hansard/extract/store.py
git commit -m "extract: add psycopg2-binary + open_db connection helper

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

### Task 4.2: upsert_speech

**Files:**
- Modify: `src/hansard/extract/store.py`
- Create: `tests/extract/test_store.py`
- Create: `tests/extract/conftest.py`

**Critical change to the design:** all store helpers (`upsert_speech`, `log_attempt_*`, `rebuild_speakers`) **do NOT call `conn.commit()` internally**. The caller (orchestrator + tests) owns transaction boundaries. This lets the test fixture roll back hermetically and lets the orchestrator group multiple operations into one transaction if needed.

The conftest below exploits this by using SAVEPOINT (or a teardown DELETE for safety on test data dates).

- [ ] **Step 1: Write fixture for hermetic Postgres tests**

Create `tests/extract/conftest.py`:

```python
"""Shared fixtures: real Postgres connection with per-test cleanup."""
import os

import pytest

from hansard.extract.store import open_db


HAS_PG = "HANSARD_PG_DSN" in os.environ


@pytest.fixture
def conn():
    """Open a connection; defensive cleanup at teardown.

    Tests use date='2099-...' so they cannot collide with real corpus rows.
    Helper functions defer commit() to the caller; this fixture rolls back at
    teardown AND defensively wipes any 2099-* rows that escaped (belt-and-braces).
    """
    if not HAS_PG:
        pytest.skip("HANSARD_PG_DSN not set — skipping Postgres-backed tests")
    with open_db() as c:
        yield c
        c.rollback()
        # Defensive cleanup for any rows that snuck through a stray commit().
        with c.cursor() as cur:
            cur.execute("DELETE FROM speeches WHERE date >= '2099-01-01'")
            cur.execute("DELETE FROM speakers WHERE name LIKE 'test %'")
            cur.execute("DELETE FROM extraction_log WHERE sitting_date >= '2099-01-01'")
        c.commit()
```

- [ ] **Step 2: Write failing test for upsert_speech**

```python
# tests/extract/test_store.py
"""Store tests against real Postgres (skipped if HANSARD_PG_DSN unset)."""
from datetime import date

from hansard.extract.models import SpeechRef, SpeechDetail
from hansard.extract.store import upsert_speech


def _ref(seq=1, uuid="abc-123", doc=1):
    return SpeechRef(
        api_uuid=uuid, api_doc_index=doc, sequence_id=seq,
        house="Legislative Council", speaker_name="Test Member",
        speaker_party="LIB", activity_type="Members statements",
        debate_title="TEST DEBATE", pdf_url="https://example.com/x.pdf",
        sitting_date=date(2099, 1, 1),  # far-future date so we never collide with real data
    )


def _detail():
    return SpeechDetail(
        body_text="Test body text.", speaker_formal="Test MEMBER",
        speaker_electorate="Test Region", time_of_day="10:00",
    )


def test_upsert_speech_inserts_new_row(conn):
    upsert_speech(conn, _ref(seq=1), _detail(), raw_html_path="detail/2099-01-01/001.html")
    # Helper does NOT commit — read in same transaction.
    with conn.cursor() as cur:
        cur.execute("""
            SELECT speaker, text, speaker_party, speaker_electorate, time_of_day,
                   activity_type, debate_title, source_method, sequence_id
            FROM speeches WHERE date = '2099-01-01' AND sequence_id = 1
        """)
        row = cur.fetchone()
    assert row is not None
    assert row[0] == "Test Member"
    assert row[1] == "Test body text."
    assert row[2] == "LIB"
    assert row[7] == "api"


def test_upsert_speech_is_idempotent(conn):
    """Running upsert twice with same (date, sequence_id) updates, doesn't duplicate."""
    upsert_speech(conn, _ref(seq=2), _detail(), raw_html_path="detail/2099-01-01/002.html")
    upsert_speech(conn, _ref(seq=2), _detail(), raw_html_path="detail/2099-01-01/002.html")
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM speeches WHERE date='2099-01-01' AND sequence_id=2")
        assert cur.fetchone()[0] == 1
```

- [ ] **Step 3: Run tests to verify they fail (or skip)**

Run: `HANSARD_PG_DSN="$(ssh totoro 'echo \$HANSARD_PG_DSN' 2>/dev/null || echo)" uv run pytest tests/extract/test_store.py -v`
Expected: either `ImportError: cannot import name 'upsert_speech'` (if Pg available) or `SKIPPED` (if not).

- [ ] **Step 4: Implement upsert_speech**

Append to `src/hansard/extract/store.py`:

```python
from datetime import datetime, timezone

from .models import SpeechRef, SpeechDetail

_UPSERT_SQL = """
INSERT INTO speeches (
    speaker, text, date, section_header, filename, sequence_id,
    api_uuid, api_doc_index, speaker_formal, speaker_party, speaker_electorate,
    house, time_of_day, activity_type, debate_title, external_url, pdf_url,
    raw_html_path, fetched_at, source_method
) VALUES (
    %(speaker)s, %(text)s, %(date)s, %(section_header)s, %(filename)s, %(sequence_id)s,
    %(api_uuid)s, %(api_doc_index)s, %(speaker_formal)s, %(speaker_party)s, %(speaker_electorate)s,
    %(house)s, %(time_of_day)s, %(activity_type)s, %(debate_title)s, %(external_url)s, %(pdf_url)s,
    %(raw_html_path)s, %(fetched_at)s, 'api'
)
ON CONFLICT (date, sequence_id) WHERE source_method = 'api'
DO UPDATE SET
    speaker = EXCLUDED.speaker, text = EXCLUDED.text,
    section_header = EXCLUDED.section_header, filename = EXCLUDED.filename,
    api_uuid = EXCLUDED.api_uuid, api_doc_index = EXCLUDED.api_doc_index,
    speaker_formal = EXCLUDED.speaker_formal, speaker_party = EXCLUDED.speaker_party,
    speaker_electorate = EXCLUDED.speaker_electorate, house = EXCLUDED.house,
    time_of_day = EXCLUDED.time_of_day, activity_type = EXCLUDED.activity_type,
    debate_title = EXCLUDED.debate_title, external_url = EXCLUDED.external_url,
    pdf_url = EXCLUDED.pdf_url, raw_html_path = EXCLUDED.raw_html_path,
    fetched_at = EXCLUDED.fetched_at;
"""


def upsert_speech(conn, ref: SpeechRef, detail: SpeechDetail, *, raw_html_path: str) -> None:
    """Insert or update one speech. Idempotent on (date, sequence_id) for source_method='api'.

    Does NOT commit. The caller owns the transaction boundary.
    """
    external_url = (
        f"https://hansard.parliament.vic.gov.au/isysquery/{ref.api_uuid}/{ref.api_doc_index}/doc/"
    )
    params = {
        "speaker": ref.speaker_name,
        "text": detail.body_text,
        "date": ref.sitting_date.isoformat(),
        "section_header": ref.debate_title,
        "filename": raw_html_path,
        "sequence_id": ref.sequence_id,
        "api_uuid": ref.api_uuid,
        "api_doc_index": ref.api_doc_index,
        "speaker_formal": detail.speaker_formal,
        "speaker_party": ref.speaker_party,
        "speaker_electorate": detail.speaker_electorate,
        "house": ref.house,
        "time_of_day": detail.time_of_day,
        "activity_type": ref.activity_type,
        "debate_title": ref.debate_title,
        "external_url": external_url,
        "pdf_url": ref.pdf_url,
        "raw_html_path": raw_html_path,
        "fetched_at": datetime.now(timezone.utc),
    }
    with conn.cursor() as cur:
        cur.execute(_UPSERT_SQL, params)
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `HANSARD_PG_DSN="host=totoro port=5433 dbname=hansard user=hansard_svc password=hansard_dev" uv run pytest tests/extract/test_store.py -v`
(Use the actual production DSN; the test data uses date `2099-01-01` so it can't collide with real rows. Cleanup happens via conn.rollback() in the fixture.)
Expected: 2 passed.

- [ ] **Step 6: Commit**

```bash
git add -f src/hansard/extract/store.py tests/extract/test_store.py tests/extract/conftest.py
git commit -m "extract: idempotent upsert_speech with on-conflict update

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

### Task 4.3: extraction_log helpers

**Files:**
- Modify: `src/hansard/extract/store.py`
- Modify: `tests/extract/test_store.py`

- [ ] **Step 1: Write failing tests**

Append to `tests/extract/test_store.py`:

```python
from hansard.extract.store import (
    log_attempt_started, log_attempt_failed, log_attempt_completed, pending_dates,
)


def test_log_attempt_started_creates_row(conn):
    log_attempt_started(conn, date(2099, 2, 1), pages_total=3)
    with conn.cursor() as cur:
        cur.execute("SELECT pages_total, completed, attempt_count FROM extraction_log WHERE sitting_date='2099-02-01'")
        row = cur.fetchone()
    assert row == (3, False, 1)


def test_log_attempt_completed_marks_done(conn):
    log_attempt_started(conn, date(2099, 2, 2), pages_total=2)
    log_attempt_completed(conn, date(2099, 2, 2), speech_count=42, detail_fetched=42)
    with conn.cursor() as cur:
        cur.execute("SELECT completed, speech_count, detail_fetched, last_error FROM extraction_log WHERE sitting_date='2099-02-02'")
        completed, sc, df, err = cur.fetchone()
    assert completed is True and sc == 42 and df == 42 and err is None


def test_log_attempt_failed_records_error(conn):
    log_attempt_started(conn, date(2099, 2, 3), pages_total=1)
    log_attempt_failed(conn, date(2099, 2, 3), "boom")
    with conn.cursor() as cur:
        cur.execute("SELECT completed, last_error FROM extraction_log WHERE sitting_date='2099-02-03'")
        completed, err = cur.fetchone()
    assert completed is False and err == "boom"


def test_pending_dates_excludes_completed(conn):
    log_attempt_started(conn, date(2099, 2, 5), pages_total=1)
    log_attempt_completed(conn, date(2099, 2, 5), speech_count=1, detail_fetched=1)
    log_attempt_started(conn, date(2099, 2, 6), pages_total=1)  # not completed
    pending = pending_dates(conn, since=date(2099, 2, 5), until=date(2099, 2, 6))
    assert date(2099, 2, 5) not in pending
    assert date(2099, 2, 6) in pending
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `HANSARD_PG_DSN=... uv run pytest tests/extract/test_store.py -k "log_attempt or pending" -v`
Expected: ImportError on the new symbols.

- [ ] **Step 3: Implement helpers**

Append to `src/hansard/extract/store.py`:

```python
from datetime import date as date_t
from typing import Iterable, List


def log_attempt_started(conn, sitting_date: date_t, *, pages_total: int) -> None:
    """Mark a sitting date as in-progress. Does NOT commit; caller owns the txn."""
    sql = """
    INSERT INTO extraction_log (sitting_date, enumerated_at, pages_total, completed,
                                last_attempt_at, attempt_count)
    VALUES (%s, now(), %s, false, now(), 1)
    ON CONFLICT (sitting_date) DO UPDATE SET
        enumerated_at = now(),
        pages_total = EXCLUDED.pages_total,
        last_attempt_at = now(),
        attempt_count = extraction_log.attempt_count + 1,
        last_error = NULL
    """
    with conn.cursor() as cur:
        cur.execute(sql, (sitting_date, pages_total))


def log_attempt_completed(conn, sitting_date: date_t, *, speech_count: int, detail_fetched: int) -> None:
    """Mark complete. Does NOT commit."""
    sql = """
    INSERT INTO extraction_log (sitting_date, enumerated_at, speech_count, detail_fetched,
                                completed, last_attempt_at, attempt_count, last_error)
    VALUES (%s, now(), %s, %s, true, now(), 1, NULL)
    ON CONFLICT (sitting_date) DO UPDATE SET
        speech_count = EXCLUDED.speech_count,
        detail_fetched = EXCLUDED.detail_fetched,
        completed = true,
        last_attempt_at = now(),
        last_error = NULL
    """
    with conn.cursor() as cur:
        cur.execute(sql, (sitting_date, speech_count, detail_fetched))


def log_attempt_failed(conn, sitting_date: date_t, error: str) -> None:
    """Record a failure. Does NOT commit."""
    sql = """
    INSERT INTO extraction_log (sitting_date, last_error, last_attempt_at, completed, attempt_count)
    VALUES (%s, %s, now(), false, 1)
    ON CONFLICT (sitting_date) DO UPDATE SET
        last_error = EXCLUDED.last_error,
        last_attempt_at = now(),
        attempt_count = extraction_log.attempt_count + 1
    """
    with conn.cursor() as cur:
        cur.execute(sql, (sitting_date, error[:8000]))


def pending_dates(conn, *, since: date_t, until: date_t) -> List[date_t]:
    """Return dates in [since, until] that are NOT marked completed.

    Includes dates with no row in extraction_log at all (so first runs see them).
    """
    sql = """
    WITH days AS (
        SELECT generate_series(%s::date, %s::date, '1 day')::date AS d
    )
    SELECT days.d
    FROM days
    LEFT JOIN extraction_log el ON el.sitting_date = days.d
    WHERE COALESCE(el.completed, false) = false
    ORDER BY days.d
    """
    with conn.cursor() as cur:
        cur.execute(sql, (since, until))
        return [row[0] for row in cur.fetchall()]
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `HANSARD_PG_DSN=... uv run pytest tests/extract/test_store.py -v`
Expected: 6 passed.

- [ ] **Step 5: Commit**

```bash
git add -f src/hansard/extract/store.py tests/extract/test_store.py
git commit -m "extract: extraction_log helpers (started/completed/failed/pending)

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

### Task 4.4: rebuild_speakers

**Files:**
- Modify: `src/hansard/extract/store.py`
- Modify: `tests/extract/test_store.py`

- [ ] **Step 1: Write failing test**

Append to `tests/extract/test_store.py`:

```python
from hansard.extract.store import rebuild_speakers


def test_rebuild_speakers_aggregates_from_speeches(conn):
    # Insert two speeches by the same person on the same day, one in each chamber over two dates.
    upsert_speech(conn, _ref(seq=10, uuid="u1", doc=1), _detail(), raw_html_path="x")
    r2 = SpeechRef(
        api_uuid="u2", api_doc_index=1, sequence_id=11,
        house="Legislative Assembly", speaker_name="Test Member",
        speaker_party="LIB", activity_type="Bills",
        debate_title="OTHER", pdf_url="https://e/y.pdf",
        sitting_date=date(2099, 1, 2),
    )
    upsert_speech(conn, r2, _detail(), raw_html_path="y")
    rebuild_speakers(conn)
    with conn.cursor() as cur:
        cur.execute("""
            SELECT name, party, electorate, houses, speech_count, first_seen, last_seen
            FROM speakers WHERE name = 'test member'
        """)
        row = cur.fetchone()
    assert row is not None
    name, party, elec, houses, sc, fs, ls = row
    assert party == "LIB"
    assert sc == 2
    assert sorted(houses) == ["Legislative Assembly", "Legislative Council"]
    # speeches.date is TEXT in the existing schema (per CLAUDE.md), so first_seen/last_seen come back as strings.
    assert fs == "2099-01-01" and ls == "2099-01-02"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `HANSARD_PG_DSN=... uv run pytest tests/extract/test_store.py::test_rebuild_speakers_aggregates_from_speeches -v`
Expected: ImportError on `rebuild_speakers`.

- [ ] **Step 3: Implement rebuild_speakers**

Append to `src/hansard/extract/store.py`:

```python
_REBUILD_SPEAKERS_SQL = """
TRUNCATE speakers;
INSERT INTO speakers (name, formal_name, party, electorate, houses,
                     first_seen, last_seen, speech_count)
SELECT
    lower(trim(speaker)) AS name,
    -- pick the most recent formal_name observed
    (array_agg(speaker_formal ORDER BY date DESC NULLS LAST)
        FILTER (WHERE speaker_formal IS NOT NULL AND speaker_formal <> ''))[1] AS formal_name,
    -- mode of party
    (array_agg(speaker_party ORDER BY date DESC NULLS LAST)
        FILTER (WHERE speaker_party IS NOT NULL AND speaker_party <> ''))[1] AS party,
    (array_agg(speaker_electorate ORDER BY date DESC NULLS LAST)
        FILTER (WHERE speaker_electorate IS NOT NULL AND speaker_electorate <> ''))[1] AS electorate,
    array_agg(DISTINCT house) FILTER (WHERE house IS NOT NULL AND house <> '') AS houses,
    min(date) AS first_seen,
    max(date) AS last_seen,
    count(*) AS speech_count
FROM speeches
WHERE source_method = 'api'
  AND speaker IS NOT NULL AND trim(speaker) <> ''
GROUP BY lower(trim(speaker));
"""


def rebuild_speakers(conn) -> int:
    """Wipe and rebuild the speakers table from speeches aggregation. Returns row count.

    Does NOT commit. The caller owns the transaction boundary.
    """
    with conn.cursor() as cur:
        cur.execute(_REBUILD_SPEAKERS_SQL)
        cur.execute("SELECT count(*) FROM speakers")
        n = cur.fetchone()[0]
    return n
```

- [ ] **Step 4: Run all store tests**

Run: `HANSARD_PG_DSN=... uv run pytest tests/extract/test_store.py -v`
Expected: 7 passed.

- [ ] **Step 5: Commit**

```bash
git add -f src/hansard/extract/store.py tests/extract/test_store.py
git commit -m "extract: rebuild_speakers aggregates from speeches

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

## Chunk 5: Orchestrator

`orchestrator.py` is the day-by-day loop. Pulls pending dates, enumerates each day (paginated), parallel-fetches detail pages, upserts each speech, marks day complete or failed. Wires the `on_throttle` callback from Chunk 2 to halve worker count on 429s.

**Key constraint:** the orchestrator does NOT touch `speakers` or `chunks`. Those happen in the migration sequence (Phase 1c step 10) and by `web/db/embed.py` (step 7). Keeps responsibilities clean.

### Task 5.0: Resolve pagination from probe findings

Before writing the orchestrator, read `explore/probes/api_pagination_findings.md` (produced in Task 1.1) and pick one of the two implementation strategies below.

**Files:**
- Modify: `src/hansard/extract/client.py` (add per-strategy helper)

- [ ] **Step 1: Read findings doc and decide**

Open `explore/probes/api_pagination_findings.md`. The "decision" line will say one of:
- **A) Path-based**: pages 2+ live at `/isysquery/<uuid>/<page>/results/`.
- **B) Query-param-based**: pages 2+ are reachable via the `/search` endpoint with an extra param (e.g. `IW_FIELD_PAGENO=2`, `page=2`, or `IW_FIELD_TARGET=NEXT`).
- **C) Neither — must use BATCHSIZE high enough to fit the day in one page**: pagination unsupported; use `IW_BATCHSIZE=309` or whatever the largest single-day count is.

- [ ] **Step 2: Add the matching helper to HansardClient**

Use Edit to add **one of** the following to `src/hansard/extract/client.py`:

**For Strategy A (path-based):**
```python
    DETAIL_URL_TEMPLATE = "https://hansard.parliament.vic.gov.au/isysquery/{uuid}/{n}/doc/"
    ENUM_PAGE_URL_TEMPLATE = "https://hansard.parliament.vic.gov.au/isysquery/{uuid}/{page}/results/"

    def fetch_enum_page_subsequent(self, cache_key: str, api_uuid: str, page: int) -> str:
        """Path-based pagination: fetches page 2+ via session UUID."""
        target = self._resolve_cache_target(cache_key)
        if target.exists():
            return target.read_text("utf-8", errors="replace")
        if self.offline:
            raise RuntimeError(f"cache miss for {cache_key} and offline=True")
        target.parent.mkdir(parents=True, exist_ok=True)
        url = self.ENUM_PAGE_URL_TEMPLATE.format(uuid=api_uuid, page=page)
        body = self._fetch_url_with_retry(url)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(body, encoding="utf-8")
        os.replace(tmp, target)
        if self.sleep_s > 0:
            time.sleep(self.sleep_s)
        return body
```

**For Strategy B (query-param-based):** no extra method needed; `_enum_params` in the orchestrator just adds the discovered page param.

**For Strategy C (no pagination):** no extra method needed; the orchestrator never calls page 2.

- [ ] **Step 3: Refactor `_fetch_with_retry` and `fetch_detail` to share retry logic**

Replace the duplicated retry loop in `fetch_detail` with a shared `_fetch_url_with_retry(url)` helper. Use Edit; do not append. The shared helper takes a fully-built URL and returns response body text:

```python
    DETAIL_URL_TEMPLATE = "https://hansard.parliament.vic.gov.au/isysquery/{uuid}/{n}/doc/"

    def _fetch_url_with_retry(self, url: str, params: dict | None = None) -> str:
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                self.rate.consume()
                client = self._ensure_client()
                r = client.get(url, params=params or {})
                if r.status_code == 429:
                    logger.warning("429 on attempt %d for %s", attempt + 1, url)
                    if self.on_throttle:
                        self.on_throttle()
                    raise httpx.HTTPStatusError("rate limited", request=r.request, response=r)
                r.raise_for_status()
                return r.text
            except (httpx.TransportError, httpx.HTTPStatusError) as e:
                last_exc = e
                if not self._is_retryable(e):
                    raise
                if attempt < self.max_retries:
                    wait = self.backoff_base_s * (2 ** attempt)
                    if isinstance(e, httpx.HTTPStatusError):
                        ra = e.response.headers.get("Retry-After")
                        if ra and ra.isdigit():
                            wait = float(ra)
                    time.sleep(wait)
                    continue
                raise
        assert last_exc is not None
        raise last_exc
```

Then `_fetch_with_retry(params)` becomes `self._fetch_url_with_retry(self.BASE_URL, params)`, and `fetch_detail` becomes:

```python
    def fetch_detail(self, cache_key: str, api_uuid: str, api_doc_index: int) -> str:
        target = self._resolve_cache_target(cache_key)
        if target.exists():
            return target.read_text("utf-8", errors="replace")
        if self.offline:
            raise RuntimeError(f"cache miss for {cache_key} and offline=True")
        target.parent.mkdir(parents=True, exist_ok=True)
        url = self.DETAIL_URL_TEMPLATE.format(uuid=api_uuid, n=api_doc_index)
        body = self._fetch_url_with_retry(url)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(body, encoding="utf-8")
        os.replace(tmp, target)
        if self.sleep_s > 0:
            time.sleep(self.sleep_s)
        return body
```

- [ ] **Step 4: Re-run all client tests to confirm no regression**

Run: `uv run pytest tests/extract/test_client.py -v`
Expected: 15 passed.

- [ ] **Step 5: Commit**

```bash
git add -f src/hansard/extract/client.py
git commit -m "extract: refactor retry logic; add pagination helper per probe outcome

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

### Task 5.1: Single-day extraction (no pagination, no parallelism)

**Files:**
- Create: `src/hansard/extract/orchestrator.py`
- Create: `tests/extract/test_orchestrator.py`

- [ ] **Step 1: Write failing test**

```python
# tests/extract/test_orchestrator.py
"""Orchestrator tests using mocked client + real Postgres (or skipped)."""
from datetime import date
from pathlib import Path

import pytest

from hansard.extract.orchestrator import extract_one_day


@pytest.fixture
def fixtures_dir(tmp_path):
    """Symlink real fixtures into a clean cache layout for orchestrator tests."""
    src = Path(__file__).parent / "fixtures"
    cache = tmp_path / "cache"
    (cache / "enum").mkdir(parents=True)
    (cache / "detail" / "2024-08-14").mkdir(parents=True)
    # Pre-populate cache so client never hits the network.
    (cache / "enum" / "2024-08-14_p01.html").write_text(
        (src / "enum_2024-08-14_p01_bs10.html").read_text(), encoding="utf-8"
    )
    # Use the davis detail HTML for ALL detail slots in the day (test data — fine).
    detail_html = (src / "detail_davis_council.html").read_text()
    for i in range(1, 11):
        (cache / "detail" / "2024-08-14" / f"{i:03d}.html").write_text(detail_html, encoding="utf-8")
    return cache


def test_extract_one_day_writes_speeches_and_marks_complete(fixtures_dir, conn):
    from hansard.extract.client import HansardClient
    client = HansardClient(cache_dir=fixtures_dir, offline=True, sleep_s=0)
    n = extract_one_day(client=client, conn=conn, sitting_date=date(2024, 8, 14), batch_size=10)
    assert n >= 1, "expected ≥1 speech extracted"
    # Verify extraction_log marked complete
    with conn.cursor() as cur:
        cur.execute("SELECT completed, speech_count FROM extraction_log WHERE sitting_date='2024-08-14'")
        completed, sc = cur.fetchone()
    assert completed is True
    assert sc == n
    # Verify speeches table populated
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM speeches WHERE date='2024-08-14' AND source_method='api'")
        assert cur.fetchone()[0] == n
```

- [ ] **Step 2: Run test to verify it fails**

Run: `HANSARD_PG_DSN=... uv run pytest tests/extract/test_orchestrator.py::test_extract_one_day_writes_speeches_and_marks_complete -v`
Expected: ImportError on `extract_one_day`.

- [ ] **Step 3: Implement extract_one_day**

```python
# src/hansard/extract/orchestrator.py
"""Day-by-day extraction loop with resume."""
from __future__ import annotations

import calendar
import logging
import math
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date as date_t
from typing import List

from .client import HansardClient
from .parser import parse_enum_page, parse_detail_page, parse_total_result_count
from .store import (
    log_attempt_started, log_attempt_completed, log_attempt_failed,
    pending_dates, upsert_speech,
)
from .models import SpeechRef

logger = logging.getLogger(__name__)


def _enum_params(sitting_date: date_t, batch_size: int, page: int = 1) -> dict:
    """Build query params for the FIRST enum page request.

    Subsequent pages (page > 1) use one of three strategies depending on the
    pagination probe outcome (Task 1.1 + Task 5.0):
      A) path-based: client.fetch_enum_page_subsequent(uuid, page) — params unused
      B) query-param-based: extend this dict with the discovered page param
      C) BATCHSIZE-only: page > 1 never called

    For page=1 across all strategies, this dict is identical.
    """
    return {
        "IW_DATABASE": "*",
        "IW_FILTER_CATEGORY_LIKE": "59;60",
        "IW_FIELD_ADVANCE_AND": "the",  # near-universal token per findings doc
        "IW_FIELD_IN_SittingYear": str(sitting_date.year),
        "IW_FIELD_IN_SittingMonth": calendar.month_name[sitting_date.month],
        "IW_FIELD_IN_SittingDay": str(sitting_date.day),
        "IW_BATCHSIZE": str(batch_size),
    }


def extract_one_day(
    *,
    client: HansardClient,
    conn,
    sitting_date: date_t,
    batch_size: int = 100,
    detail_workers: int = 5,
    min_parse_rate: float = 0.8,
) -> int:
    """Enumerate, fetch, parse, upsert all speeches for one sitting date.

    Returns the number of speeches successfully upserted. Marks extraction_log
    complete on success, or failed (with error text) on any unrecoverable error.

    min_parse_rate: per-day parse-success threshold. Set via HANSARD_MIN_PARSE_RATE env var.
    """
    refs: List[SpeechRef] = []

    # 1. Enumerate page 1 to discover total result count.
    iso = sitting_date.isoformat()
    try:
        page1_html = client.get_cached(
            f"enum/{iso}_p01.html",
            params=_enum_params(sitting_date, batch_size, page=1),
        )
    except Exception as e:
        log_attempt_failed(conn, sitting_date, f"enum_page1: {e}")
        raise

    total = parse_total_result_count(page1_html)
    if total == 0:
        # Non-sitting day; mark complete with zero count so we never re-fetch it.
        log_attempt_completed(conn, sitting_date, speech_count=0, detail_fetched=0)
        logger.info("%s: no results; marked as non-sitting day", iso)
        return 0

    pages_total = max(1, math.ceil(total / batch_size))
    log_attempt_started(conn, sitting_date, pages_total=pages_total)

    refs.extend(parse_enum_page(page1_html, sitting_date, starting_sequence_id=1))

    # Capture session UUID from page 1 for path-based pagination strategy A.
    import re
    m = re.search(r"isysquery/([a-f0-9-]+)", page1_html)
    session_uuid = m.group(1) if m else ""

    # 2. Enumerate remaining pages. Branch by pagination strategy resolved in Task 5.0.
    for page in range(2, pages_total + 1):
        cache_key = f"enum/{iso}_p{page:02d}.html"
        if hasattr(client, "fetch_enum_page_subsequent") and session_uuid:
            # Strategy A: path-based pagination via session UUID.
            page_html = client.fetch_enum_page_subsequent(cache_key, session_uuid, page)
        else:
            # Strategy B: query-param-based — extend params with the discovered page key.
            # Strategy C: pagination not used; we never enter this loop.
            page_html = client.get_cached(
                cache_key,
                params=_enum_params(sitting_date, batch_size),  # add page-param here per findings doc
            )
        refs.extend(parse_enum_page(page_html, sitting_date, starting_sequence_id=len(refs) + 1))

    # 3. Parallel detail fetches.
    def fetch_one(ref: SpeechRef):
        cache_key = f"detail/{iso}/{ref.sequence_id:03d}.html"
        return ref, client.fetch_detail(cache_key, ref.api_uuid, ref.api_doc_index)

    successes = 0
    failures: list[tuple[SpeechRef, Exception]] = []
    with ThreadPoolExecutor(max_workers=detail_workers) as pool:
        futures = {pool.submit(fetch_one, r): r for r in refs}
        for fut in as_completed(futures):
            try:
                ref, html = fut.result()
                detail = parse_detail_page(html)
                upsert_speech(conn, ref, detail,
                              raw_html_path=f"detail/{iso}/{ref.sequence_id:03d}.html")
                successes += 1
            except Exception as e:
                failures.append((futures[fut], e))
                logger.warning("%s seq=%d failed: %s", iso, futures[fut].sequence_id, e)

    rate = successes / len(refs) if refs else 1.0
    if rate < min_parse_rate:
        msg = f"parse-success rate {rate:.2%} below threshold {min_parse_rate:.2%}; {len(failures)} failures"
        log_attempt_failed(conn, sitting_date, msg)
        raise RuntimeError(msg)

    log_attempt_completed(conn, sitting_date, speech_count=len(refs), detail_fetched=successes)
    return successes
```

- [ ] **Step 4: Add fetch_detail to HansardClient**

Use Edit on `src/hansard/extract/client.py` to add a method:

```python
    def fetch_detail(self, cache_key: str, api_uuid: str, api_doc_index: int) -> str:
        """Fetch a /isysquery/<uuid>/<n>/doc/ detail page; cache + retry semantics same as get_cached."""
        target = self._resolve_cache_target(cache_key)
        if target.exists():
            return target.read_text("utf-8", errors="replace")
        if self.offline:
            raise RuntimeError(f"cache miss for {cache_key} and offline=True")
        target.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://hansard.parliament.vic.gov.au/isysquery/{api_uuid}/{api_doc_index}/doc/"
        # Reuse retry/backoff machinery via a small wrapper.
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                self.rate.consume()
                client = self._ensure_client()
                r = client.get(url)
                if r.status_code == 429:
                    logger.warning("429 on detail fetch attempt %d; backing off", attempt + 1)
                    if self.on_throttle:
                        self.on_throttle()
                    raise httpx.HTTPStatusError("rate limited", request=r.request, response=r)
                r.raise_for_status()
                body = r.text
                tmp = target.with_suffix(target.suffix + ".tmp")
                tmp.write_text(body, encoding="utf-8")
                os.replace(tmp, target)
                if self.sleep_s > 0:
                    time.sleep(self.sleep_s)
                return body
            except (httpx.TransportError, httpx.HTTPStatusError) as e:
                last_exc = e
                if not self._is_retryable(e):
                    raise
                if attempt < self.max_retries:
                    wait = self.backoff_base_s * (2 ** attempt)
                    if isinstance(e, httpx.HTTPStatusError):
                        ra = e.response.headers.get("Retry-After")
                        if ra and ra.isdigit():
                            wait = float(ra)
                    time.sleep(wait)
                    continue
                raise
        assert last_exc is not None
        raise last_exc
```

- [ ] **Step 5: Run test to verify it passes**

Run: `HANSARD_PG_DSN=... uv run pytest tests/extract/test_orchestrator.py -v`
Expected: 1 passed.

- [ ] **Step 6: Commit**

```bash
git add -f src/hansard/extract/orchestrator.py src/hansard/extract/client.py tests/extract/test_orchestrator.py
git commit -m "extract: orchestrator extract_one_day with parallel details

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

### Task 5.2: Resume support — extract_range over pending_dates

**Files:**
- Modify: `src/hansard/extract/orchestrator.py`
- Modify: `tests/extract/test_orchestrator.py`

- [ ] **Step 1: Write failing test**

```python
def test_extract_range_skips_completed_days(fixtures_dir, conn):
    from datetime import date
    from hansard.extract.client import HansardClient
    from hansard.extract.orchestrator import extract_range
    from hansard.extract.store import log_attempt_completed

    # Pre-mark 2024-08-14 as completed; extract_range should skip it.
    log_attempt_completed(conn, date(2024, 8, 14), speech_count=99, detail_fetched=99)
    client = HansardClient(cache_dir=fixtures_dir, offline=True, sleep_s=0)
    extracted = extract_range(client=client, conn=conn,
                              since=date(2024, 8, 14), until=date(2024, 8, 14))
    assert extracted == {}, "completed day should have been skipped"
```

- [ ] **Step 2: Implement extract_range**

Append to `src/hansard/extract/orchestrator.py`:

```python
def extract_range(
    *, client: HansardClient, conn, since: date_t, until: date_t,
    batch_size: int = 100, detail_workers: int = 5, min_parse_rate: float = 0.8,
) -> dict[date_t, int]:
    """Extract all pending sitting days in [since, until]. Returns {date: speech_count}."""
    pending = pending_dates(conn, since=since, until=until)
    out: dict[date_t, int] = {}
    for d in pending:
        try:
            out[d] = extract_one_day(
                client=client, conn=conn, sitting_date=d,
                batch_size=batch_size, detail_workers=detail_workers,
                min_parse_rate=min_parse_rate,
            )
        except Exception as e:
            logger.error("%s: extraction failed: %s", d.isoformat(), e)
            # Continue with the next day; the failed day stays in pending for next run.
            continue
    return out
```

- [ ] **Step 3: Run test to verify it passes**

Run: `HANSARD_PG_DSN=... uv run pytest tests/extract/test_orchestrator.py -v`
Expected: 2 passed.

- [ ] **Step 4: Commit**

```bash
git add -f src/hansard/extract/orchestrator.py tests/extract/test_orchestrator.py
git commit -m "extract: extract_range with resume from extraction_log

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

## Chunk 6: CLI + integration tests with fixture HTTP server

### Task 6.1: Click CLI entry points

**Files:**
- Create: `src/hansard/cli/__init__.py`
- Create: `src/hansard/cli/main.py`

- [ ] **Step 1: Write the CLI**

```python
# src/hansard/cli/__init__.py
"""Hansard CLI — entry point declared in pyproject.toml."""
```

```python
# src/hansard/cli/main.py
"""hansard <subcommand> CLI."""
from __future__ import annotations

import logging
import os
import sys
from datetime import date, datetime
from pathlib import Path

import click

from hansard.extract.client import HansardClient, TokenBucket
from hansard.extract.orchestrator import extract_one_day, extract_range
from hansard.extract.store import open_db


def _parse_date(s: str) -> date:
    if s == "today":
        return date.today()
    return datetime.strptime(s, "%Y-%m-%d").date()


@click.group()
@click.option("--cache-dir", default=lambda: os.environ.get("HANSARD_CACHE_DIR", "/tank/hansard_cache"),
              show_default=True, type=click.Path(path_type=Path))
@click.option("--rate", default=5.0, show_default=True, help="HTTP requests per second cap.")
@click.option("--workers", default=5, show_default=True, help="Concurrent detail fetches.")
@click.option("--verbose", "-v", is_flag=True)
@click.pass_context
def cli(ctx, cache_dir, rate, workers, verbose):
    """Hansard pipeline CLI."""
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    ctx.ensure_object(dict)
    ctx.obj["cache_dir"] = cache_dir
    ctx.obj["rate"] = rate
    ctx.obj["workers"] = workers


@cli.command()
@click.option("--since", required=True, callback=lambda c, p, v: _parse_date(v))
@click.option("--end", default="today", callback=lambda c, p, v: _parse_date(v))
@click.option("--batch-size", default=100, show_default=True)
@click.option("--dry-run-no-write", is_flag=True, help="Enumerate + parse but skip Postgres writes.")
@click.pass_context
def extract(ctx, since, end, batch_size, dry_run_no_write):
    """Extract speeches from the API into Postgres for the given date range."""
    min_parse_rate = float(os.environ.get("HANSARD_MIN_PARSE_RATE", "0.8"))

    halve_signal = {"halved": False}
    def on_throttle():
        if not halve_signal["halved"]:
            halve_signal["halved"] = True
            click.echo("WARNING: 429 received — halving worker count for the rest of the run", err=True)
            ctx.obj["workers"] = max(1, ctx.obj["workers"] // 2)

    client = HansardClient(
        cache_dir=ctx.obj["cache_dir"],
        rate=TokenBucket(rate_per_sec=ctx.obj["rate"]),
        on_throttle=on_throttle,
    )

    if dry_run_no_write:
        # Run the full enumerate + parse path against a no-op connection that
        # logs but never writes. Verifies that fetches, parsing, and orchestrator
        # logic all work end-to-end without Postgres state changes.
        from hansard.extract.dry_run import NoopConn
        click.echo("dry-run: enumerating + parsing, NO Postgres writes")
        conn = NoopConn()
        out = extract_range(
            client=client, conn=conn, since=since, until=end,
            batch_size=batch_size, detail_workers=ctx.obj["workers"],
            min_parse_rate=min_parse_rate,
        )
        total_speeches = sum(out.values())
        click.echo(f"dry-run done: {len(out)} days enumerated, {total_speeches} speeches parsed (none written)")
        sys.exit(0)

    with open_db() as conn:
        out = extract_range(
            client=client, conn=conn, since=since, until=end,
            batch_size=batch_size, detail_workers=ctx.obj["workers"],
            min_parse_rate=min_parse_rate,
        )
    total_speeches = sum(out.values())
    click.echo(f"done: {len(out)} days extracted, {total_speeches} speeches")


@cli.command("reset-day")
@click.argument("sitting_date", type=str)
@click.pass_context
def reset_day(ctx, sitting_date: str):
    """Invalidate cache and extraction_log entry for one day so it re-extracts."""
    d = _parse_date(sitting_date)
    client = HansardClient(cache_dir=ctx.obj["cache_dir"], offline=True)  # offline: just deleting
    client.invalidate_date(d)
    with open_db() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM extraction_log WHERE sitting_date = %s", (d,))
            cur.execute("DELETE FROM speeches WHERE date = %s AND source_method = 'api'", (d,))
        conn.commit()
    click.echo(f"reset {d}: cache + extraction_log + speeches cleared")


@cli.command()
@click.pass_context
def verify(ctx):
    """Print extraction-log summary: counts by completion status."""
    with open_db() as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT
                count(*) FILTER (WHERE completed = true) AS done,
                count(*) FILTER (WHERE completed = false) AS pending,
                sum(speech_count) FILTER (WHERE completed = true) AS total_speeches
            FROM extraction_log
        """)
        done, pending, total_speeches = cur.fetchone()
    click.echo(f"completed days: {done}")
    click.echo(f"pending days:   {pending}")
    click.echo(f"total speeches: {total_speeches or 0}")


if __name__ == "__main__":
    cli()
```

- [ ] **Step 2: Add the NoopConn helper for dry-run**

Create `src/hansard/extract/dry_run.py`:

```python
"""No-op database connection for dry-run mode.

Implements the minimal psycopg2-compatible surface used by the orchestrator
and store helpers — cursor() with execute() and fetchone()/fetchall() — but
all writes are dropped. Reads always return empty results so pending_dates()
treats every day as pending (the dry-run goal: re-enumerate everything once).
"""
from __future__ import annotations

from datetime import date, timedelta


class NoopCursor:
    description = None
    rowcount = 0

    def execute(self, sql, params=None):
        # Drop writes silently. For pending_dates' SELECT we need to return
        # one row per day in the input range — populate self._rows accordingly.
        sql_l = sql.lower().strip()
        self._rows: list = []
        if "generate_series" in sql_l and params is not None:
            since, until = params[0], params[1]
            d = since
            while d <= until:
                self._rows.append((d,))
                d = d + timedelta(days=1)

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class NoopConn:
    def cursor(self):
        return NoopCursor()

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False
```

- [ ] **Step 3: Smoke test the CLI**

Run: `uv run hansard --help`
Expected: shows the three subcommands (`extract`, `reset-day`, `verify`).

Run: `uv run hansard extract --help`
Expected: shows `--since`, `--end`, `--batch-size`, `--dry-run-no-write`.

- [ ] **Step 4: Commit**

```bash
git add -f src/hansard/cli/__init__.py src/hansard/cli/main.py src/hansard/extract/dry_run.py
git commit -m "extract: Click CLI + NoopConn dry-run helper

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

### Task 6.2: Integration test with fixture HTTP server

**Files:**
- Create: `tests/extract/integration/__init__.py`
- Create: `tests/extract/integration/conftest.py`
- Create: `tests/extract/integration/test_orchestrator_full_day.py`

- [ ] **Step 1: Write fixture HTTP server**

```python
# tests/extract/integration/conftest.py
"""Fixture HTTP server serving canned Hansard HTML for integration tests.

Pattern adopted from tests/download_hansard/ where applicable.
"""
import http.server
import threading
from pathlib import Path
from typing import Callable

import pytest


def make_handler_class():
    """Per-fixture handler class so two parallel tests don't share state."""
    class FixtureHandler(http.server.BaseHTTPRequestHandler):
        routes: dict[str, bytes] = {}

        def do_GET(self):
            for path, body in self.routes.items():
                if self.path.startswith(path):
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(body)
                    return
            self.send_response(404)
            self.end_headers()

        def log_message(self, format, *args):
            pass
    return FixtureHandler


@pytest.fixture
def fixture_server():
    """Yield a (base_url, register) pair. register(path_prefix, body_bytes).

    Each test gets its own handler class so pytest-xdist parallel execution
    cannot cross-contaminate routes.
    """
    Handler = make_handler_class()
    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    def register(path_prefix: str, body: bytes) -> None:
        Handler.routes[path_prefix] = body

    yield f"http://127.0.0.1:{port}", register
    server.shutdown()
    server.server_close()
```

- [ ] **Step 2: Write integration test**

```python
# tests/extract/integration/test_orchestrator_full_day.py
"""End-to-end orchestrator against fixture HTTP server."""
from datetime import date
from pathlib import Path

import pytest

from hansard.extract.client import HansardClient
from hansard.extract.orchestrator import extract_one_day

FIX = Path(__file__).parent.parent / "fixtures"


def test_full_day_extracts_via_fixture_server(fixture_server, tmp_path, conn, monkeypatch):
    """Real client, real fetch_detail/get_cached/_fetch_url_with_retry — only the
    URL templates are repointed at the fixture server. Verifies the production
    code path (retries, atomic writes, throttle hook) actually runs."""
    base_url, register = fixture_server
    register("/search", (FIX / "enum_2024-08-14_p01_bs10.html").read_bytes())
    register("/isysquery/", (FIX / "detail_davis_council.html").read_bytes())

    # Repoint URL templates only — class attributes mean monkeypatch is one line each.
    monkeypatch.setattr(HansardClient, "BASE_URL", f"{base_url}/search")
    monkeypatch.setattr(
        HansardClient, "DETAIL_URL_TEMPLATE",
        f"{base_url}/isysquery/{{uuid}}/{{n}}/doc/",
    )
    # Strategy-A pagination only: also repoint the enum-page template if present.
    if hasattr(HansardClient, "ENUM_PAGE_URL_TEMPLATE"):
        monkeypatch.setattr(
            HansardClient, "ENUM_PAGE_URL_TEMPLATE",
            f"{base_url}/isysquery/{{uuid}}/{{page}}/results/",
        )

    cache = tmp_path / "cache"
    client = HansardClient(cache_dir=cache, sleep_s=0)
    n = extract_one_day(client=client, conn=conn, sitting_date=date(2099, 6, 1), batch_size=10)
    conn.commit()
    assert n >= 1
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM speeches WHERE date='2099-06-01' AND source_method='api'")
        assert cur.fetchone()[0] == n
```

- [ ] **Step 3: Run integration test**

Run: `HANSARD_PG_DSN=... uv run pytest tests/extract/integration/ -v`
Expected: 1 passed.

- [ ] **Step 4: Commit**

```bash
git add -f tests/extract/integration/
git commit -m "extract: integration test against fixture HTTP server

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

### Task 6.3: Resume + cache-invalidate integration tests

**Files:**
- Create: `tests/extract/integration/test_orchestrator_resume.py`
- Create: `tests/extract/integration/test_orchestrator_invalidate.py`

- [ ] **Step 1: Resume test**

```python
# tests/extract/integration/test_orchestrator_resume.py
"""Resume semantics: completed days are skipped on re-run."""
from datetime import date

from hansard.extract.client import HansardClient
from hansard.extract.orchestrator import extract_range
from hansard.extract.store import log_attempt_completed


def test_resume_skips_completed(tmp_path, conn):
    log_attempt_completed(conn, date(2024, 8, 14), speech_count=42, detail_fetched=42)
    client = HansardClient(cache_dir=tmp_path / "cache", offline=True, sleep_s=0)
    out = extract_range(client=client, conn=conn,
                        since=date(2024, 8, 14), until=date(2024, 8, 14))
    assert out == {}, "completed day must not be re-extracted"
```

- [ ] **Step 2: Cache-invalidate test**

```python
# tests/extract/integration/test_orchestrator_invalidate.py
"""After invalidate_date + reset-day, the next run re-fetches."""
from datetime import date
from pathlib import Path

from hansard.extract.client import HansardClient

FIX = Path(__file__).parent.parent / "fixtures"


def test_invalidate_removes_cached_files(tmp_path):
    cache = tmp_path / "cache"
    (cache / "enum").mkdir(parents=True)
    (cache / "detail" / "2024-08-14").mkdir(parents=True)
    (cache / "enum" / "2024-08-14_p01.html").write_text("a")
    (cache / "detail" / "2024-08-14" / "001.html").write_text("b")

    client = HansardClient(cache_dir=cache, offline=True, sleep_s=0)
    client.invalidate_date(date(2024, 8, 14))

    assert not (cache / "enum" / "2024-08-14_p01.html").exists()
    assert not (cache / "detail" / "2024-08-14").exists()
```

- [ ] **Step 3: Run all integration tests**

Run: `HANSARD_PG_DSN=... uv run pytest tests/extract/integration/ -v`
Expected: 3 passed.

- [ ] **Step 4: Commit**

```bash
git add -f tests/extract/integration/test_orchestrator_resume.py \
            tests/extract/integration/test_orchestrator_invalidate.py
git commit -m "extract: resume + cache-invalidate integration tests

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

---

## Chunk 7: E2E test, production extraction, cleanup, CLAUDE.md update

### Task 7.1: E2E test against the live API

**Files:**
- Create: `tests/e2e/__init__.py` (if missing)
- Create: `tests/e2e/test_extract_live.py`
- Modify: `pyproject.toml` (add `[tool.pytest.ini_options].markers`)

- [ ] **Step 1: Register the e2e marker**

Append to `pyproject.toml` `[tool.pytest.ini_options]`:

```toml
markers = [
    "e2e: hits the live Hansard API; opt in with HANSARD_E2E=1 or `pytest -m e2e`",
]
```

- [ ] **Step 2: Write E2E test**

```python
# tests/e2e/test_extract_live.py
"""End-to-end against the real Vic Parliament Hansard API.

Skipped unless HANSARD_E2E=1 is set. Hits ~10–20 live HTTP requests with
caching, so re-runs are ~free after the first.
"""
import os
from datetime import date
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("HANSARD_E2E") != "1",
                                 reason="set HANSARD_E2E=1 to run live API tests")


def test_extract_2024_08_14_finds_davis_speech(tmp_path, conn):
    from hansard.extract.client import HansardClient
    from hansard.extract.orchestrator import extract_one_day

    cache = tmp_path / "cache"
    client = HansardClient(cache_dir=cache, sleep_s=1.0, rate=None)  # default 5 rps
    n = extract_one_day(client=client, conn=conn, sitting_date=date(2024, 8, 14),
                       batch_size=100, detail_workers=3)
    assert n > 50, f"expected ≥50 speeches for 14 Aug 2024, got {n}"

    with conn.cursor() as cur:
        cur.execute("""
            SELECT count(*) FROM speeches
            WHERE date='2024-08-14' AND source_method='api'
              AND speaker ILIKE '%David Davis%'
        """)
        davis_count = cur.fetchone()[0]
    assert davis_count >= 1, "David Davis should have at least one speech on 2024-08-14"

    # Spot-check the known speech contains the diagnostic phrase.
    with conn.cursor() as cur:
        cur.execute("""
            SELECT text FROM speeches
            WHERE date='2024-08-14' AND source_method='api'
              AND text ILIKE '%transitioning from coal to gas%'
            LIMIT 1
        """)
        row = cur.fetchone()
    assert row is not None, "the well-known 'transitioning from coal to gas' phrase should be present"
```

- [ ] **Step 3: Run E2E test**

Run: `HANSARD_E2E=1 HANSARD_PG_DSN=... uv run pytest tests/e2e/test_extract_live.py -v -m e2e`
Expected: 1 passed (≤ 5 minutes wall-clock).

- [ ] **Step 4: Commit**

```bash
git add -f tests/e2e/test_extract_live.py pyproject.toml
git commit -m "extract: E2E test against live Hansard API for 2024-08-14

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

### Task 7.2: Production extraction run (Phase 1b)

This task runs on totoro inside tmux; the agent should ssh in, set up the session, and monitor.

- [ ] **Step 1: Push code to totoro**

Run: `git push origin master && ssh totoro 'cd /tank/code/hansard && git pull --ff-only'`
Expected: pull succeeds, working tree clean.

- [ ] **Step 2: Sync deps on totoro**

Run: `ssh totoro 'cd /tank/code/hansard && uv sync --group dev'`
Expected: deps installed, no errors.

- [ ] **Step 3: Smoke E2E on totoro for one day**

Run on totoro:
```bash
ssh totoro 'cd /tank/code/hansard && \
  HANSARD_PG_DSN="host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev" \
  HANSARD_CACHE_DIR=/tank/hansard_cache \
  uv run hansard extract --since 2024-08-14 --end 2024-08-14 -v'
```
Expected: extracts ~309 speeches in ~2 minutes; CLI prints `done: 1 days extracted, ~309 speeches`.

- [ ] **Step 4: Verify on totoro**

Run:
```bash
ssh totoro 'PGPASSWORD=hansard_dev psql -h localhost -p 5433 -U hansard_svc -d hansard <<SQL
SELECT count(*) FROM speeches WHERE date='\''2024-08-14'\'' AND source_method='\''api'\'';
SELECT speaker, length(text), debate_title FROM speeches
  WHERE date='\''2024-08-14'\'' AND source_method='\''api'\'' AND speaker ILIKE '\''%Davis%'\''
  LIMIT 5;
SQL'
```
Expected: count ≥ 250; David Davis row visible with text length > 1000.

- [ ] **Step 5: Launch full production extraction in tmux**

Run on totoro:
```bash
ssh totoro 'tmux new-session -d -s hansard_extract \
  "cd /tank/code/hansard && \
   HANSARD_PG_DSN=\"host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev\" \
   HANSARD_CACHE_DIR=/tank/hansard_cache \
   uv run hansard extract --since 2016-01-01 --end today -v 2>&1 | tee extract_run_$(date -I).log"'
```
Expected: tmux session started; log file appears in `/tank/code/hansard/`.

- [ ] **Step 6: Monitor extraction (poll periodically)**

Run: `ssh totoro 'tail -50 /tank/code/hansard/extract_run_*.log | tail -50'`
Expected: progress lines showing days completing. If stuck or 429-throttled for >30 minutes, pause and investigate.

Re-poll every 30–60 minutes until the tmux session exits cleanly. Total expected wall-clock: 3–6 hours.

- [ ] **Step 7: Verify final extraction state**

Run:
```bash
ssh totoro 'PGPASSWORD=hansard_dev psql -h localhost -p 5433 -U hansard_svc -d hansard <<SQL
SELECT count(*) FILTER (WHERE completed=true) AS done,
       count(*) FILTER (WHERE completed=false) AS pending,
       sum(speech_count) FILTER (WHERE completed=true) AS api_speeches
FROM extraction_log;
SELECT count(*) FROM speeches WHERE source_method='\''api'\'';
SQL'
```
Expected: `pending=0` (or a small number of definitively non-sitting days); `api_speeches` ≥ 100,000.

If pending > 0, investigate `last_error` column in `extraction_log` and selectively re-run with `hansard extract --since <date> --end <date>` for affected days.

### Task 7.3: Embeddings backfill

- [ ] **Step 1: Run embed.py over new speeches**

Run on totoro:
```bash
ssh totoro 'cd /tank/code/hansard && \
  HANSARD_PG_DSN="host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev" \
  uv run python web/db/embed.py 2>&1 | tee embed_run_$(date -I).log'
```
Expected: chunks count grows by 5–15× the number of new speeches. May take several hours.

- [ ] **Step 2: Verify chunks count**

Run:
```bash
ssh totoro 'PGPASSWORD=hansard_dev psql -h localhost -p 5433 -U hansard_svc -d hansard <<SQL
SELECT
  (SELECT count(*) FROM speeches WHERE source_method='\''api'\'') AS api_speeches,
  (SELECT count(*) FROM chunks c JOIN speeches s ON c.speech_id=s.id WHERE s.source_method='\''api'\'') AS api_chunks;
SQL'
```
Expected: `api_chunks` is roughly 5–15× `api_speeches`.

### Task 7.4: Spot-check via web UI

- [ ] **Step 1: Confirm web UI is healthy**

Run: `curl -fsS https://hansard.realmindsai.com.au/ -o /dev/null -w "%{http_code}\n"`
Expected: `200`.

- [ ] **Step 2: Pick 5 random recent sitting dates and visit them**

Run on totoro to get random dates:
```bash
ssh totoro 'PGPASSWORD=hansard_dev psql -h localhost -p 5433 -U hansard_svc -d hansard -t -c \
  "SELECT date FROM speeches WHERE source_method='\''api'\'' GROUP BY date ORDER BY random() LIMIT 5"'
```

For each date, manually visit the site (or use search) to confirm speeches render correctly with members + party tags.

If anything looks broken, STOP and investigate before the legacy purge in 7.5.

### Task 7.5: Phase 1c cleanup — purge legacy + delete obsolete code

This step is destructive. Run only after 7.1–7.4 are all green.

- [ ] **Step 1a: Dry-run the legacy purge — show counts but don't commit**

Run:
```bash
ssh totoro 'PGPASSWORD=hansard_dev psql -h localhost -p 5433 -U hansard_svc -d hansard <<SQL
BEGIN;
DELETE FROM speeches WHERE source_method = '\''sqlite_migration_legacy'\'';
SELECT
    (SELECT count(*) FROM speeches WHERE source_method = '\''sqlite_migration_legacy'\'') AS remaining_legacy,
    (SELECT count(*) FROM speeches WHERE source_method = '\''api'\'')                     AS api_kept,
    (SELECT count(*) FROM chunks)                                                         AS chunks_remaining;
ROLLBACK;
SQL'
```
Expected: `remaining_legacy = 0`; `api_kept` matches Task 7.2 step 7; `chunks_remaining` matches Task 7.3 step 2.

If those numbers look wrong, **STOP** and investigate. Do NOT proceed to step 1b.

- [ ] **Step 1b: Commit the legacy purge**

Run:
```bash
ssh totoro 'PGPASSWORD=hansard_dev psql -h localhost -p 5433 -U hansard_svc -d hansard \
  -c "BEGIN; DELETE FROM speeches WHERE source_method = '\''sqlite_migration_legacy'\''; COMMIT;"'
```
Expected: `DELETE 212502` (or whatever count step 1a showed).

- [ ] **Step 2: Rebuild speakers from canonical data**

Run:
```bash
ssh totoro 'cd /tank/code/hansard && uv run python -c "
from hansard.extract.store import open_db, rebuild_speakers
with open_db() as conn:
    n = rebuild_speakers(conn)
    print(f\"speakers rebuilt: {n}\")
"'
```
Expected: speakers count is plausible (200–400 distinct members for a 10-year window).

- [ ] **Step 3: Delete obsolete code branches**

Run locally:
```bash
git rm -rf src/hansard/parsers/ src/hansard/llm/ src/hansard/storage/ src/hansard/core/ \
           src/hansard/web/ \
           src/hansard/cli/batch_processor.py src/hansard/cli/analyzers.py src/hansard/cli/commands.py \
           web/db/migrate.py \
           deploy/hansard.service deploy/hansard.env \
           hansard2db.py run_hansard2db.py download_pdfs.sh

git commit -m "$(cat <<'EOF'
extract: delete obsolete docling+parser+classifier branch

Replaced by API-extraction pipeline (src/hansard/extract/).
The deleted SQLite-era code is fully superseded by the new direct-to-Postgres
ingest. Stale deploy/hansard.service was never installed on totoro; live unit
is web/hansard.service (unchanged). Archived behaviour preserved in git history.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

- [ ] **Step 4: Rename on-disk SQLite DBs (deviation from spec — safer)**

The spec step 11 says "delete `parliament_hansard.db`". This plan **renames** instead, preserving a 7-day grace window for rollback. The actual deletion is scheduled via `at` on each machine immediately after the rename, so the cleanup is self-orchestrating — no human follow-up required, no separate calendar reminder to forget.

Run on totoro:
```bash
ssh totoro 'cd /tank/code/hansard && \
  ls -la parliament_hansard.db && \
  TODAY=$(date -I) && \
  mv parliament_hansard.db parliament_hansard.db.deleted_${TODAY} && \
  CLEANUP_DATE=$(date -I -d "+7 days") && \
  at 09:00 ${CLEANUP_DATE} <<EOF
cd /tank/code/hansard
# Pre-flight: verify Phase 1c is still in place before deleting
if ! git log --oneline -50 | grep -q "Update CLAUDE.md to reflect API-extraction"; then
  echo "Phase 1c CLAUDE.md commit missing — aborting cleanup" | mail -s "hansard SQLite cleanup ABORTED on totoro" dewoller@gmail.com
  exit 1
fi
if ! curl -fsS https://hansard.realmindsai.com.au/ -o /dev/null; then
  echo "Web UI not responding — aborting cleanup" | mail -s "hansard SQLite cleanup ABORTED on totoro" dewoller@gmail.com
  exit 1
fi
if ! systemctl is-active hansard.service | grep -q active; then
  echo "hansard.service not active — aborting cleanup" | mail -s "hansard SQLite cleanup ABORTED on totoro" dewoller@gmail.com
  exit 1
fi
# All checks pass; proceed with the deletion
rm -v parliament_hansard.db.deleted_* 2>&1 | mail -s "hansard SQLite cleanup DONE on totoro" dewoller@gmail.com
EOF
  echo "totoro: SQLite DB renamed; cleanup at-job scheduled for ${CLEANUP_DATE} 09:00"'
```

Then locally on dewlap4:
```bash
TODAY=$(date -I)
LOCAL_DB=/Users/dewoller/code/personal/hansard/parliament_hansard.db
if [ -f "$LOCAL_DB" ]; then
  mv "$LOCAL_DB" "${LOCAL_DB}.deleted_${TODAY}"
  CLEANUP_DATE=$(date -I -v+7d 2>/dev/null || date -I -d "+7 days")  # macOS vs GNU date
  echo "rm -v ${LOCAL_DB}.deleted_*" | at 09:00 "$CLEANUP_DATE"
  echo "dewlap4: SQLite DB renamed; cleanup at-job scheduled for ${CLEANUP_DATE} 09:00"
fi
```

Verify the at-jobs are queued:
```bash
ssh totoro 'atq'
atq  # local
```
Expected: one queued job per machine, dated 7 days hence.

- [ ] **Step 5: Push deletions**

Run: `git push origin master && ssh totoro 'cd /tank/code/hansard && git pull --ff-only'`

- [ ] **Step 6: Restart web UI to verify it still works after the deletions**

Run: `ssh totoro 'sudo systemctl restart hansard.service && sleep 5 && systemctl is-active hansard.service && curl -fsS https://hansard.realmindsai.com.au/ -o /dev/null -w "%{http_code}\n"'`
Expected: `active` and `200`.

### Task 7.6: Update CLAUDE.md

- [ ] **Step 1: Update the Pipeline stages table in CLAUDE.md**

Use Edit on `/Users/dewoller/code/personal/hansard/CLAUDE.md` to replace the `## Pipeline stages — current state` table with:

```markdown
## Pipeline stages — current state

| Stage | Code | Output | Status |
|---|---|---|---|
| 1. Scrape PDFs | `download_hansard/` (bash, idempotent) | `hansard_pdfs/*.pdf` | Working. Weekly cron Sun 02:00 on totoro. Reference archive only — no longer feeds the speech corpus. |
| 2. API extract | `src/hansard/extract/` + `hansard extract` CLI | `speeches`/`speakers` rows in Postgres `hansard` | Working. Phase 1: 2016-present (~150k speeches). Cache under `/tank/hansard_cache/`. |
| 3. Embeddings  | `web/db/embed.py` | `chunks` rows + vector(1024) embeddings | Working. Run after each extraction batch. |
| 4. Web UI      | `web/app/` + `web/hansard.service` | FastAPI on totoro:8200 | Working. Reads Postgres `speeches`/`chunks`/`speakers`. |
```

Replace the corresponding "Key paths" section to remove the SQLite + docling references and add the `/tank/hansard_cache/` reference.

- [ ] **Step 2: Commit CLAUDE.md update**

```bash
git add CLAUDE.md
git commit -m "Update CLAUDE.md to reflect API-extraction pipeline

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
git push origin master
```

---

## Done

After Task 7.6, Phase 1 is complete. The at-jobs scheduled in Task 7.5 step 4 will fire 7 days later and email the result; no further human action required for the SQLite-file cleanup.

Verification gates:
- `extraction_log` shows ≥ ~250 completed days for 2016-present.
- `speeches` source_method='api' ≥ 100k rows.
- `speakers` table has 200–400 distinct members.
- Web UI renders 5 random recent sitting days.
- Old SQLite + docling branch fully deleted from the repo and the running deploy.

Phase 2 work (out of scope here, future spec):
- 1991–2015 backfill (`hansard extract --since 1991-01-01 --end 2015-12-31`).
- Steady-state weekly cron (`hansard extract --since today-14d --end today`).
- Proof→Final flip refresh semantics.

