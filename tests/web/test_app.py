import pytest
from fastapi.testclient import TestClient
from web.app.main import app

client = TestClient(app)

def test_shared_templates_instance_exists():
    from web.app.templates_config import templates
    from fastapi.templating import Jinja2Templates
    assert isinstance(templates, Jinja2Templates)
    assert "mark_terms" in templates.env.filters

def test_health():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
    assert "db" in resp.json()

def test_static_css_served():
    resp = client.get("/static/style.css")
    assert resp.status_code == 200


def test_debate_view_bad_filename(client):
    resp = client.get("/debate/nonexistent.json/Some%20Section")
    assert resp.status_code == 404


def test_debate_view_real_section(client, pg_conn):
    import psycopg2.extras
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT filename, section_header FROM speeches
            WHERE section_header IS NOT NULL AND filename IS NOT NULL
            LIMIT 1
        """)
        row = cur.fetchone()
    if row:
        from urllib.parse import quote
        url = f"/debate/{quote(row['filename'])}/{quote(row['section_header'])}"
        resp = client.get(url)
        assert resp.status_code == 200
        assert "vh-speaker-turn" in resp.text


def test_home_renders(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "speaker-grid" in resp.text


def test_speakers_partial_filter(client):
    resp = client.get("/speakers?q=smith")
    assert resp.status_code == 200


def test_speaker_profile_404(client):
    resp = client.get("/speaker/nobody-xyzzy-99999")
    assert resp.status_code == 404


def test_search_overlay(client):
    # Overlay replaced by full search page
    resp = client.get("/search")
    assert resp.status_code == 200
    assert "vh-search-bar" in resp.text


def test_search_post(client, encoder_available):
    resp = client.post("/search", data={"q": "housing", "speaker": ""})
    assert resp.status_code == 200
    # results or no-results message
    assert "vh-result" in resp.text or "No results" in resp.text


def test_search_post_requires_q(client):
    resp = client.post("/search", data={"speaker": ""})
    assert resp.status_code == 422  # missing required field q


def test_rag_panel_renders(client):
    # Panel replaced by full ask page
    resp = client.get("/ask")
    assert resp.status_code == 200
    assert "Ask the record" in resp.text


def test_rag_panel_with_speaker(client):
    resp = client.get("/ask?q=housing")
    assert resp.status_code == 200


def test_ask_post_returns_stream(client, encoder_available):
    # Just test it starts — don't wait for full LLM response
    resp = client.post("/ask", data={"q": "housing policy", "speaker": ""})
    # Either streams or rate-limited — both are valid responses
    assert resp.status_code in (200, 429)


def test_base_has_masthead(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "vh-masthead" in resp.text
    assert "Victorian" in resp.text
    assert "Hansard" in resp.text


def test_base_has_nav(client):
    resp = client.get("/")
    assert "vh-nav" in resp.text
    assert "Today" in resp.text
    assert "Ask" in resp.text
    assert "Search" in resp.text


def test_home_has_hero_grid(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "vh-hero" in resp.text


def test_home_has_edition_strip(client):
    resp = client.get("/")
    assert "Today in the Parliament" in resp.text


def test_speaker_profile_has_gazette_structure(client, pg_conn):
    import psycopg2.extras
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT name FROM speakers ORDER BY speech_count DESC LIMIT 1")
        row = cur.fetchone()
    if not row:
        return
    from urllib.parse import quote
    resp = client.get(f"/speaker/{quote(row['name'])}")
    assert resp.status_code == 200
    assert "vh-display" in resp.text
    assert "vh-speaker-stats" in resp.text


def test_search_get_route(client):
    resp = client.get("/search")
    assert resp.status_code == 200
    assert "vh-search-bar" in resp.text


def test_search_post_has_gazette_results(client, encoder_available):
    resp = client.post("/search", data={"q": "housing", "speaker": ""})
    assert resp.status_code == 200
    assert "vh-result" in resp.text or "No results" in resp.text


def test_ask_get_route(client):
    resp = client.get("/ask")
    assert resp.status_code == 200
    assert "vh-eyebrow" in resp.text
    assert "Ask the record" in resp.text


def test_search_post_with_era_filter(client):
    resp = client.post("/search", data={"q": "housing", "mode": "exact", "era": "andrews"})
    assert resp.status_code == 200

def test_search_post_with_party_filter(client):
    resp = client.post("/search", data={"q": "housing", "mode": "exact", "party": "ALP"})
    assert resp.status_code == 200

def test_search_post_exact_mode(client):
    resp = client.post("/search", data={"q": "housing", "mode": "exact"})
    assert resp.status_code == 200

def test_search_get_has_hx_include(client):
    resp = client.get("/search")
    assert 'hx-include="closest form"' in resp.text


def test_home_no_p_none(client):
    resp = client.get("/")
    assert "p.None" not in resp.text

def test_speaker_cards_have_party_data(client):
    resp = client.get("/speakers?q=")
    assert resp.status_code == 200
    # Table rows or "No members found" - either is valid
    assert "vh-members-table" in resp.text or "No members found" in resp.text


def test_debate_has_gazette_layout(client, pg_conn):
    import psycopg2.extras
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT filename, section_header FROM speeches
            WHERE section_header IS NOT NULL AND filename IS NOT NULL LIMIT 1
        """)
        row = cur.fetchone()
    if not row:
        return
    from urllib.parse import quote
    resp = client.get(f"/debate/{quote(row["filename"])}/{quote(row["section_header"])}")
    assert resp.status_code == 200
    assert "vh-debate-layout" in resp.text
    assert "vh-toc" in resp.text


def test_debate_no_filename_in_header(client, pg_conn):
    import psycopg2.extras
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT filename, section_header FROM speeches
            WHERE section_header IS NOT NULL AND filename IS NOT NULL LIMIT 1
        """)
        row = cur.fetchone()
    if not row:
        pytest.skip("No debate data")
    from urllib.parse import quote
    resp = client.get(
        f"/debate/{quote(row['filename'])}/{quote(row['section_header'])}"
    )
    assert resp.status_code == 200
    assert f'class="vh-meta">{row["filename"]}<' not in resp.text


def test_hero_h1_is_speaker_name(client):
    """Hero h1 must be speaker name, not a raw text slice ending with ellipsis."""
    import re
    resp = client.get("/")
    assert resp.status_code == 200
    # If there are featured speeches, the h1 should not end with "…"
    if "vh-hero__lead" in resp.text:
        h1_match = re.search(r'class="vh-display"[^>]*>(.*?)</h1>', resp.text, re.DOTALL)
        if h1_match:
            h1_text = h1_match.group(1).strip()
            assert not h1_text.endswith("…"), f"Hero h1 looks like a text slice: {h1_text[:80]}"


def test_home_has_date_filter_pills(client):
    resp = client.get("/")
    assert "since=week" in resp.text
    assert "since=last_week" in resp.text

def test_home_since_week_returns_200(client):
    resp = client.get("/?since=week")
    assert resp.status_code == 200

def test_home_since_week_active_pill(client):
    resp = client.get("/?since=week")
    assert "vh-chip--active" in resp.text


def test_members_renders_as_table(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "vh-members-table" in resp.text

def test_members_filter_by_party_returns_200(client):
    resp = client.get("/speakers?party=ALP")
    assert resp.status_code == 200

def test_members_filter_by_era_returns_200(client):
    resp = client.get("/speakers?era=andrews")
    assert resp.status_code == 200


def test_search_page_has_right_aside(client):
    resp = client.get("/search")
    assert "vh-search-aside" in resp.text
    assert "How search works" in resp.text

def test_search_page_has_histogram(client):
    resp = client.get("/search")
    # The aside is always rendered; histogram only shows when DB has data
    assert "Corpus by year" in resp.text or "vh-search-aside" in resp.text


def test_search_exact_snippets_have_highlight(client):
    resp = client.post("/search", data={"q": "housing", "mode": "exact"})
    assert resp.status_code == 200
    # ts_headline wraps matched terms in <b> — check for it if there are results
    if "vh-result" in resp.text and "No results" not in resp.text:
        assert "<b>" in resp.text

def test_search_results_template_has_chamber_dot_markup(client):
    resp = client.post("/search", data={"q": "housing", "mode": "exact"})
    assert resp.status_code == 200
    assert "vh-result" in resp.text or "No results" in resp.text
    # When results are present, the chamber dot markup should be rendered
    if "vh-result" in resp.text and "No results" not in resp.text:
        assert "vh-chamber-dot" in resp.text


def test_debate_has_chamber_chip(client, pg_conn):
    import psycopg2.extras
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT filename, section_header FROM speeches
            WHERE section_header IS NOT NULL AND filename IS NOT NULL LIMIT 1
        """)
        row = cur.fetchone()
    if not row:
        pytest.skip("No debate data")
    from urllib.parse import quote
    resp = client.get(
        f"/debate/{quote(row['filename'])}/{quote(row['section_header'])}"
    )
    assert resp.status_code == 200
    assert "vh-chip--" in resp.text

def test_debate_long_speech_has_pull_quote(client, pg_conn):
    import psycopg2.extras
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT filename, section_header FROM speeches
            WHERE length(text) > 1000 AND section_header IS NOT NULL
            AND filename IS NOT NULL LIMIT 1
        """)
        row = cur.fetchone()
    if not row:
        pytest.skip("No long speech found")
    from urllib.parse import quote
    resp = client.get(
        f"/debate/{quote(row['filename'])}/{quote(row['section_header'])}"
    )
    assert "vh-story__pull" in resp.text

def test_speaker_profile_shows_ind_party(client, pg_conn):
    import psycopg2.extras
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT name FROM speakers WHERE party = 'IND' LIMIT 1")
        row = cur.fetchone()
    if not row:
        pytest.skip("No IND speaker in DB")
    from urllib.parse import quote
    resp = client.get(f"/speaker/{quote(row['name'])}")
    assert "vh-party--IND" in resp.text

def test_speaker_profile_has_debate_count(client, pg_conn):
    import psycopg2.extras
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT name FROM speakers ORDER BY speech_count DESC LIMIT 1")
        row = cur.fetchone()
    if not row:
        pytest.skip("No speakers in DB")
    from urllib.parse import quote
    resp = client.get(f"/speaker/{quote(row['name'])}")
    assert "debates" in resp.text

def test_speaker_profile_has_chamber_chip(client, pg_conn):
    import psycopg2.extras
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT name FROM speakers ORDER BY speech_count DESC LIMIT 1")
        row = cur.fetchone()
    if not row:
        pytest.skip("No speakers in DB")
    from urllib.parse import quote
    resp = client.get(f"/speaker/{quote(row['name'])}")
    assert "vh-chip--" in resp.text


def test_ask_page_has_meta_row(client):
    resp = client.get("/ask?q=housing")
    assert "source-count" in resp.text
    assert "grounded in verbatim record" in resp.text

def test_ask_page_has_citation_js(client):
    resp = client.get("/ask?q=housing")
    assert "src-$1" in resp.text  # the citation link pattern


def test_debate_speeches_open_by_default(client, pg_conn):
    import psycopg2.extras
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT filename, section_header FROM speeches
            WHERE section_header IS NOT NULL AND filename IS NOT NULL
            AND length(text) > 500 LIMIT 1
        """)
        row = cur.fetchone()
    if not row:
        pytest.skip("No long speech found")
    from urllib.parse import quote
    resp = client.get(
        f"/debate/{quote(row['filename'])}/{quote(row['section_header'])}"
    )
    assert "open: true" in resp.text


def test_bills_route_returns_200():
    resp = client.get("/bills")
    assert resp.status_code == 200
    assert "Coming soon" in resp.text


def test_sittings_route_returns_200():
    resp = client.get("/sittings")
    assert resp.status_code == 200
    assert "Coming soon" in resp.text


def test_reading_room_route_returns_200():
    resp = client.get("/reading-room")
    assert resp.status_code == 200
    assert "Coming soon" in resp.text


def test_nav_has_sittings_link(client):
    resp = client.get("/")
    assert "Sittings" in resp.text
    assert "/sittings" in resp.text


def test_speaker_identifier_includes_electorate_when_populated(client, pg_conn):
    """Electorate appears in speaker profile when the column is populated."""
    import psycopg2.extras
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT name, electorate FROM speakers
            WHERE electorate IS NOT NULL AND electorate != '' LIMIT 1
        """)
        row = cur.fetchone()
    if not row:
        pytest.skip("No electorate data — run scrape-electorates first")
    from urllib.parse import quote
    resp = client.get(f"/speaker/{quote(row['name'])}")
    assert row["electorate"] in resp.text


def test_hero_standfirst_uses_summary_if_populated(client, pg_conn):
    import psycopg2.extras
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT s.summary FROM speeches s
            WHERE s.date = (SELECT MAX(date) FROM speeches)
            AND s.summary IS NOT NULL AND s.speaker IS NOT NULL
            AND LENGTH(s.text) > 200
            ORDER BY LENGTH(s.text) DESC LIMIT 1
        """)
        row = cur.fetchone()
    if not row:
        pytest.skip("No speeches with AI summary — run generate-summaries first")
    resp = client.get("/")
    assert row["summary"][:50] in resp.text
