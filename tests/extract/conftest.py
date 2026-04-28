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
