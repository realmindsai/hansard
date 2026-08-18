"""Copy-for-AI endpoints and controls (hansard-7pk).

The copy button fetches a ?format=md URL and puts the response on the clipboard,
so these tests cover what actually gets copied. Everything here is retrievable
by URL by design — the clipboard is a convenience over the API, not a separate
path that could drift from it.
"""
import re

import pytest


def _latest_speech_id(pg_conn):
    with pg_conn.cursor() as cur:
        cur.execute("SELECT id FROM speeches WHERE text <> '' ORDER BY id DESC LIMIT 1")
        row = cur.fetchone()
    return row[0] if row else None


class TestSpeechEndpoint:
    def test_speech_endpoint_returns_markdown(self, client, pg_conn):
        speech_id = _latest_speech_id(pg_conn)
        if speech_id is None:
            pytest.skip("No speeches loaded")
        resp = client.get(f"/speech/{speech_id}")
        assert resp.status_code == 200
        assert "text/markdown" in resp.headers["content-type"]

    def test_speech_endpoint_404s_unknown_id(self, client):
        """A missing speech must not become invented content."""
        assert client.get("/speech/999999999").status_code == 404

    def test_speech_endpoint_carries_coverage_and_caveat(self, client, pg_conn):
        speech_id = _latest_speech_id(pg_conn)
        if speech_id is None:
            pytest.skip("No speeches loaded")
        body = client.get(f"/speech/{speech_id}").text
        assert "Corpus:" in body
        assert "Nothing before that window" in body
        assert "does not make it true" in body

    def test_speech_endpoint_states_full_text(self, client, pg_conn):
        speech_id = _latest_speech_id(pg_conn)
        if speech_id is None:
            pytest.skip("No speeches loaded")
        assert "full text" in client.get(f"/speech/{speech_id}").text.lower()

    def test_speech_body_does_not_repeat_the_attribution(self, client, pg_conn):
        """Hansard embeds the speaker in the text; the heading already names them."""
        speech_id = _latest_speech_id(pg_conn)
        if speech_id is None:
            pytest.skip("No speeches loaded")
        body = client.get(f"/speech/{speech_id}").text
        # No "NAME (Electorate) (HH:MM):" preamble should survive.
        assert not re.search(r"\n[A-Z][^\n(]{2,60}\([^)]{2,80}\)\s*\(\d{1,2}:\d{2}\):", body)


class TestSearchFullAndAll:
    def test_search_full_returns_whole_speeches(self, client, encoder_available):
        excerpt = client.get("/search?q=housing&format=md&mode=exact").text
        full = client.get("/search?q=housing&format=md&mode=exact&full=1").text
        assert len(full) > len(excerpt), "full text should exceed matched chunks"

    def test_search_scope_line_states_what_it_contains(self, client, encoder_available):
        """Either "all N" (matches exhausted) or "top N" (limit reached) — never
        "all" when there may be more, which would tell a reader it has the
        complete set when it does not."""
        body = client.get("/search?q=housing&format=md&mode=exact&full=1&all=1").text
        assert re.search(r"This block: (all|top) \d+ matching speeches, full text", body)

    def test_scope_does_not_claim_all_when_the_limit_was_hit(self, client, encoder_available):
        body = client.get("/search?q=the&format=md&mode=exact&full=1&all=1").text
        m = re.search(r"This block: (all|top) (\d+) matching speeches", body)
        assert m, "scope line missing"
        prefix, n = m.group(1), int(m.group(2))
        if n >= 500:
            assert prefix == "top", "claimed 'all' while capped at the limit"

    def test_search_excerpt_mode_says_how_to_get_full_text(self, client, encoder_available):
        body = client.get("/search?q=housing&format=md&mode=exact").text
        assert "full=1" in body

    def test_search_all_lifts_the_twenty_limit(self, client, encoder_available):
        capped = client.get("/search?q=housing&format=md&mode=exact").text
        every = client.get("/search?q=housing&format=md&mode=exact&all=1").text
        assert every.count("\n---\n") >= capped.count("\n---\n")

    def test_out_of_coverage_query_still_states_the_window(self, client, encoder_available):
        """Steve Bracks left Parliament in 2007; the corpus starts Dec 2018."""
        body = client.get("/search?q=Steve+Bracks&format=md&mode=exact").text
        assert "Corpus:" in body
        assert "Nothing before that window" in body


class TestCopyControls:
    def test_copy_script_loaded(self, client):
        assert "copy.js" in client.get("/").text

    def test_search_results_offer_copy_all_and_per_passage(self, client, encoder_available):
        resp = client.post("/search", data={"q": "housing", "mode": "exact"})
        if "vh-result" not in resp.text:
            pytest.skip("No results")
        assert "Copy all results" in resp.text
        assert "format=md&amp;full=1&amp;all=1" in resp.text or "format=md&full=1&all=1" in resp.text
        assert "/speech/" in resp.text

    def test_copy_url_preserves_the_query(self, client, encoder_available):
        resp = client.post("/search", data={"q": "cannabis", "mode": "exact"})
        if "vh-result" not in resp.text:
            pytest.skip("No results")
        assert "q=cannabis" in resp.text

    def test_debate_page_offers_a_copy_control(self, client, pg_conn):
        from web.app.routers.speakers import _fetch_featured
        cards = _fetch_featured(limit=1)
        if not cards:
            pytest.skip("No speeches loaded")
        from urllib.parse import quote
        card = cards[0]
        url = (f"/debate/{quote(card['filename'], safe='')}/"
               f"{quote(card['section_header'].replace('/', '|'), safe='')}")
        text = client.get(url).text
        assert "Copy debate" in text
        assert "format=md" in text

    def test_sitting_day_offers_a_copy_control(self, client, pg_conn):
        with pg_conn.cursor() as cur:
            cur.execute("SELECT max(date) FROM speeches WHERE date <> ''")
            latest = cur.fetchone()[0]
        if not latest:
            pytest.skip("No speeches loaded")
        text = client.get(f"/sittings/{latest}").text
        assert "Copy this sitting" in text
        assert f"/sittings/{latest}?format=md" in text

    def test_bill_page_offers_a_copy_control(self, client, pg_conn):
        from web.app.bills import fetch_bills
        bills = fetch_bills(pg_conn)
        if not bills:
            pytest.skip("No bills")
        # Renamed from "Copy this bill" when the second control landed
        # (hansard-ioc): two buttons both reading "copy" gave the reader no way
        # to tell the lifecycle summary from the whole debate.
        text = client.get(f"/bills/{bills[0]['slug']}").text
        assert "Copy summary" in text


class TestHomepageAffordances:
    """The MCP server and machine-readable endpoints shipped with nothing on the
    site telling anyone they existed."""

    def test_home_says_what_the_site_is(self, client, pg_conn):
        # Whitespace-normalised: the copy wraps across lines in the template.
        body = re.sub(r"\s+", " ", client.get("/").text)
        assert "What this is" in body
        assert "searched by meaning" in body

    def test_home_states_it_is_not_official(self, client, pg_conn):
        """The relationship to the official Hansard must be explicit."""
        import re
        body = re.sub(r"\s+", " ", client.get("/").text)
        assert "not</b> an official publication" in body or \
               "not an official publication" in body
        assert "official record is correct" in body

    def test_home_explains_what_it_adds_over_the_official_record(self, client, pg_conn):
        body = re.sub(r"\s+", " ", client.get("/").text)
        assert "matches words" in body          # official
        assert "matches ideas" in body          # this site

    def test_home_advertises_the_mcp_endpoint(self, client, pg_conn):
        text = client.get("/").text
        assert "/mcp" in text
        assert "Model Context Protocol" in text

    def test_home_gives_a_claude_command(self, client, pg_conn):
        assert "claude mcp add --transport http" in client.get("/").text

    def test_home_mentions_chatgpt_with_its_caveat(self, client, pg_conn):
        """Do not promise a path that may not work: state the search/fetch limit."""
        body = re.sub(r"\s+", " ", client.get("/").text)
        assert "ChatGPT" in body
        assert "deep research" in body
        assert "search_hansard" in body

    def test_home_links_the_plain_http_alternative(self, client, pg_conn):
        text = client.get("/").text
        assert "format=md" in text
        assert "/llms.txt" in text

    def test_endpoint_shown_matches_the_real_one(self, client, pg_conn):
        from web.app.aiformat import SITE
        assert f"{SITE}/mcp" in client.get("/").text

    def test_read_only_and_no_key_is_stated(self, client, pg_conn):
        body = re.sub(r"\s+", " ", client.get("/").text).lower()
        assert "read-only" in body
        assert "no account, no key" in body
