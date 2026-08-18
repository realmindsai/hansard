"""Tests for Task 10: the /members index — pagination, dynamic chamber/status
filters, party timelines, and the /speakers -> /members redirect.

Fixture speakers are inserted DIRECTLY into the `speakers` table (unlike
tests/web/test_queries_members.py, which goes through speeches + rebuild_speakers
— unnecessary here since _fetch_speakers reads speakers/speaker_year_counts/
speaker_parties directly, never speeches). The exception-safety shape mirrors
that file: setup rolls back and re-raises on failure so the shared session-scoped
`pg_conn` never gets left in an aborted-transaction state, and cleanup runs in
`finally`.

Route-level assertions go through the `client` fixture, which calls the FastAPI
route through web/app/db.get_conn() — a SEPARATE pooled connection from the
test's `pg_conn`. Fixture rows are therefore committed (not left in an open
transaction on pg_conn) so the pooled connection can see them, then deleted and
committed again at teardown (same pattern as tests/web/test_generate_summaries.py).

The 300s TTL cache in _fetch_speakers is module-global and keyed on the full
param tuple; an autouse fixture clears it before/after every test in this
module so one test's committed-then-deleted fixture rows can never leak into
another test's response via a stale cache entry.
"""
import pytest

from web.app.routers import speakers as speakers_router

_PAGE_PREFIX = "zzfixpage"
_FILT_PREFIX = "zzfixfilt"


def _insert_speaker(conn, *, name, display_name, party=None, houses=None,
                    is_current=None, first_seen="2099-01-01",
                    last_seen="2099-06-01", speech_count=10, sitting_days=5,
                    house_sitting_days=5, speeches_per_sitting_day=2.0,
                    electorate=None):
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO speakers (name, display_name, party, electorate, houses,
                                  first_seen, last_seen, speech_count, sitting_days,
                                  house_sitting_days, speeches_per_sitting_day,
                                  is_current, portrait, pov_url)
            VALUES (%(name)s, %(display_name)s, %(party)s, %(electorate)s, %(houses)s,
                    %(first_seen)s, %(last_seen)s, %(speech_count)s, %(sitting_days)s,
                    %(house_sitting_days)s, %(speeches_per_sitting_day)s,
                    %(is_current)s, FALSE, NULL)
        """, dict(name=name, display_name=display_name, party=party,
                  electorate=electorate, houses=houses,
                  first_seen=first_seen, last_seen=last_seen,
                  speech_count=speech_count, sitting_days=sitting_days,
                  house_sitting_days=house_sitting_days,
                  speeches_per_sitting_day=speeches_per_sitting_day,
                  is_current=is_current))


@pytest.fixture(autouse=True)
def _no_stale_cache():
    """The TTL cache is process-global; a test's committed-then-deleted rows
    must never be served to a later test from a stale entry."""
    speakers_router._clear_members_cache()
    yield
    speakers_router._clear_members_cache()


@pytest.fixture
def pagination_fixture(pg_conn):
    """30 fixture speakers, alphabetically ordered by display_name, so
    sort=name gives a deterministic page 1 / page 2 split (25 + 5)."""
    conn = pg_conn
    names = [f"{_PAGE_PREFIX}-{i:03d}" for i in range(1, 31)]
    try:
        for i, name in enumerate(names, start=1):
            _insert_speaker(conn, name=name,
                            display_name=f"Zzfixpage Member{i:03d}",
                            party="ALP", houses=["Legislative Assembly"],
                            is_current=True)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    try:
        yield names
    finally:
        conn.rollback()
        with conn.cursor() as cur:
            cur.execute("DELETE FROM speakers WHERE name = ANY(%s)", [names])
        conn.commit()


@pytest.fixture
def filter_fixture(pg_conn):
    """6 fixture speakers spanning party/chamber/status combinations,
    including one with is_current NULL — pipeline-unbackfilled members
    (speakers.is_current is "owned by a later pipeline stage" per
    store.rebuild_speakers's docstring, so NULL is a real, common state, not
    an edge case) must fall under "former", not be silently excluded from
    both branches."""
    conn = pg_conn
    rows = [
        ("alp-cur-assembly", "Aria Alptest", "ALP", ["Legislative Assembly"], True),
        ("lib-form-assembly", "Bella Libtest", "LIB", ["Legislative Assembly"], False),
        ("grn-cur-assembly", "Carla Grntest", "GRN", ["Legislative Assembly"], True),
        ("alp-cur-council", "Council Onealp", "ALP", ["Legislative Council"], True),
        ("lib-form-council", "Council Twolib", "LIB", ["Legislative Council"], False),
        ("ind-null-assembly", "Nora Nulltest", "IND", ["Legislative Assembly"], None),
    ]
    names = [f"{_FILT_PREFIX}-{suffix}" for suffix, *_ in rows]
    try:
        for (suffix, display, party, houses, is_current), name in zip(rows, names):
            _insert_speaker(conn, name=name, display_name=display, party=party,
                            houses=houses, is_current=is_current)
            # rebuild-speakers writes a speaker_parties row per member/party,
            # and the filter bar's party chips are sourced from that table (a
            # party a member has LEFT exists nowhere else), so a fixture that
            # only writes speakers is not a member the chips can see.
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO speaker_parties (name, party, first_seen,
                                                 last_seen, speech_count)
                    VALUES (%s, %s, '2099-01-01', '2099-06-01', 10)
                    ON CONFLICT (name, party) DO NOTHING
                """, (name, party))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    try:
        yield names
    finally:
        conn.rollback()
        with conn.cursor() as cur:
            cur.execute("DELETE FROM speaker_parties WHERE name = ANY(%s)", [names])
            cur.execute("DELETE FROM speakers WHERE name = ANY(%s)", [names])
        conn.commit()


class TestSpeakersRedirect:
    def test_redirect_preserves_query_string(self, client):
        resp = client.get("/speakers?party=ALP&sort=name", follow_redirects=False)
        assert resp.status_code == 301
        assert resp.headers["location"] == "/members?party=ALP&sort=name"

    def test_redirect_with_no_query_string(self, client):
        resp = client.get("/speakers", follow_redirects=False)
        assert resp.status_code == 301
        assert resp.headers["location"] == "/members"


class TestPagination:
    def test_page_two_differs_from_page_one_and_shows_count(self, client, pagination_fixture):
        r1 = client.get("/members?sort=name&page=1")
        r2 = client.get("/members?sort=name&page=2")
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert "Zzfixpage Member001" in r1.text
        assert "Zzfixpage Member001" not in r2.text
        assert "Zzfixpage Member030" in r2.text
        assert "Zzfixpage Member030" not in r1.text
        assert "Page 2 of 2" in r2.text
        assert "30 members" in r2.text


class TestStateBinding:
    def test_party_chip_checked_and_sort_option_selected(self, client, filter_fixture):
        r = client.get("/members?party=ALP&sort=name")
        assert r.status_code == 200
        assert 'name="party" value="ALP" checked' in r.text
        assert '<option value="name" selected>' in r.text


class TestChamberFilter:
    def test_chamber_council_returns_only_council_members(self, client, filter_fixture):
        r = client.get("/members?chamber=council")
        assert r.status_code == 200
        assert "Council Onealp" in r.text
        assert "Council Twolib" in r.text
        assert "Aria Alptest" not in r.text
        assert "Bella Libtest" not in r.text
        assert "Carla Grntest" not in r.text


class TestStatusFilter:
    def test_status_current_filters_on_is_current(self, client, filter_fixture):
        r = client.get("/members?status=current")
        assert r.status_code == 200
        assert "Aria Alptest" in r.text
        assert "Carla Grntest" in r.text
        assert "Council Onealp" in r.text
        assert "Bella Libtest" not in r.text
        assert "Council Twolib" not in r.text
        assert "Nora Nulltest" not in r.text

    def test_status_former_filters_on_is_current_false(self, client, filter_fixture):
        r = client.get("/members?status=former")
        assert r.status_code == 200
        assert "Bella Libtest" in r.text
        assert "Council Twolib" in r.text
        assert "Aria Alptest" not in r.text
        assert "Carla Grntest" not in r.text
        assert "Council Onealp" not in r.text

    def test_status_former_includes_is_current_null(self, client, filter_fixture):
        """A member whose is_current has never been backfilled (NULL) must
        show up under "former", not vanish from both branches."""
        r = client.get("/members?status=former")
        assert r.status_code == 200
        assert "Nora Nulltest" in r.text


class TestRowLinks:
    def test_member_row_links_to_the_canonical_member_route(self, client, filter_fixture):
        """Task 11 landed /members/<key> and turned /speaker/<key> into a 301,
        so row links point straight at the canonical URL rather than bouncing
        every member link on this page (and the homepage) through a redirect."""
        r = client.get("/members?party=ALP")
        assert r.status_code == 200
        assert 'href="/members/zzfixfilt-alp-cur-assembly"' in r.text
        assert 'href="/speaker/zzfixfilt-alp-cur-assembly"' not in r.text


# --- Fix wave: index electorate, party-chip source, machine formats, cache ---

_ELECT_PREFIX = "zzfixelect"


@pytest.fixture
def electorate_fixture(pg_conn):
    """Two members with electorates the index must both search and render.

    The electorate string deliberately shares no substring with either the
    canonical key or the display name, so a hit can only have come from the
    electorate column.
    """
    conn = pg_conn
    rows = [
        (f"{_ELECT_PREFIX}-assembly", "Ella Assemblytest", "ALP",
         ["Legislative Assembly"], "Wombatville"),
        (f"{_ELECT_PREFIX}-council", "Cara Counciltest", "GRN",
         ["Legislative Council"], "Northern Wombat Region"),
    ]
    names = [r[0] for r in rows]
    try:
        for name, display, party, houses, electorate in rows:
            _insert_speaker(conn, name=name, display_name=display, party=party,
                            houses=houses, electorate=electorate,
                            is_current=True)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    try:
        yield names
    finally:
        conn.rollback()
        with conn.cursor() as cur:
            cur.execute("DELETE FROM speakers WHERE name = ANY(%s)", [names])
        conn.commit()


@pytest.fixture
def party_history_fixture(pg_conn):
    """One member who crossed the floor: speakers.party holds only where they
    ended up, speaker_parties holds every party they ever sat for."""
    conn = pg_conn
    name = f"{_ELECT_PREFIX}-crossbench"
    try:
        _insert_speaker(conn, name=name, display_name="Fiona Crosstest",
                        party="ZZCURRENTP", houses=["Legislative Assembly"],
                        is_current=True)
        with conn.cursor() as cur:
            for party, first_seen in (("ZZFORMERP", "2099-01-01"),
                                      ("ZZCURRENTP", "2099-03-01")):
                cur.execute("""
                    INSERT INTO speaker_parties (name, party, first_seen,
                                                 last_seen, speech_count)
                    VALUES (%s, %s, %s, '2099-06-01', 5)
                """, (name, party, first_seen))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    try:
        yield name
    finally:
        conn.rollback()
        with conn.cursor() as cur:
            cur.execute("DELETE FROM speaker_parties WHERE name = %s", (name,))
            cur.execute("DELETE FROM speakers WHERE name = %s", (name,))
        conn.commit()


class TestElectorateSearch:
    def test_text_search_matches_electorate(self, client, electorate_fixture):
        """The spec's text search is "name AND electorate" — matching what
        queries.resolve_speaker already does for MCP. Searching a district
        name is how most people know their member."""
        r = client.get("/members?q=Wombatville")
        assert r.status_code == 200
        assert "Ella Assemblytest" in r.text


class TestIndexRowRendering:
    def test_row_shows_electorate_and_chamber_chip(self, client, electorate_fixture):
        """Chamber comes from speakers.houses, never page_header (NULL
        corpus-wide — the bug that rendered every member as Assembly)."""
        r = client.get("/members?q=zzfixelect")
        assert r.status_code == 200
        assert "Northern Wombat Region" in r.text
        assert "vh-chip--council" in r.text
        assert "vh-chip--assembly" in r.text


class TestPartyOptions:
    def test_options_come_from_speaker_parties_not_speakers_party(
            self, client, party_history_fixture):
        """speakers.party is one snapshot per member; a party a member has
        LEFT survives only in speaker_parties. Sourcing chips from
        speakers.party silently drops those parties from the filter bar."""
        from web.app.routers.speakers import _fetch_party_options
        chips, rest = _fetch_party_options()
        parties = {row["party"] for row in chips + rest}
        assert "ZZFORMERP" in parties
        assert "ZZCURRENTP" in parties
        counts = {row["party"]: row["n"] for row in chips + rest}
        assert counts["ZZFORMERP"] == 1


class TestPartyFilterMatchesChipCounts:
    def test_filtering_on_a_party_a_member_left_finds_them(
            self, client, party_history_fixture):
        """The chip counts come from speaker_parties, so the filter must too:
        a chip for a party somebody has since LEFT otherwise renders with a
        count and then filters to zero members. A floor-crosser is findable
        under every party they sat for."""
        r = client.get("/members?party=ZZFORMERP")
        assert r.status_code == 200
        assert "Fiona Crosstest" in r.text

    def test_filtering_on_the_current_party_still_works(
            self, client, party_history_fixture):
        r = client.get("/members?party=ZZCURRENTP")
        assert r.status_code == 200
        assert "Fiona Crosstest" in r.text

    def test_chip_count_and_filter_result_agree(self, client,
                                                party_history_fixture):
        from web.app.routers.speakers import _fetch_party_options, _fetch_speakers
        chips, rest = _fetch_party_options()
        counts = {row["party"]: row["n"] for row in chips + rest}
        rows, total, *_ = _fetch_speakers(party=["ZZFORMERP"])
        assert total == counts["ZZFORMERP"]


class TestMachineFormats:
    def test_md_has_envelope_and_member_line(self, client, electorate_fixture):
        r = client.get("/members", params={"q": "zzfixelect", "format": "md"})
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/markdown")
        assert "Corpus" in r.text
        assert "This block:" in r.text
        assert "page 1 of 1" in r.text
        assert "2 members total" in r.text
        assert "Ella Assemblytest" in r.text
        assert "Wombatville" in r.text
        # the honest metric label, not a bare "per sitting day"
        assert "per sitting day of their house" in r.text
        # the key an agent needs to follow up with /members/<key>?format=md
        assert "zzfixelect-assembly" in r.text

    def test_json_parses_with_total(self, client, electorate_fixture):
        r = client.get("/members", params={"q": "zzfixelect", "format": "json"})
        assert r.status_code == 200
        body = r.json()
        assert body["total"] == 2
        assert body["page"] == 1
        assert "coverage" in body
        names = {row["name"] for row in body["results"]}
        assert "zzfixelect-assembly" in names

    def test_html_unaffected_without_format(self, client, electorate_fixture):
        r = client.get("/members", params={"q": "zzfixelect"})
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/html")


class TestMembersCacheBounds:
    """The whole-fetch cache is keyed on the full param tuple, so a crawler
    walking ?q= and ?page= combinations mints an unbounded number of entries
    that a TTL alone never reclaims — nothing re-reads an expired key to
    evict it."""

    def test_insert_caps_total_entries(self):
        import time as _time
        speakers_router._clear_members_cache()
        now = _time.monotonic()
        for i in range(speakers_router._MEMBERS_CACHE_MAX + 100):
            speakers_router._cache_put((f"q{i}",), now, ([], 0, "rate", 1, 1))
        assert (len(speakers_router._members_cache)
                <= speakers_router._MEMBERS_CACHE_MAX)
        speakers_router._clear_members_cache()

    def test_insert_evicts_expired_entries(self):
        import time as _time
        speakers_router._clear_members_cache()
        now = _time.monotonic()
        stale = now - speakers_router._MEMBERS_CACHE_TTL - 1
        speakers_router._cache_put(("stale",), stale, ([], 0, "rate", 1, 1))
        speakers_router._cache_put(("fresh",), now, ([], 0, "rate", 1, 1))
        assert ("stale",) not in speakers_router._members_cache
        assert ("fresh",) in speakers_router._members_cache
        speakers_router._clear_members_cache()

    def test_cap_drops_the_oldest_entry_first(self):
        """Every timestamp here stays well inside the TTL, so the entry that
        disappears can only have been dropped by the cap — an earlier version
        of this test spread the inserts over 500 seconds and was really just
        watching the expiry sweep."""
        import time as _time
        speakers_router._clear_members_cache()
        now = _time.monotonic()
        span = speakers_router._MEMBERS_CACHE_MAX * 0.1  # 50s at MAX=500
        assert span + 60 < speakers_router._MEMBERS_CACHE_TTL
        for i in range(speakers_router._MEMBERS_CACHE_MAX):
            speakers_router._cache_put((f"q{i}",), now + i * 0.1,
                                       ([], 0, "rate", 1, 1))
        assert (len(speakers_router._members_cache)
                == speakers_router._MEMBERS_CACHE_MAX)
        speakers_router._cache_put(("newest",), now + 60, ([], 0, "rate", 1, 1))
        assert ("q0",) not in speakers_router._members_cache
        # everything else survived: this was the cap, not the expiry sweep
        assert ("q1",) in speakers_router._members_cache
        assert (f"q{speakers_router._MEMBERS_CACHE_MAX - 1}",) in \
            speakers_router._members_cache
        assert ("newest",) in speakers_router._members_cache
        speakers_router._clear_members_cache()
