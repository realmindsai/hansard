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
