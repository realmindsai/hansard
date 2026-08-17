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
        # 10s, not 2: a Pg handshake through the dev SSH tunnel takes ~1.6-2s,
        # so 2s flaked the whole suite into silent skips. An absent server
        # still fails fast (connection refused is immediate).
        conn = psycopg2.connect(PG_DSN, connect_timeout=10)
    except psycopg2.OperationalError as e:
        pytest.skip(f"Postgres not reachable at {PG_DSN!r}: {e}")
    yield conn
    conn.close()


@pytest.fixture(scope="session")
def client(pg_conn):
    """TestClient depends on pg_conn so client-using tests skip if Pg is unreachable.

    FastAPI routes open their own Pg connection via web/app/db.py inside request
    handlers. Without this dependency, a client-using test would still hit the
    DB indirectly and fail with OperationalError. The dependency ensures the
    skip propagates correctly.
    """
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
