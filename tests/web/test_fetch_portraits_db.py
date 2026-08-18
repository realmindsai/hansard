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
    apply_pass,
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


@pytest.fixture
def committed_members(pg_conn):
    """Two COMMITTED fixture members, both flagged current by an earlier run.

    Committed (unlike `stale_and_matched`) because these tests exercise
    apply_pass's own rollback: rows living in the test's open transaction would
    vanish with it and the assertions would have nothing to look at.

    is_current is snapshotted for EVERY speaker and restored at teardown —
    apply_pass rewrites the whole column by design, and a successful pass
    commits, so nothing else in the DB may be left disturbed.
    """
    conn = pg_conn
    retired, matched = f"{_PREFIX} retired", f"{_PREFIX} matched"
    names = [retired, matched]
    with conn.cursor() as cur:
        cur.execute("SELECT name, is_current FROM speakers")
        snapshot = cur.fetchall()
    try:
        for name in names:
            _insert(conn, name, is_current=True)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    try:
        yield retired, matched
    finally:
        conn.rollback()
        with conn.cursor() as cur:
            cur.execute("DELETE FROM speakers WHERE name = ANY(%s)", [names])
            for name, was in snapshot:
                cur.execute("UPDATE speakers SET is_current = %s WHERE name = %s",
                            (was, name))
        conn.commit()


def _hit(name, image="https://example.invalid/photo.jpg"):
    """One members-API row, in the shape match_member reads."""
    return {"title": name, "image": image, "url": f"https://example.invalid/{name}"}


class TestPassIsAtomic:
    def test_mid_pass_failure_leaves_the_previous_answer_intact(
            self, pg_conn, committed_members, tmp_path):
        """A crash between the NULL-reset and the fallback must not leave the
        column NULL — which reads as "every member is former" on the live site
        until the next successful run. The injected downloader stands in for
        any mid-loop crash (killed connection, OOM); the DB is real."""
        retired, matched = committed_members
        calls = {"n": 0}

        def boom(url, path, **kwargs):
            calls["n"] += 1
            if calls["n"] > 1:
                raise RuntimeError("simulated crash mid-pass")
            return False

        with pytest.raises(RuntimeError):
            apply_pass(pg_conn, [_hit(matched), _hit(retired)], tmp_path,
                       download=boom)

        assert _is_current(pg_conn, retired) is True
        assert _is_current(pg_conn, matched) is True

    def test_a_full_pass_then_succeeds(self, pg_conn, committed_members,
                                       tmp_path):
        """Same fixtures, no crash: the pass commits and the member the API no
        longer returns decays to former."""
        retired, matched = committed_members
        summary = apply_pass(pg_conn, [_hit(matched)], tmp_path,
                             download=lambda url, path, **kw: False)
        assert summary["skipped"] is None
        assert summary["matched"] == 1
        assert _is_current(pg_conn, matched) is True
        assert _is_current(pg_conn, retired) is False


class TestPassRefusesUselessInput:
    def test_empty_api_response_touches_nothing(self, pg_conn,
                                                committed_members, tmp_path):
        """An empty 200 is indistinguishable from "nobody is a current
        member". Acting on it would mark the entire Parliament former."""
        retired, matched = committed_members
        summary = apply_pass(pg_conn, [], tmp_path,
                             download=lambda url, path, **kw: False)
        assert summary["skipped"]
        assert _is_current(pg_conn, retired) is True
        assert _is_current(pg_conn, matched) is True

    def test_zero_matches_touches_nothing(self, pg_conn, committed_members,
                                          tmp_path):
        """Rows came back, but none of them name a speaker we know — a renamed
        `title` field looks exactly like this, and the recency fallback would
        otherwise mark every quiet member former on the strength of it."""
        retired, matched = committed_members
        summary = apply_pass(pg_conn, [_hit("Nobody Wehaveheardof")], tmp_path,
                             download=lambda url, path, **kw: False)
        assert summary["skipped"]
        assert summary["matched"] == 0
        assert _is_current(pg_conn, retired) is True
        assert _is_current(pg_conn, matched) is True
