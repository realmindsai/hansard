"""Layer 1 of the AI interface: ?format=md|json on browse routes + /llms.txt.

Spec: docs/superpowers/specs/2026-08-18-hansard-ai-interface-design.md.
Real DB via the client fixture; identities are sampled from the corpus at
test time. Search tests use mode=exact so no encoder is needed.
"""
import re

import pytest


@pytest.fixture(scope="module")
def real_speaker(pg_conn):
    with pg_conn.cursor() as cur:
        cur.execute("SELECT name FROM speakers ORDER BY speech_count DESC LIMIT 1")
        return cur.fetchone()[0]


@pytest.fixture(scope="module")
def real_sitting(pg_conn):
    with pg_conn.cursor() as cur:
        cur.execute("SELECT max(date) FROM speeches WHERE date <> ''")
        return cur.fetchone()[0]


@pytest.fixture(scope="module")
def real_bill_slug(client):
    from web.app.bills import fetch_bills
    from web.app.db import get_conn
    with get_conn() as conn:
        bills = fetch_bills(conn)
    assert bills
    return bills[0]["slug"]


class TestSearchFormats:
    def test_md(self, client):
        r = client.get("/search", params={"q": "housing", "mode": "exact",
                                          "format": "md"})
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/markdown")
        assert "Corpus:" in r.text
        assert "This block:" in r.text
        assert "speech_id:" in r.text

    def test_json(self, client):
        r = client.get("/search", params={"q": "housing", "mode": "exact",
                                          "format": "json"})
        assert r.status_code == 200
        body = r.json()
        assert body["coverage"]["speech_count"] > 0
        assert body["results"]

    def test_html_unchanged(self, client):
        r = client.get("/search")
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/html")


class TestSpeakerFormat:
    def test_md_has_party_timeline(self, client, real_speaker):
        r = client.get(f"/speaker/{real_speaker}", params={"format": "md"})
        assert r.status_code == 200
        assert "Party record" in r.text
        assert "Corpus:" in r.text

    def test_html_unchanged(self, client, real_speaker):
        r = client.get(f"/speaker/{real_speaker}")
        assert r.headers["content-type"].startswith("text/html")


class TestSittingFormat:
    def test_md_overview(self, client, real_sitting):
        r = client.get(f"/sittings/{real_sitting}", params={"format": "md"})
        assert r.status_code == 200
        assert "sitting day" in r.text
        assert "Corpus:" in r.text


class TestBillFormats:
    def test_index_md(self, client):
        r = client.get("/bills", params={"format": "md"})
        assert r.status_code == 200
        assert "bills index" in r.text

    def test_detail_md_never_claims_outcome(self, client, real_bill_slug):
        r = client.get(f"/bills/{real_bill_slug}", params={"format": "md"})
        assert r.status_code == 200
        assert re.search(r"\b(passed|defeated|became law)\b", r.text, re.I) is None
        assert "Last recorded stage" in r.text or "recorded lifecycle" in r.text


class TestDebateFormat:
    def test_md_full_debate(self, client, pg_conn):
        with pg_conn.cursor() as cur:
            cur.execute("""
                SELECT filename, section_header FROM speeches
                WHERE section_header IS NOT NULL AND filename IS NOT NULL
                ORDER BY date DESC LIMIT 1
            """)
            filename, section = cur.fetchone()
        r = client.get(f"/debate/{filename}/{section}", params={"format": "md"})
        assert r.status_code == 200
        assert "Corpus:" in r.text
        assert "debate" in r.text.lower()


class TestLlmsTxt:
    def test_describes_surface(self, client):
        r = client.get("/llms.txt")
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/plain")
        assert "/mcp" in r.text
        assert "format=md" in r.text
        # the members index, not just the per-member profile: an agent needs a
        # way to enumerate members before it can ask about one
        assert "/members?format=md" in r.text
        assert "2018" in r.text  # coverage window
        assert "verbatim" in r.text.lower()

    def test_freshness_and_recipes(self, client):
        """Spec 2026-09-01 D5/D6: cadence so agents can tell recess from
        staleness, and the tool compositions so they stop rediscovering them."""
        r = client.get("/llms.txt")
        assert "## Recipes" in r.text
        assert "nightly" in r.text
        assert "revises proofs" in r.text
        assert "mode=exact" in r.text  # the quote-verification recipe
        # exact-key gotcha on /search's machine surface is stated
        assert "exact canonical key" in r.text


class TestCorpusCoverageFreshness:
    def test_mentions_proof_revision_and_refresh_state(self, pg_conn):
        from web.app import mcp_server
        out = mcp_server.corpus_coverage()
        assert "## Freshness" in out
        assert "revises proofs" in out
        # Either a recorded refresh or the explicit no-ledger line — never silence.
        assert ("Last refresh completed" in out
                or "No refresh recorded" in out)
