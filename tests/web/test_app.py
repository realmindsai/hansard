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
    """The strip now names the latest sitting instead of claiming "Today".

    The old heading said "Today in the Parliament" above a date that was months
    in the past — a promise the data could not keep (hansard-r2g).
    """
    resp = client.get("/")
    assert "Latest sitting" in resp.text
    assert "Today in the Parliament" not in resp.text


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
    # The meta row used to assert "grounded in verbatim record only", which
    # overclaims: the cited excerpts are verbatim, the prose around them is
    # generated. It now links to the page that says so (hansard-bzq).
    assert "/about-data" in resp.text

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


def test_bills_route_is_no_longer_a_stub():
    """hansard-gx0: /bills was a 'Coming soon.' page with no site chrome."""
    resp = client.get("/bills")
    assert resp.status_code == 200
    assert "Coming soon" not in resp.text
    assert "vh-masthead" in resp.text


def test_sittings_route_is_no_longer_a_stub():
    """hansard-cbi: /sittings was a 'Coming soon.' page that dropped the site
    chrome entirely. It is now a real index of every sitting day."""
    resp = client.get("/sittings")
    assert resp.status_code == 200
    assert "Coming soon" not in resp.text
    assert "vh-masthead" in resp.text


def test_reading_room_is_gone():
    """Dropped (hansard-cbi): it had no definition anyone could state, and a nav
    item that leads to "Coming soon" costs more than the unbuilt feature is
    worth on a site whose value proposition is trustworthiness."""
    assert client.get("/reading-room").status_code == 404
    assert "Reading room" not in client.get("/").text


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
    """The hero shows a summary rather than a bare title when one exists.

    The hero is now the BUSIEST DEBATE on the latest sitting day, not the single
    longest speech (hansard-5q4), so this asks the feed builder which debate
    leads and then checks that debate's summary is what the page renders.
    """
    from web.app.routers.speakers import _fetch_featured
    cards = _fetch_featured(limit=1)
    if not cards:
        pytest.skip("No speeches loaded")
    if not cards[0].get("summary"):
        pytest.skip("Lead debate has no AI summary — run generate-summaries first")
    # Compare against the escaped form: the page is HTML, and any summary
    # containing an apostrophe ("the Minister's selection of 14 days") renders
    # as &#39;. The raw-substring assertion passed only for as long as the lead
    # summary happened to contain nothing escapable.
    import html as _html
    resp = client.get("/")
    assert _html.escape(cards[0]["summary"][:50]) in resp.text


def test_feed_has_no_duplicate_debate_cards(client, pg_conn):
    """Regression for hansard-5q4: the feed showed the same speaker/bill/date twice."""
    from web.app.routers.speakers import _fetch_featured
    cards = _fetch_featured(limit=6)
    if not cards:
        pytest.skip("No speeches loaded")
    keys = [(c["date"], c["section_header"]) for c in cards]
    assert len(keys) == len(set(keys)), f"duplicate debate cards: {keys}"
    # Every card carries a quote — the old bare repeat had no snippet at all.
    assert all(c["quote"] for c in cards)


def test_masthead_member_count_matches_speakers_table(client, pg_conn):
    """Regression for hansard-zlb: the page showed 663 / 193 / ~200 at once."""
    with pg_conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM speakers")
        n = cur.fetchone()[0]
    resp = client.get("/")
    assert f"{n:,} members who spoke" in resp.text
    for stale in ("94,000+", "Est. 1856", "170 years", "663 members"):
        assert stale not in resp.text


def test_no_speaker_name_is_title_cased_into_wrongness(client, pg_conn):
    """Regression for hansard-ggo: `| title` turned McArthur into Mcarthur.

    Compares against the HTML-escaped name, since Jinja escapes apostrophes
    ("O'Brien" renders as "O&#39;Brien").
    """
    import psycopg2.extras
    from markupsafe import escape
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT display_name FROM speakers
            WHERE display_name ~ '(Mc|Mac)[A-Z]' LIMIT 5
        """)
        rows = cur.fetchall()
    if not rows:
        pytest.skip("No Mc/Mac names present")
    resp = client.get("/speakers?all=1")
    for row in rows:
        name = row["display_name"]
        assert str(escape(name)) in resp.text, f"{name!r} missing from members table"
        mangled = name.title()          # what Jinja's `title` filter produced
        if mangled != name:
            assert str(escape(mangled)) not in resp.text, \
                f"mis-cased {mangled!r} rendered instead of {name!r}"


def test_members_url_serves_a_full_page_to_a_browser(client):
    """hansard-419: /speakers returned a bare htmx fragment.

    The nav and footer link to /speakers, so ordinary navigation landed on a
    naked table — no doctype, no stylesheet, no masthead, no nav — rendered in
    default browser styling.
    """
    resp = client.get("/speakers")
    assert resp.status_code == 200
    assert "<!DOCTYPE html>" in resp.text
    assert "style.css" in resp.text
    assert "vh-masthead" in resp.text
    assert "vh-nav" in resp.text
    # the table itself is still there
    assert "vh-members-table" in resp.text


def test_members_url_serves_a_fragment_to_htmx(client):
    """The same URL must still return just the fragment for htmx swaps."""
    resp = client.get("/speakers", headers={"HX-Request": "true"})
    assert resp.status_code == 200
    assert "<!DOCTYPE html>" not in resp.text
    assert "vh-masthead" not in resp.text
    assert "vh-members-table" in resp.text


def test_members_page_marks_nav_active(client):
    resp = client.get("/speakers")
    assert "vh-nav__item--active" in resp.text


def test_members_page_keeps_filters_and_sorting(client):
    """Controls must be present on the full page, not only on the homepage."""
    resp = client.get("/speakers")
    assert "member-controls" in resp.text
    assert "vh-sort" in resp.text
    assert 'id="speaker-grid"' in resp.text


def test_sittings_index_renders(client, pg_conn):
    """hansard-cbi: replaced the 'Coming soon.' stub with a real index."""
    resp = client.get("/sittings")
    assert resp.status_code == 200
    assert "<!DOCTYPE html>" in resp.text          # a real page, not a bare stub
    assert "vh-masthead" in resp.text
    assert "Coming soon" not in resp.text
    assert "vh-sitting-card" in resp.text or "No sitting days" in resp.text


def test_sitting_day_page_lists_that_days_debates(client, pg_conn):
    with pg_conn.cursor() as cur:
        cur.execute("SELECT max(date) FROM speeches WHERE date <> ''")
        latest = cur.fetchone()[0]
    if not latest:
        pytest.skip("No speeches loaded")
    resp = client.get(f"/sittings/{latest}")
    assert resp.status_code == 200
    assert "vh-members-table" in resp.text
    # The day label is prose, not the ISO string (hansard-r2g).
    assert latest not in resp.text.split("</head>")[-1] or "Official PDF" in resp.text


def test_sitting_day_rejects_a_non_date(client):
    assert client.get("/sittings/not-a-date").status_code == 404


def test_sitting_day_404s_for_a_non_sitting_date(client, pg_conn):
    assert client.get("/sittings/1900-01-01").status_code == 404


def test_bills_index_is_a_full_page(client, pg_conn):
    """hansard-gx0: replaced the 'Coming soon.' stub."""
    resp = client.get("/bills")
    assert resp.status_code == 200
    assert "Coming soon" not in resp.text
    assert "<!DOCTYPE html>" in resp.text
    assert "vh-masthead" in resp.text
    assert "vh-members-table" in resp.text


def test_bills_index_serves_fragment_to_htmx(client, pg_conn):
    resp = client.get("/bills", headers={"HX-Request": "true"})
    assert resp.status_code == 200
    assert "<!DOCTYPE html>" not in resp.text
    assert "vh-members-table" in resp.text


def test_bills_index_states_the_caveat(client, pg_conn):
    """The page must not let a reader infer a verdict from a missing stage."""
    import re
    text = re.sub(r"\s+", " ", client.get("/bills").text)
    assert "does not say whether a bill became law" in text
    assert "Stages shown are those recorded in Hansard" in text


def test_bill_detail_renders_a_stage_timeline(client, pg_conn):
    from web.app.bills import fetch_bills
    bills = fetch_bills(pg_conn)
    if not bills:
        pytest.skip("No bills in corpus")
    resp = client.get(f"/bills/{bills[0]['slug']}")
    assert resp.status_code == 200
    assert "Passage through the Parliament" in resp.text
    assert "vh-stage" in resp.text


def test_bill_detail_never_claims_passed_or_defeated(client, pg_conn):
    """Royal assent is recorded for only 28% of bills, so a verdict would be a
    factual error on 235 bills that reached third reading."""
    from web.app.bills import fetch_bills
    bills = fetch_bills(pg_conn)
    if not bills:
        pytest.skip("No bills in corpus")
    for b in bills[:5]:
        text = client.get(f"/bills/{b['slug']}").text
        body = text.split("</head>")[-1].lower()
        assert "became law" not in body.replace("does not say whether the bill became law", "")
        assert ">passed<" not in body
        assert "defeated" not in body


def test_bill_detail_404s_for_unknown_slug(client, pg_conn):
    assert client.get("/bills/no-such-bill-9999").status_code == 404


def test_bills_nav_label_is_bills_not_topics(client):
    text = client.get("/").text
    assert ">Bills<" in text
    assert "Topics" not in text


def test_sittings_index_shows_no_undecodable_chamber_codes(client, pg_conn):
    """hansard-vg7: LA/LC were never explained and were identical on 90% of cards."""
    import re
    text = client.get("/sittings").text
    body = text.split("</head>")[-1]
    # No bare two-letter codes as badge content.
    assert not re.search(r">\s*(LA|LC)\s*<", body)


def test_sittings_index_flags_only_single_house_days(client, pg_conn):
    """The note is the exception, not the norm — it must not appear on every card."""
    import re
    body = client.get("/sittings").text.split("</head>")[-1]
    cards = len(re.findall(r"vh-sitting-card\"", body))
    notes = len(re.findall(r"(Council|Assembly) only", body))
    if cards == 0:
        pytest.skip("No sitting days loaded")
    assert notes < cards, "the note should mark exceptions, not appear on every card"


def test_sitting_day_names_the_chamber_in_words(client, pg_conn):
    with pg_conn.cursor() as cur:
        cur.execute("SELECT max(date) FROM speeches WHERE date <> ''")
        latest = cur.fetchone()[0]
    if not latest:
        pytest.skip("No speeches loaded")
    import re
    body = client.get(f"/sittings/{latest}").text.split("</head>")[-1]
    assert re.search(r">(Council|Assembly)<", body)
    assert not re.search(r">\s*(LA|LC)\s*<", body)


def test_featured_card_summary_comes_from_the_earliest_contribution(client, pg_conn):
    """The hero must not change because rows moved in the heap.

    _fetch_featured had no ORDER BY, and build_debate_cards takes the FIRST
    non-null summary it sees. Row order for an unordered scan is a Postgres
    implementation detail, so rewriting rows — as the paragraph backfill did to
    50,488 of them — silently changed which speech's summary led the homepage.
    The corpus had not changed; only the heap had.

    Pinning it to spoken order also makes the card mean something: the summary
    and quote come from the start of the debate rather than an arbitrary point
    in it.
    """
    from web.app.routers.speakers import _fetch_featured
    cards = _fetch_featured(limit=1)
    if not cards:
        pytest.skip("No speeches loaded")
    card = cards[0]
    with pg_conn.cursor() as cur:
        cur.execute("""
            SELECT summary FROM speeches
            WHERE date = %s AND section_header = %s
              AND summary IS NOT NULL AND length(text) > 200
              AND speaker IS NOT NULL
            ORDER BY sequence_id
            LIMIT 1
        """, [card["date"], card["section_header"]])
        row = cur.fetchone()
    if row is None:
        pytest.skip("Lead debate has no summarised contribution")
    assert card["summary"] == row[0]
