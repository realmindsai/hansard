"""Shared fixtures for live-API E2E tests.

Mirrors tests/extract/conftest.py — same defensive cleanup. Kept separate so the
e2e suite is self-contained even if the extract conftest moves.
"""
import os

import pytest

from hansard.extract.store import open_db


HAS_PG = "HANSARD_PG_DSN" in os.environ


@pytest.fixture
def conn():
    """Open a connection; defensive cleanup at teardown.

    Tests under this conftest hit the LIVE API and may write rows for real
    sitting dates. The tests themselves must explicitly delete those rows in
    pre-clean and finally blocks. This fixture additionally wipes any 2099-*
    rows that escaped (belt-and-braces).
    """
    if not HAS_PG:
        pytest.skip("HANSARD_PG_DSN not set — skipping Postgres-backed tests")
    with open_db() as c:
        yield c
        c.rollback()
        with c.cursor() as cur:
            cur.execute("DELETE FROM speeches WHERE date >= '2099-01-01'")
            cur.execute("DELETE FROM speakers WHERE name LIKE 'test %'")
            cur.execute("DELETE FROM extraction_log WHERE sitting_date >= '2099-01-01'")
        c.commit()
