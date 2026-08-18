"""Tests for the Task 8 additions to web/app/queries.py:

- speaker_profile gains roles, interactions (gives/receives), monthly,
  notable (first/last/longest/most_interjected), debate_count, and the
  extended identity columns (is_current, house_sitting_days, portrait,
  pov_url, speeches_per_sitting_day).
- list_speeches gains a `section` exact-match filter and `newest_first`.

Real DB (skips without HANSARD_PG_DSN reachability, per tests/web/conftest.py's
pg_conn). Fixture speeches use date >= '2099-01-01' so they can never collide
with a real corpus, mirroring tests/extract/test_store.py's convention.
tests/web/conftest.py's `pg_conn` is session-scoped, so this module's own
`member_fixture` does the insert + rebuild work and rolls the connection back
at teardown (helpers here never commit — same contract as store.py), with a
defensive DELETE sweep afterwards in case something slipped through a stray
commit (belt-and-braces, same pattern as tests/extract/conftest.py's `conn`).
"""
from datetime import date

import pytest

from hansard.extract.models import SpeechRef, SpeechDetail
from hansard.extract.store import (
    upsert_speech, rebuild_speakers, rebuild_roles, rebuild_interjections,
)
from web.app import queries


def _ref(seq, uuid, speaker, party, activity, section, sitting_date,
         house="Legislative Assembly"):
    return SpeechRef(
        api_uuid=uuid, api_doc_index=1, sequence_id=seq,
        house=house, speaker_name=speaker, speaker_party=party,
        activity_type=activity, debate_title=section,
        pdf_url="https://example.com/x.pdf", sitting_date=sitting_date,
    )


def _detail(text, electorate="Testville"):
    return SpeechDetail(body_text=text, speaker_formal=text[:20],
                        speaker_electorate=electorate, time_of_day="10:00")


# Long enough to be unambiguously the "longest" speech, and it carries the
# only recorded interjection AGAINST Ann Sterling (receives + most_interjected).
_LONG_TEXT = (
    "Ms ANN STERLING (Testville – Minister for Widgets) (11:00): " +
    ("This is a long contribution about roads and rail funding. " * 20) +
    "Bob Halloway interjected. Thank you, Speaker."
)
_FIRST_TEXT = (
    "Ms ANN STERLING (Testville – Minister for Widgets) (10:00): "
    "I move that this bill be read a second time."
)
_LAST_TEXT = "A brief members statement about local sporting clubs."
# Ann Sterling interjecting on Bob Halloway's speech (gives).
_OTHER_TEXT = (
    "As I was saying, the budget papers show growth. "
    "Ann Sterling interjected. Order, order."
)


@pytest.fixture
def member_fixture(pg_conn):
    """Insert fixture speeches for 'Ann Sterling' + 'Bob Halloway' and run the
    Task 4-6 rebuilds (rebuild_speakers/rebuild_roles/rebuild_interjections)
    against them, then yield the connection for the test to query.

    `pg_conn` is SESSION-scoped and shared by every other module in
    tests/web/, so a setup failure here must not leave it in an aborted
    ("current transaction is aborted") state for whatever test runs next —
    that would cascade into unrelated failures for the rest of the session.
    Setup therefore rolls back and re-raises on any exception; the post-yield
    cleanup runs in `finally` so it still fires even if the test body itself
    raises.
    """
    conn = pg_conn

    try:
        upsert_speech(conn, _ref(200, "u200", "Ann Sterling", "LIB", "Bills",
                                  "FIRST DEBATE", date(2099, 1, 1)),
                      _detail(_FIRST_TEXT), raw_html_path="a")
        upsert_speech(conn, _ref(201, "u201", "Ann Sterling", "LIB",
                                  "Members statements", "SECOND DEBATE",
                                  date(2099, 2, 15)),
                      _detail(_LONG_TEXT), raw_html_path="b")
        upsert_speech(conn, _ref(202, "u202", "Ann Sterling", "LIB", "Petitions",
                                  "THIRD DEBATE", date(2099, 3, 20)),
                      _detail(_LAST_TEXT), raw_html_path="c")
        upsert_speech(conn, _ref(203, "u203", "Bob Halloway", "LAB", "Bills",
                                  "FOURTH DEBATE", date(2099, 1, 5)),
                      _detail(_OTHER_TEXT, electorate="Otherville"),
                      raw_html_path="d")

        rebuild_speakers(conn)
        # rebuild_roles/rebuild_interjections read speeches.speaker_key, which
        # is only populated by the canonical_key sweep the `rebuild-speakers`
        # CLI command runs before calling store.rebuild_speakers — reproduce
        # that step here, same as tests/extract/test_store.py does.
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE speeches SET speaker_key = 'ann sterling'
                WHERE date >= '2099-01-01' AND speaker = 'Ann Sterling'
            """)
            cur.execute("""
                UPDATE speeches SET speaker_key = 'bob halloway'
                WHERE date >= '2099-01-01' AND speaker = 'Bob Halloway'
            """)
        rebuild_roles(conn)
        rebuild_interjections(conn)
    except Exception:
        # A partial setup failure (e.g. migration 005 not applied) leaves the
        # shared session connection mid-transaction. Roll back so the NEXT
        # test to use pg_conn gets a clean transaction, not a cascading
        # "current transaction is aborted" error, then propagate the failure.
        conn.rollback()
        raise

    try:
        yield conn
    finally:
        conn.rollback()
        # Defensive cleanup for any rows that snuck through a stray commit.
        with conn.cursor() as cur:
            cur.execute("DELETE FROM speeches WHERE date >= '2099-01-01'")
            cur.execute("DELETE FROM speakers WHERE name IN ('ann sterling', 'bob halloway')")
            cur.execute("DELETE FROM speaker_parties WHERE name IN ('ann sterling', 'bob halloway')")
            cur.execute("DELETE FROM speaker_year_counts WHERE speaker_key IN ('ann sterling', 'bob halloway')")
            cur.execute("DELETE FROM speaker_roles WHERE speaker_key IN ('ann sterling', 'bob halloway')")
            cur.execute("DELETE FROM interjections WHERE target_key IN ('ann sterling', 'bob halloway')")
        conn.commit()


class TestSpeakerProfileIdentity:
    def test_extended_identity_columns_present(self, member_fixture):
        p = queries.speaker_profile(member_fixture, "ann sterling")
        assert p is not None
        for col in ("is_current", "house_sitting_days", "portrait", "pov_url",
                    "speeches_per_sitting_day"):
            assert col in p
        assert "formal_name" not in p

    def test_debate_count_counts_distinct_date_section_pairs(self, member_fixture):
        p = queries.speaker_profile(member_fixture, "ann sterling")
        # Three speeches, three distinct (date, section_header) pairs.
        assert p["debate_count"] == 3


class TestSpeakerProfileRoles:
    def test_roles_ordered_by_first_seen(self, member_fixture):
        p = queries.speaker_profile(member_fixture, "ann sterling")
        assert p["roles"] == [{
            "role": "Minister for Widgets",
            "first_seen": "2099-01-01",
            "last_seen": "2099-02-15",
            "speech_count": 2,
        }]


class TestSpeakerProfileInteractions:
    def test_gives_records_interjections_test_member_made(self, member_fixture):
        p = queries.speaker_profile(member_fixture, "ann sterling")
        gives = p["interactions"]["gives"]
        assert len(gives) == 1
        assert gives[0]["other_key"] == "bob halloway"
        assert gives[0]["n"] == 1
        assert gives[0]["party"] == "LAB"

    def test_receives_records_interjections_made_on_test_member(self, member_fixture):
        p = queries.speaker_profile(member_fixture, "ann sterling")
        receives = p["interactions"]["receives"]
        assert len(receives) == 1
        assert receives[0]["other_key"] == "bob halloway"
        assert receives[0]["n"] == 1


class TestSpeakerProfileMonthly:
    def test_monthly_buckets_one_per_month(self, member_fixture):
        p = queries.speaker_profile(member_fixture, "ann sterling")
        buckets = {row["bucket"]: row["n"] for row in p["monthly"]}
        assert buckets == {"2099-01": 1, "2099-02": 1, "2099-03": 1}


class TestSpeakerProfileNotable:
    def test_first_last_longest_most_interjected(self, member_fixture):
        p = queries.speaker_profile(member_fixture, "ann sterling")
        notable = p["notable"]
        assert notable["first"]["date"] == "2099-01-01"
        assert notable["first"]["section_header"] == "FIRST DEBATE"
        assert notable["last"]["date"] == "2099-03-20"
        assert notable["last"]["section_header"] == "THIRD DEBATE"
        assert notable["longest"]["section_header"] == "SECOND DEBATE"
        assert notable["most_interjected"]["section_header"] == "SECOND DEBATE"
        assert notable["most_interjected"]["n_interjections"] == 1

    def test_missing_key_still_returns_none_notfound(self, member_fixture):
        assert queries.speaker_profile(member_fixture, "no such member xyz") is None


class TestListSpeechesSectionFilter:
    def test_section_filters_to_exact_match(self, member_fixture):
        rows, total = queries.list_speeches(member_fixture, "ann sterling",
                                            section="SECOND DEBATE")
        assert total == 1
        assert len(rows) == 1
        assert rows[0]["section_header"] == "SECOND DEBATE"

    def test_section_no_match_returns_empty(self, member_fixture):
        rows, total = queries.list_speeches(member_fixture, "ann sterling",
                                            section="NO SUCH DEBATE")
        assert rows == [] and total == 0

    def test_newest_first_orders_descending(self, member_fixture):
        rows, _ = queries.list_speeches(member_fixture, "ann sterling",
                                        newest_first=True)
        dates = [r["date"] for r in rows]
        assert dates == sorted(dates, reverse=True)
        assert dates[0] == "2099-03-20"

    def test_default_order_is_still_chronological(self, member_fixture):
        rows, _ = queries.list_speeches(member_fixture, "ann sterling")
        dates = [r["date"] for r in rows]
        assert dates == sorted(dates)
        assert dates[0] == "2099-01-01"
