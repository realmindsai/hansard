"""Tests for web/app/queries.py — the shared SQL layer behind the AI interface.

Real DB (skips without HANSARD_PG_DSN reachability, per conftest). Rows are
sampled from the live corpus at test time rather than hardcoded, so the tests
survive corpus refreshes.
"""
import psycopg2.extras
import pytest

from web.app import queries


@pytest.fixture(scope="module")
def sample(pg_conn):
    """A real (speaker_key, date, section_header) with several contributions."""
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT s.speaker_key, s.date, s.section_header, count(*) AS n
            FROM speeches s
            WHERE s.speaker_key IS NOT NULL AND s.section_header IS NOT NULL
              AND s.date IS NOT NULL AND s.date <> ''
            GROUP BY 1, 2, 3
            HAVING count(*) >= 3
            ORDER BY s.date DESC LIMIT 1
        """)
        return cur.fetchone()


class TestResolveSpeaker:
    def test_bracks_is_out_of_corpus(self, pg_conn):
        out = queries.resolve_speaker(pg_conn, "Steve Bracks")
        assert out["verdict"] == "not_in_corpus"
        assert out["candidates"] == []

    def test_real_member_matches_with_party(self, pg_conn, sample):
        with pg_conn.cursor() as cur:
            cur.execute("SELECT display_name FROM speakers WHERE name = %s",
                        [sample["speaker_key"]])
            display = cur.fetchone()[0]
        out = queries.resolve_speaker(pg_conn, display or sample["speaker_key"])
        assert out["verdict"] == "matched"
        assert out["candidates"][0]["name"] == sample["speaker_key"]

    def test_partial_name_resolves_or_disambiguates(self, pg_conn):
        out = queries.resolve_speaker(pg_conn, "Allan")
        assert out["verdict"] in ("matched", "ambiguous")
        assert out["candidates"]

    def test_electorate_lookup(self, pg_conn):
        with pg_conn.cursor() as cur:
            cur.execute("""SELECT electorate FROM speakers
                           WHERE electorate IS NOT NULL AND electorate <> ''
                           ORDER BY speech_count DESC LIMIT 1""")
            electorate = cur.fetchone()[0]
        out = queries.resolve_speaker(pg_conn, electorate)
        assert out["verdict"] in ("matched", "ambiguous")


class TestSpeakerProfile:
    def test_profile_has_timeline_and_activity(self, pg_conn, sample):
        p = queries.speaker_profile(pg_conn, sample["speaker_key"])
        assert p is not None
        assert p["parties"], "party timeline must come from speaker_parties"
        assert p["activity"]
        assert p["recent"] and "id" in p["recent"][0]

    def test_missing_key_returns_none(self, pg_conn):
        assert queries.speaker_profile(pg_conn, "no such member xyz") is None


class TestListSpeeches:
    def test_pagination_and_total(self, pg_conn, sample):
        rows, total = queries.list_speeches(pg_conn, sample["speaker_key"], limit=5)
        assert len(rows) <= 5
        assert total >= len(rows)
        rows2, _ = queries.list_speeches(pg_conn, sample["speaker_key"],
                                         limit=5, offset=5)
        if rows2:
            assert rows2[0]["id"] != rows[0]["id"]


class TestFetchDebate:
    def test_ordered_full_turns(self, pg_conn, sample):
        turns = queries.fetch_debate(pg_conn, sample["date"],
                                     sample["section_header"])
        # sample["n"] counts ONE speaker's contributions; the debate holds at
        # least that many turns (plus other speakers and procedural rows).
        assert len(turns) >= sample["n"]
        seqs = [t["sequence_id"] for t in turns]
        assert seqs == sorted(seqs)
        assert all(t.get("text") for t in turns)
        assert "id" in turns[0]


class TestFetchSpeechesByIds:
    def test_full_text_and_metadata(self, pg_conn, sample):
        turns = queries.fetch_debate(pg_conn, sample["date"],
                                     sample["section_header"])
        ids = [t["id"] for t in turns[:2]]
        rows = queries.fetch_speeches_by_ids(pg_conn, ids)
        assert {r["id"] for r in rows} == set(ids)
        assert all("text" in r and "date" in r for r in rows)


class TestAggregate:
    def test_month_counts_match_hand_sql(self, pg_conn):
        rows = queries.aggregate(pg_conn, "year", query="housing")
        assert rows, "the corpus definitely mentions housing"
        bucket = rows[-1]
        with pg_conn.cursor() as cur:
            cur.execute("""
                SELECT count(DISTINCT s.id) FROM speeches s
                JOIN chunks c ON c.speech_id = s.id
                WHERE c.tsv @@ plainto_tsquery('english', 'housing')
                  AND left(s.date, 4) = %s
            """, [bucket["bucket"]])
            assert cur.fetchone()[0] == bucket["n"]

    def test_group_without_query_counts_speeches(self, pg_conn):
        rows = queries.aggregate(pg_conn, "house")
        total = sum(r["n"] for r in rows)
        with pg_conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM speeches")
            assert total == cur.fetchone()[0]

    def test_unknown_group_raises(self, pg_conn):
        with pytest.raises(ValueError):
            queries.aggregate(pg_conn, "sql injection")


class TestNearestSittingDays:
    def test_non_sitting_date_gets_neighbours(self, pg_conn):
        before, after = queries.nearest_sitting_days(pg_conn, "2025-01-01")
        assert before is not None
        assert before < "2025-01-01"


class TestHybridSearchFilters:
    def test_date_range_filter(self, pg_conn):
        from web.app.search import hybrid_search
        rows = hybrid_search(pg_conn, "housing", mode="exact", limit=10,
                             date_from="2024-01-01", date_to="2024-12-31")
        assert rows
        with pg_conn.cursor() as cur:
            for r in rows:
                cur.execute("SELECT date FROM speeches WHERE id = %s",
                            [r["speech_id"]])
                d = cur.fetchone()[0]
                assert "2024-01-01" <= d <= "2024-12-31"
