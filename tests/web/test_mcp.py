"""MCP server tests — the /mcp tool surface (spec: 2026-08-18 AI interface).

Tool logic is tested by calling the tool functions directly against the real
DB (they are plain functions registered with FastMCP). One HTTP smoke test
proves the stateless streamable-HTTP mount answers protocol requests.
Acceptance criteria from bead hansard-a7e live here: the Bracks test, the
coverage-envelope-everywhere test, and the exact-quote round trip.
"""
import re

import pytest


@pytest.fixture(scope="module")
def tools(pg_conn):
    from web.app import mcp_server
    return mcp_server


@pytest.fixture(scope="module")
def real_speaker(pg_conn):
    with pg_conn.cursor() as cur:
        cur.execute("""SELECT name, display_name FROM speakers
                       ORDER BY speech_count DESC LIMIT 1""")
        return cur.fetchone()


@pytest.fixture(scope="module")
def real_debate(pg_conn):
    with pg_conn.cursor() as cur:
        cur.execute("""
            SELECT date, section_header FROM speeches
            WHERE section_header IS NOT NULL AND date <> ''
            GROUP BY 1, 2 HAVING count(*) BETWEEN 3 AND 30
            ORDER BY date DESC LIMIT 1
        """)
        return cur.fetchone()


class TestBracksAcceptance:
    def test_out_of_coverage_is_first_class(self, tools):
        out = tools.resolve_speaker("Steve Bracks")
        low = out.lower()
        assert "no member matching" in low
        assert "2018" in out
        assert "not evidence" in low


class TestCoverageEverywhere:
    """Every tool result must carry the corpus window (bead acceptance)."""

    def test_all_tools_carry_envelope(self, tools, real_speaker, real_debate):
        key, display = real_speaker
        date, section = real_debate
        outputs = {
            "corpus_coverage": tools.corpus_coverage(),
            "resolve_speaker": tools.resolve_speaker(display or key),
            "get_speaker": tools.get_speaker(key),
            "search": tools.search_hansard("housing", mode="exact", limit=3),
            "get_debate": tools.get_debate(date, section),
            "get_sitting": tools.get_sitting(date),
            "list_bills": tools.list_bills(),
            "aggregate": tools.aggregate("year", query="housing"),
            "list_speeches": tools.list_speeches(key, limit=3),
        }
        for name, out in outputs.items():
            assert "Corpus" in out, f"{name} lost the coverage envelope"
            assert "Victorian Hansard" in out, f"{name} lost the title"


class TestSearchAndSpeechRoundTrip:
    def test_exact_quote_verifies_with_citation(self, tools, pg_conn):
        out = tools.search_hansard("housing affordability", mode="exact", limit=3)
        m = re.search(r"speech_id: (\d+)", out)
        assert m, "search results must carry speech ids"
        speech = tools.get_speech([int(m.group(1))])
        assert "full text" in speech.lower() or "speech" in speech.lower()
        assert "housing" in speech.lower()

    def test_get_speech_caps_batch(self, tools):
        out = tools.get_speech(list(range(1, 30)))
        assert "20" in out  # states the cap rather than silently truncating


class TestBillTools:
    def test_get_bill_never_claims_outcome(self, tools, pg_conn):
        from web.app.bills import fetch_bills
        from web.app.db import get_conn
        with get_conn() as conn:
            slug = fetch_bills(conn)[0]["slug"]
        out = tools.get_bill(slug)
        assert re.search(r"\b(passed|defeated|became law)\b", out, re.I) is None
        assert "Last recorded stage" in out or "lifecycle" in out

    def test_unknown_slug_is_friendly(self, tools):
        out = tools.get_bill("no-such-bill-9999")
        assert "no bill" in out.lower() or "not found" in out.lower()


class TestAggregateAcceptance:
    def test_counts_match_hand_sql(self, tools, pg_conn):
        out = tools.aggregate("year", query="machete")
        rows = re.findall(r"\b(20\d\d): (\d+)", out)
        assert rows, f"aggregate produced no buckets: {out[:400]}"
        year, n = rows[-1]
        with pg_conn.cursor() as cur:
            cur.execute("""
                SELECT count(DISTINCT s.id) FROM speeches s
                JOIN chunks c ON c.speech_id = s.id
                WHERE c.tsv @@ plainto_tsquery('english', 'machete')
                  AND left(s.date, 4) = %s
            """, [year])
            assert cur.fetchone()[0] == int(n)

    def test_bad_group_is_friendly_not_traceback(self, tools):
        out = tools.aggregate("drop table")
        assert "group_by" in out
        assert "Traceback" not in out


class TestFriendlyErrors:
    def test_bad_sitting_date_names_neighbours(self, tools):
        out = tools.get_sitting("2025-01-01")
        assert "no sitting" in out.lower()
        assert re.search(r"20\d\d-\d\d-\d\d", out), "should name nearest sitting days"

    def test_unknown_debate_is_friendly(self, tools):
        out = tools.get_debate("2025-01-01", "NO SUCH SECTION")
        assert "Traceback" not in out
        assert "no" in out.lower()


@pytest.fixture(scope="module")
def lifespan_client(pg_conn):
    """The MCP session manager only runs inside the app lifespan, which the
    shared `client` fixture deliberately skips — so these tests get their own
    context-managed TestClient."""
    from fastapi.testclient import TestClient
    from web.app.main import app
    with TestClient(app) as c:
        yield c


class TestHttpMount:
    def test_initialize_over_streamable_http(self, lifespan_client):
        client = lifespan_client
        r = client.post("/mcp", json={
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "test", "version": "0"}},
        }, headers={"Accept": "application/json, text/event-stream",
                    "Content-Type": "application/json"})
        assert r.status_code == 200
        body = r.json()
        assert body["result"]["serverInfo"]["name"] == "victorian-hansard"

    def test_handshake_burst_is_not_rate_limited(self, lifespan_client):
        """Regression: `claude mcp add` got 429'd on its second handshake
        request by the old min-interval limiter (2026-08-18)."""
        for i in range(3):
            r = lifespan_client.post("/mcp", json={
                "jsonrpc": "2.0", "id": 10 + i, "method": "ping", "params": {},
            }, headers={"Accept": "application/json, text/event-stream",
                        "Content-Type": "application/json"})
            assert r.status_code != 429, f"burst request {i} was rate limited"

    def test_tools_list_over_http(self, lifespan_client):
        r = lifespan_client.post("/mcp", json={
            "jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {},
        }, headers={"Accept": "application/json, text/event-stream",
                    "Content-Type": "application/json"})
        assert r.status_code == 200
        names = {t["name"] for t in r.json()["result"]["tools"]}
        assert {"corpus_coverage", "resolve_speaker", "search_hansard",
                "get_speech", "get_debate", "get_sitting", "list_bills",
                "get_bill", "aggregate", "list_speeches",
                "get_speaker"} <= names
