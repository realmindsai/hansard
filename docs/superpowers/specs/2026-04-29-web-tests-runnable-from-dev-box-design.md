# Web Tests Runnable From Dev Box — Design

**Date:** 2026-04-29
**Status:** Draft, pending review
**Spec scope:** small — ~20 lines of test infrastructure changes plus a 1-line code cleanup
**Codebase:** `/Users/dewoller/code/personal/hansard/`

---

## Overview

`tests/web/` currently fails noisily when run from dev box (dewlap4): 4 `httpx.ConnectError` (encoder unreachable) and 7 `psycopg2.OperationalError` (Postgres unreachable). Both happen because the test fixtures hardcode `localhost` for the BGE embedding endpoint and the Postgres DSN, but neither service runs on the dev box — they're on totoro.

The same 36 tests pass cleanly when run on totoro (encoder local, Pg local). The dev-box failures are environmental, not regressions.

This spec captures the small change needed to make those tests **skip cleanly** from dev box rather than error, so future v2 regressions get caught locally before deploy. It mirrors the pattern already used in `tests/extract/conftest.py`, which honours `HANSARD_PG_DSN` and skips silently when the env var is unset.

---

## Goals

- Running `uv run pytest tests/web/` from dev box without an SSH tunnel or local encoder yields **0 failures, 0 errors** — only `passed` and `skipped`.
- Running with an SSH tunnel set via `HANSARD_PG_DSN=host=localhost port=15433 ...` makes Pg-dependent tests pass; encoder-dependent tests still skip if no local encoder is reachable.
- Running on totoro (where both deps are localhost) is unchanged — all 36 pass.
- The skip behaviour is silent (no warnings, no surprises). The skip *reason* is informative when surfaced via `pytest -v`.

---

## Non-goals

- **Mocking the encoder.** A passing mock doesn't prove the real encoder works; the integration value of these tests is checking real wiring. Skip-if-unreachable preserves honest signal.
- **Mocking Postgres.** Same reasoning. Real Pg state and pgvector index behaviour matter.
- **Adding a new test runner mode** (e.g. `pytest --offline`). Skipping driven by env-var presence + reachability probe is sufficient.

---

## Changes

Three small changes, all in test infrastructure or trivially-related code. Each is independently revertable.

### 1. `tests/web/conftest.py` — honour `HANSARD_PG_DSN`, skip on unreachable

Current (broken on dev box):

```python
PG_DSN = "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev"

@pytest.fixture(scope="session")
def pg_conn():
    conn = psycopg2.connect(PG_DSN)
    yield conn
    conn.close()
```

New:

```python
import os

PG_DSN = os.environ.get(
    "HANSARD_PG_DSN",
    "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev",
)

@pytest.fixture(scope="session")
def pg_conn():
    try:
        conn = psycopg2.connect(PG_DSN, connect_timeout=2)
    except psycopg2.OperationalError as e:
        pytest.skip(f"Postgres not reachable at {PG_DSN!r}: {e}")
    yield conn
    conn.close()
```

This matches the existing `tests/extract/conftest.py` pattern and adds a 2-second connect timeout so skip is fast.

### 2. `tests/web/conftest.py` — add encoder-reachability fixture

A new session-scoped fixture probes the encoder once. Tests that need it depend on the fixture; if the encoder is down, those tests skip.

```python
import httpx

@pytest.fixture(scope="session")
def encoder_available():
    """Probe the BGE encoder once per session. Skip dependent tests if down."""
    from web.app.config import settings
    try:
        r = httpx.get(settings.embed_url.rsplit("/v1/", 1)[0] + "/v1/models", timeout=2.0)
        if r.status_code != 200:
            pytest.skip(f"Encoder responded {r.status_code} at {settings.embed_url}")
    except (httpx.ConnectError, httpx.TimeoutException) as e:
        pytest.skip(f"Encoder not reachable at {settings.embed_url}: {e}")
    return True
```

Tests that call `embed_query` or hit a route that ends up calling it (`/search` POST, `/ask` POST, `hybrid_search`, `embed_query`) take this fixture as a parameter to gate themselves.

The fixture probes `/v1/models` (cheap, side-effect-free) rather than firing a real embedding to check.

### 3. `web/app/search.py` — drop hardcoded URL, use `settings.embed_url`

`web/app/config.py` already has `embed_url` and `embed_model` as pydantic-settings fields. `search.py` redeclares them as module-level constants — gratuitous duplication. Replace with the imports.

Current:

```python
EMBED_URL = "http://localhost:8080/v1/embeddings"
EMBED_MODEL = "bge-large-en-v1.5"
```

New:

```python
from .config import settings
EMBED_URL = settings.embed_url
EMBED_MODEL = settings.embed_model
```

This is the minimum change for parity. (Could go further and drop the module constants entirely in favour of `settings.embed_url` at call sites — left for a future cleanup.)

---

## Test plan

### Run from dev box, no tunnel

```bash
cd /Users/dewoller/code/personal/hansard
uv run pytest tests/web/ -v
```
Expected: ~23 pass, ~13 skip, 0 fail, 0 error.

Skip math: 7 tests need `pg_conn` (`TestHybridSearch::*` × 4 plus three `test_app.py` tests that read from speeches), plus 6 tests need `encoder_available` only (`test_embed_query_returns_1024_floats`, `test_search_post`, `test_search_post_has_gazette_results`, `test_ask_post_returns_stream`, and the two route-touching tests that actually fire embeddings). The 4 `TestHybridSearch::*` tests need both, but show up only once in the skip count. Total distinct skipped: ~13.

### Run from dev box, SSH tunnel up

```bash
ssh -f -N -L 15433:localhost:5433 totoro
HANSARD_PG_DSN="host=localhost port=15433 dbname=hansard user=hansard_svc password=hansard_dev" \
  uv run pytest tests/web/ -v
pkill -f "ssh -f -N -L 15433"
```
Expected: Pg-dependent tests pass; encoder-dependent tests still skip; 0 fail, 0 error.

### Run on totoro

```bash
ssh totoro 'cd /tank/code/hansard && \
  HANSARD_PG_DSN="host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev" \
  uv run pytest tests/web/ -v'
```
Expected: 36 passed, 0 skipped (unchanged from current behaviour).

---

## File changes summary

| File | Change |
|------|--------|
| `tests/web/conftest.py` | Honour `HANSARD_PG_DSN`, skip-on-unreachable for `pg_conn`, add `encoder_available` fixture, add a header comment documenting the env-gate + reachability-probe pattern so future encoder-using tests remember to take the fixture |
| `tests/web/test_app.py` | Add `encoder_available` only to tests that **actually call `embed_query`**: `test_search_post`, `test_search_post_has_gazette_results`, `test_ask_post_returns_stream`. Do NOT add it to `test_rag_panel_renders`, `test_rag_panel_with_speaker` (GET-only template renders, no embed call), `test_search_post_requires_q` (422 before embedding), or `test_search_overlay`/`test_search_get_route`/`test_ask_get_route` (GETs that render templates). |
| `tests/web/test_search.py` | Add `encoder_available` to `TestEmbedQuery::test_embed_query_returns_1024_floats` and all four `TestHybridSearch::*` tests |
| `web/app/search.py` | Replace hardcoded `EMBED_URL` and `EMBED_MODEL` with `settings.embed_url`/`settings.embed_model` |

Total: 4 files, ~30 lines of change.

---

## Risks

- **Future encoder-using test forgets to depend on `encoder_available`.** Result: same `httpx.ConnectError` we have today. Mitigation: a CI-side run from dev box would surface it. Document the pattern in a one-liner comment at the top of `tests/web/conftest.py`.
- **`/v1/models` probe shape changes upstream.** Unlikely (it's an OpenAI-compatible API), but if it does the probe will skip even when the actual `/v1/embeddings` endpoint works. Cost is over-skipping, not false-passing.

---

## Out of scope

- Standing up a local dev encoder (e.g., a small `bge-small` Docker container). Worth doing later if local development becomes painful, but not needed to fix the immediate problem.
- Refactoring `tests/web/conftest.py` into smaller modules. Current file is 18 lines.
- Removing `EMBED_URL`/`EMBED_MODEL` module constants in `search.py` entirely (i.e., changing all call sites to read `settings.embed_url` directly). The spec's change just makes those constants resolve from settings; deleting them and updating call sites is a follow-up cleanup.
