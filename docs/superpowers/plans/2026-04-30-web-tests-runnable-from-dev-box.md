# Web Tests Runnable From Dev Box — Implementation Plan

> **For agentic workers:** REQUIRED: Use superpowers:subagent-driven-development (if subagents available) or superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `tests/web/` skip-clean from dewlap4 (off-box) — current 4 failed + 7 errored becomes ~23 passed + ~13 skipped + 0 failed + 0 errored. On totoro all 36 still pass.

**Architecture:** Mirror the env-gate pattern already in `tests/extract/conftest.py`. Honour `HANSARD_PG_DSN` for Postgres, add a session-scoped `encoder_available` fixture that probes `/v1/models` once and `pytest.skip`s dependent tests if down. Drop hardcoded `EMBED_URL`/`EMBED_MODEL` constants from `web/app/search.py` in favour of the existing `web/app/config.py` settings.

**Tech Stack:** Python 3.12, pytest, httpx, psycopg2, FastAPI, pydantic-settings.

**Spec:** `docs/superpowers/specs/2026-04-29-web-tests-runnable-from-dev-box-design.md`

---

## Conventions

- All paths relative to `/Users/dewoller/code/personal/hansard/` unless absolute.
- All Python via `uv run` so it picks up the repo `.venv`.
- Repo `.gitignore` excludes `*.py`; use `git add -f` for the test files and `web/app/search.py`.
- Commits use the project convention: imperative subject ≤70 chars, `Co-Authored-By: Claude Opus 4.7` for spec-driven commits.
- TDD shape doesn't quite apply here — these are test-infrastructure changes. Each task ends with a verification command that confirms the right number of passes/skips/failures.

---

## Chunk 1: Make tests/web/ runnable from dev box

### Task 1: Drop hardcoded encoder constants in web/app/search.py

**Files:**
- Modify: `web/app/search.py`

The spec calls for `EMBED_URL` and `EMBED_MODEL` to read from `settings.embed_url` / `settings.embed_model` (already in `web/app/config.py`). This is a behaviour-preserving refactor — production defaults match the hardcoded values exactly — and isolates the test changes that follow from any production-side wiring concerns.

- [ ] **Step 1: Edit `web/app/search.py`**

Use Edit on `web/app/search.py`. Find:

```python
import httpx

EMBED_URL = "http://localhost:8080/v1/embeddings"
EMBED_MODEL = "bge-large-en-v1.5"
```

Replace with:

```python
import httpx

from .config import settings

EMBED_URL = settings.embed_url
EMBED_MODEL = settings.embed_model
```

- [ ] **Step 2: Quick local import check**

Catches import-cycle / typo issues without round-tripping through totoro:

```bash
cd /Users/dewoller/code/personal/hansard
uv run python -c "from web.app.search import EMBED_URL, EMBED_MODEL; print(EMBED_URL, EMBED_MODEL)"
```
Expected: prints `http://localhost:8080/v1/embeddings bge-large-en-v1.5` (the default values from `web/app/config.py`).

- [ ] **Step 3: Verify behaviour is unchanged on totoro**

Run on totoro (where the encoder is reachable):

```bash
ssh totoro 'cd /tank/code/hansard && \
  HANSARD_PG_DSN="host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev" \
  uv run pytest tests/web/ -v 2>&1 | tail -10'
```

Expected: `36 passed in <time>` — same as before this task (the refactor is behaviour-preserving on totoro because `settings.embed_url` defaults to the same string the hardcoded constant had).

If this run fails or any test count differs from 36, STOP — the refactor changed behaviour and needs investigation before proceeding.

- [ ] **Step 4: Commit**

```bash
git add -f web/app/search.py
git commit -m "$(cat <<'EOF'
web: search.py uses settings.embed_url/embed_model instead of hardcoded

config.py already declares these as pydantic-settings fields, so
duplicating them as module constants was gratuitous. Behaviour-
preserving on totoro (defaults match the hardcoded values).

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task 2: tests/web/conftest.py — env-gate + encoder probe

**Files:**
- Modify: `tests/web/conftest.py`

Replace the file's contents wholesale. Current 18-line file becomes ~50 lines covering: header comment, `HANSARD_PG_DSN` env-var support, `pg_conn` skip-on-unreachable, new `encoder_available` session fixture.

- [ ] **Step 1: Replace `tests/web/conftest.py` content**

Use Write on `tests/web/conftest.py`. Replace the whole file with:

```python
"""Shared fixtures for tests/web/.

Pattern (mirrors tests/extract/conftest.py):
- Tests that need Postgres take the `pg_conn` fixture. The DSN comes from
  the HANSARD_PG_DSN env var with a totoro-localhost default; if Pg is not
  reachable the fixture skips silently. Off-box dev runs need an SSH tunnel:
      ssh -f -N -L 15433:localhost:5433 totoro
      HANSARD_PG_DSN="host=localhost port=15433 ..." uv run pytest tests/web/
- Tests that fire an embedding (call embed_query, call hybrid_search, or hit
  a route that ends up calling embed_query) must additionally take the
  `encoder_available` fixture, which probes the configured BGE endpoint once
  per session and skips dependent tests if the encoder is down.
- Reachability-driven skipping is intentional. We do NOT mock the encoder
  or Pg — a passing mock doesn't prove the real services work.
"""
import os

import httpx
import psycopg2
import pytest
from fastapi.testclient import TestClient

PG_DSN = os.environ.get(
    "HANSARD_PG_DSN",
    "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev",
)


@pytest.fixture(scope="session")
def pg_conn():
    """Open a Pg connection or skip the dependent test if unreachable."""
    try:
        conn = psycopg2.connect(PG_DSN, connect_timeout=2)
    except psycopg2.OperationalError as e:
        pytest.skip(f"Postgres not reachable at {PG_DSN!r}: {e}")
    yield conn
    conn.close()


@pytest.fixture(scope="session")
def client():
    from web.app.main import app
    return TestClient(app)


@pytest.fixture(scope="session")
def encoder_available():
    """Probe the BGE encoder once per session; skip dependent tests if down.

    Probes /v1/models (cheap, side-effect-free) rather than firing a real
    embedding to test reachability.
    """
    from web.app.config import settings

    models_url = settings.embed_url.rsplit("/v1/", 1)[0] + "/v1/models"
    try:
        response = httpx.get(models_url, timeout=2.0)
    except (httpx.ConnectError, httpx.TimeoutException) as exc:
        pytest.skip(f"Encoder not reachable at {settings.embed_url}: {exc}")
    if response.status_code != 200:
        pytest.skip(
            f"Encoder responded {response.status_code} at {settings.embed_url}"
        )
    return True
```

- [ ] **Step 2: Verify dev-box behaviour with no tunnel**

Run from local repo:

```bash
cd /Users/dewoller/code/personal/hansard
uv run pytest tests/web/ 2>&1 | tail -3
```

Expected: the 7 prior `psycopg2.OperationalError` errors are now skipped (fixture skip, not error). The 4 prior `httpx.ConnectError` failures still fail because Tasks 3 and 4 haven't wired `encoder_available` into them yet.

Concrete numbers: ~24 passed, ~7 skipped, **4 failed**, 0 errored. The "4 failed" is the expected intermediate state after Task 2 alone.

- [ ] **Step 3: Verify totoro behaviour is unchanged**

```bash
ssh totoro 'cd /tank/code/hansard && \
  HANSARD_PG_DSN="host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev" \
  uv run pytest tests/web/ 2>&1 | tail -3'
```

Expected: `36 passed`. (No skips on totoro — both Pg and encoder are localhost.)

- [ ] **Step 4: Commit**

```bash
git add -f tests/web/conftest.py
git commit -m "$(cat <<'EOF'
test: tests/web/ honours HANSARD_PG_DSN and probes encoder

Brings tests/web/ in line with the tests/extract/conftest.py pattern
so off-box runs from dewlap4 skip cleanly instead of erroring.
encoder_available fixture probes /v1/models once per session.

After this commit: dev box no-tunnel run shows 0 errors but still 4
failures from tests that fire embeddings — those get the
encoder_available fixture wired in tasks 3-4.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task 3: Wire encoder_available into tests/web/test_search.py

**Files:**
- Modify: `tests/web/test_search.py`

Five tests need the fixture: one in `TestEmbedQuery`, four in `TestHybridSearch`. The `TestHybridSearch` tests already take `pg_conn`; add `encoder_available` alongside.

- [ ] **Step 1: Edit each test signature**

Use Edit on `tests/web/test_search.py` to add the fixture parameter to each test signature. Five edits:

(a) `test_embed_query_returns_1024_floats(self)` → `test_embed_query_returns_1024_floats(self, encoder_available)`

(b) `test_hybrid_search_returns_results(self, pg_conn)` → `test_hybrid_search_returns_results(self, pg_conn, encoder_available)`

(c) `test_hybrid_search_limit_respected(self, pg_conn)` → `test_hybrid_search_limit_respected(self, pg_conn, encoder_available)`

(d) `test_hybrid_search_speaker_filter(self, pg_conn)` → `test_hybrid_search_speaker_filter(self, pg_conn, encoder_available)`

(e) `test_hybrid_search_empty_query_doesnt_crash(self, pg_conn)` → `test_hybrid_search_empty_query_doesnt_crash(self, pg_conn, encoder_available)`

The fixture isn't *used* inside the tests — its presence in the parameter list is what triggers pytest's session-scoped probe and the skip if unreachable. Don't add `assert encoder_available` or similar; the parameter is the whole interface.

- [ ] **Step 2: Verify dev-box behaviour**

```bash
cd /Users/dewoller/code/personal/hansard
uv run pytest tests/web/test_search.py 2>&1 | tail -3
```

Expected on dev box no-tunnel: `0 passed, 5 skipped` for `tests/web/test_search.py` alone — the 1 `TestEmbedQuery` and 4 `TestHybridSearch` tests all gate on encoder/Pg. Previously this file was producing the `httpx.ConnectError` failure on `test_embed_query_returns_1024_floats`; now it skips cleanly.

Run the full directory too:

```bash
uv run pytest tests/web/ 2>&1 | tail -3
```

The 4 originally-failing tests across the whole `tests/web/` are:
1. `test_app.py::test_search_post`
2. `test_app.py::test_ask_post_returns_stream`
3. `test_app.py::test_search_post_has_gazette_results`
4. `test_search.py::TestEmbedQuery::test_embed_query_returns_1024_floats`

After Task 3 (only this task wires test_search.py): #4 now skips, but #1–#3 still fail (Task 4 fixes them).

**Expected acceptance signal at end of Task 3: exactly 3 failed, 0 errored.** Pass and skip counts may vary slightly with future test additions; only the failed/errored counts are load-bearing for this checkpoint.

- [ ] **Step 3: Verify totoro behaviour**

```bash
ssh totoro 'cd /tank/code/hansard && \
  HANSARD_PG_DSN="host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev" \
  uv run pytest tests/web/ 2>&1 | tail -3'
```

Expected: `36 passed`.

- [ ] **Step 4: Commit**

```bash
git add -f tests/web/test_search.py
git commit -m "$(cat <<'EOF'
test: gate tests/web/test_search.py on encoder reachability

Adds encoder_available fixture to TestEmbedQuery::* and all four
TestHybridSearch::* tests so dev-box runs without a local encoder
skip cleanly instead of failing with httpx.ConnectError.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task 4: Wire encoder_available into tests/web/test_app.py

**Files:**
- Modify: `tests/web/test_app.py`

Three tests need the fixture, all `client`-driven route tests that POST a query and end up calling `embed_query` server-side. Per the spec, do NOT add the fixture to the GET-only template renders (`test_rag_panel_renders`, `test_rag_panel_with_speaker`, `test_search_overlay`, `test_search_get_route`, `test_ask_get_route`) or to `test_search_post_requires_q` (which 422s on validation before any embedding happens).

- [ ] **Step 1: Edit each test signature**

Use Edit on `tests/web/test_app.py`:

(a) `def test_search_post(client):` → `def test_search_post(client, encoder_available):`

(b) `def test_search_post_has_gazette_results(client):` → `def test_search_post_has_gazette_results(client, encoder_available):`

(c) `def test_ask_post_returns_stream(client):` → `def test_ask_post_returns_stream(client, encoder_available):`

Same as Task 3: don't reference `encoder_available` in the body — the parameter is the whole interface.

- [ ] **Step 2: Verify dev-box final state**

```bash
cd /Users/dewoller/code/personal/hansard
uv run pytest tests/web/ 2>&1 | tail -3
```

Expected: **0 failed, 0 errored.** Roughly `23 passed, 13 skipped` per the spec's expected math (the union of Pg-only skips + encoder-only skips + Pg+encoder skips, deduped).

The spec gives the math: 7 tests need `pg_conn` (`TestHybridSearch::*` × 4 plus 3 `test_app.py` tests reading from speeches), 6 tests need `encoder_available` only (`test_embed_query_returns_1024_floats`, `test_search_post`, `test_search_post_has_gazette_results`, `test_ask_post_returns_stream`, plus 2 route-touching tests that fire embeddings if those exist), and the 4 `TestHybridSearch::*` tests need both. Distinct skipped: ~13.

Acceptance: **0 failed, 0 errored**, and at least 20 passed (the bulk of the test_filters / test_party / static-asset / GET-route tests that don't need either dep).

- [ ] **Step 3: Verify dev-box with SSH tunnel**

```bash
ssh -f -N -L 15433:localhost:5433 totoro
HANSARD_PG_DSN="host=localhost port=15433 dbname=hansard user=hansard_svc password=hansard_dev" \
  uv run pytest tests/web/ 2>&1 | tail -3
pkill -f "ssh -f -N -L 15433"
```

Expected: more passes than no-tunnel (the 7 Pg-dependent tests now pass), but the 6 encoder-only tests still skip. Roughly `30 passed, 6 skipped, 0 failed, 0 errored`.

- [ ] **Step 4: Verify totoro behaviour is unchanged**

```bash
ssh totoro 'cd /tank/code/hansard && \
  HANSARD_PG_DSN="host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev" \
  uv run pytest tests/web/ 2>&1 | tail -3'
```

Expected: `36 passed`. This is the load-bearing assertion — totoro must keep passing all tests; the dev-box skips are a strict outer envelope.

- [ ] **Step 5: Commit**

```bash
git add -f tests/web/test_app.py
git commit -m "$(cat <<'EOF'
test: gate tests/web/test_app.py POST tests on encoder reachability

Adds encoder_available fixture only to the three POST-route tests
that actually fire embeddings server-side. GET-only template-render
tests and the 422-validation test stay unchanged.

After this: dev-box no-tunnel run is ~23 passed / ~13 skipped / 0
fail / 0 error. Totoro 36 passed unchanged.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task 5: Push + final verification

- [ ] **Step 1: Push to origin**

```bash
git push origin master
```

- [ ] **Step 2: Pull on totoro and run the full suite**

```bash
ssh totoro 'cd /tank/code/hansard && git pull --ff-only && \
  HANSARD_PG_DSN="host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev" \
  uv run pytest tests/web/ tests/extract/ 2>&1 | tail -5'
```

Expected: all tests pass on totoro. The web suite stays at 36 passed; the extract suite count is unchanged from its pre-plan baseline (45 at the time of writing). Concretely: 0 failed, 0 errored is the load-bearing assertion; absolute totals are illustrative.

- [ ] **Step 3: Final dev-box check**

```bash
cd /Users/dewoller/code/personal/hansard
uv run pytest tests/web/ tests/extract/ 2>&1 | tail -5
```

Expected: 0 failed, 0 errored. Web shows ~23 passed / ~13 skipped; extract shows the existing pattern (Pg-needing tests skip without a tunnel).

- [ ] **Step 4: Confirm no working-tree drift**

```bash
git status -sb
```

Expected: clean working tree (only untracked operational files like `.claude/`, `.superpowers/`, `htmlcov/`, etc. — no modified or staged files).

---

## Done

After Task 5, the spec's success criteria are met:
- ✅ Dev-box no-tunnel: ~23 passed / ~13 skipped / 0 fail / 0 error
- ✅ Dev-box with SSH tunnel: ~30 passed / ~6 skipped / 0 fail / 0 error
- ✅ Totoro: 36 passed / 0 skipped (unchanged)
- ✅ `web/app/search.py` no longer hardcodes encoder URL/model — reads from settings
- ✅ Header comment in `tests/web/conftest.py` documents the env-gate + reachability-probe pattern for future contributors

No follow-up work; this is a one-shot spec.
