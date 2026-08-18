"""DB-level tests for the is_current lifecycle in web/db/fetch_portraits.py.

No network: the members-API fetch and the photo downloads are the only calls
`run()` makes outside the DB, and neither is exercised here — the three SQL
helpers that decide is_current (reset_is_current, apply_member,
set_is_current_fallback) are driven directly in the order run() drives them.

Every statement runs inside the session `pg_conn` transaction and is rolled
back in `finally`, so nothing is committed: these helpers deliberately update
the whole speakers table, which must never leak out of the test.
"""
import pytest

from web.db.fetch_portraits import (
    apply_member,
    reset_is_current,
    set_is_current_fallback,
)

_PREFIX = "zzfixport"


def _insert(conn, name, *, is_current, last_seen="2019-03-05"):
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO speakers (name, display_name, first_seen, last_seen,
                                  speech_count, is_current)
            VALUES (%s, %s, '2019-01-01', %s, 5, %s)
        """, (name, name.title(), last_seen, is_current))


@pytest.fixture
def stale_and_matched(pg_conn):
    """One member the last run flagged current who is now neither returned by
    the API nor recently active, and one the API still matches."""
    retired, matched = f"{_PREFIX} retired", f"{_PREFIX} matched"
    try:
        _insert(pg_conn, retired, is_current=True)
        _insert(pg_conn, matched, is_current=True)
        yield retired, matched
    finally:
        pg_conn.rollback()


def _is_current(conn, name):
    with conn.cursor() as cur:
        cur.execute("SELECT is_current FROM speakers WHERE name = %s", (name,))
        return cur.fetchone()[0]


class TestIsCurrentDecay:
    def test_stale_true_decays_to_false(self, pg_conn, stale_and_matched):
        """The regression this exists for: without the reset, is_current only
        ever ratchets to TRUE, so a member who left Parliament stays labelled
        "current" forever — nothing in a later pass touches their row."""
        retired, matched = stale_and_matched

        reset_is_current(pg_conn)
        assert _is_current(pg_conn, retired) is None
        assert _is_current(pg_conn, matched) is None

        # Only `matched` comes back from the members API this run.
        apply_member(pg_conn, matched, portrait=False, pov_url=None)
        set_is_current_fallback(pg_conn)

        assert _is_current(pg_conn, retired) is False
        assert _is_current(pg_conn, matched) is True

    def test_reset_reports_rows_cleared(self, pg_conn, stale_and_matched):
        n = reset_is_current(pg_conn)
        assert n >= 2
        with pg_conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM speakers WHERE is_current IS NOT NULL")
            assert cur.fetchone()[0] == 0
