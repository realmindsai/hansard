"""Tests for Task 11: the /members/<key> member profile page.

What this file pins down:
- the chamber chip comes from `speakers.houses`, NOT from the most common
  `speeches.page_header` (the old profile route derived "council vs assembly"
  from page_header, which is the header of the PAGE the speech was printed on
  — a Council member's contribution reprinted under an Assembly running head
  was labelled Assembly). The fixture deliberately sets page_header to
  "Legislative Assembly" for a Council-only member so a regression flips the
  assertion.
- roles, notable speeches, interactions, topic links, the speech list and its
  pagination all come from `queries.speaker_profile` / `queries.list_speeches`.
- `/speaker/<name>` is now a 301 to `/members/<name>` with the query string
  intact, so the machine formats (?format=md|json) keep working on the old URL.

Fixture rows are inserted DIRECTLY (speeches + speakers + speaker_parties +
speaker_roles + interjections) rather than through `rebuild_speakers`, because
route-level assertions go through the `client` fixture — a SEPARATE pooled
connection — so the rows must be COMMITTED, and committing a full
`rebuild_speakers` would rewrite every row in `speakers` (dropping the
is_current/portrait backfill a later pipeline stage owns) on a dev box pointed
at the real corpus. Dates are >= 2099-01-01 so they can never collide with a
real corpus, mirroring tests/extract/test_store.py's convention.

Exception-safety mirrors tests/web/test_queries_members.py: setup rolls back
and re-raises so the shared session-scoped `pg_conn` is never left in an
aborted-transaction state, and cleanup runs in `finally`.
"""
import re
from urllib.parse import quote

import pytest

_KEY = "zzfixprof vera councilonly"
_OTHER_KEY = "zzfixprof bob other"
_BILL_SECTION = "SPECIAL WIDGETS BILL 2099"
_ROLE = "Minister for Widgets"

# Speeches in the fixture: we have a repeat contribution to the same debate
# (date, section) so debate_count < speech_count. (4 speeches, 3 debates)
_SPEECHES = [
    # (sequence_id, date, section_header, activity_type, text)
    (990001, "2099-01-01", _BILL_SECTION, "Second reading",
     "I move that this bill be read a second time. " * 4),
    (990002, "2099-02-15", "MEMBERS STATEMENTS", "Members statements",
     "A statement about widget factories in the north. " * 6),
    (990003, "2099-03-20", "PETITIONS", "Petitions",
     "I present a petition from residents about widget noise. " * 3),
    (990004, "2099-01-01", _BILL_SECTION, "Second reading",
     "A repeat contribution in the SAME debate. " * 3),
]
_OTHER_SPEECH = (990005, "2099-01-05", "FOURTH DEBATE", "Bills",
                 "As I was saying, the budget papers show growth. " * 4)


def _insert_speech(cur, seq, date, section, activity, text, speaker,
                   speaker_key):
    cur.execute("""
        INSERT INTO speeches (speaker, speaker_key, text, date, section_header,
                              page_header, filename, page_no, sequence_id,
                              house, activity_type, debate_title, source_method,
                              pdf_url)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'api', %s)
        RETURNING id
    """, [speaker, speaker_key, text, date, section,
          # Deliberately the WRONG chamber: page_header is the running head of
          # the printed page, not the member's house.
          "Legislative Assembly",
          f"{date}_{seq}", 1, seq, "Legislative Council", activity, section,
          "https://example.com/x.pdf"])
    return cur.fetchone()[0]


def _insert_speaker(cur, *, name, display_name, party, houses, electorate,
                    first_seen, last_seen, speech_count):
    cur.execute("""
        INSERT INTO speakers (name, display_name, party, electorate, houses,
                              first_seen, last_seen, speech_count, sitting_days,
                              house_sitting_days, speeches_per_sitting_day,
                              is_current, portrait, pov_url)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE, FALSE, NULL)
    """, [name, display_name, party, electorate, houses, first_seen, last_seen,
          speech_count, speech_count, speech_count, 1.0])


@pytest.fixture
def profile_fixture(pg_conn):
    conn = pg_conn
    try:
        with conn.cursor() as cur:
            ids = {}
            for seq, date, section, activity, text in _SPEECHES:
                ids[section] = _insert_speech(
                    cur, seq, date, section, activity, text,
                    "Vera Councilonly", _KEY)
            seq, date, section, activity, text = _OTHER_SPEECH
            other_id = _insert_speech(cur, seq, date, section, activity, text,
                                      "Bob Other", _OTHER_KEY)

            _insert_speaker(cur, name=_KEY, display_name="Vera Councilonly",
                            party="LIB", houses=["Legislative Council"],
                            electorate="Northern Victoria",
                            first_seen="2099-01-01", last_seen="2099-03-20",
                            speech_count=4)
            _insert_speaker(cur, name=_OTHER_KEY, display_name="Bob Other",
                            party="ALP", houses=["Legislative Assembly"],
                            electorate="Otherville",
                            first_seen="2099-01-05", last_seen="2099-01-05",
                            speech_count=1)

            cur.execute("""
                INSERT INTO speaker_parties (name, party, first_seen, last_seen,
                                             speech_count)
                VALUES (%s, 'LIB', '2099-01-01', '2099-03-20', 4)
            """, [_KEY])
            cur.execute("""
                INSERT INTO speaker_roles (speaker_key, role, first_seen,
                                           last_seen, speech_count)
                VALUES (%s, %s, '2099-01-01', '2099-02-15', 2)
            """, [_KEY, _ROLE])

            # Bob interjects on Vera's members statement (receives +
            # most_interjected); Vera interjects on Bob's speech (gives).
            cur.execute("""
                INSERT INTO interjections (speech_id, target_key,
                                           interjector_key, interjector_raw,
                                           date, section_header)
                VALUES (%s, %s, %s, 'Bob Other', '2099-02-15',
                        'MEMBERS STATEMENTS')
            """, [ids["MEMBERS STATEMENTS"], _KEY, _OTHER_KEY])
            cur.execute("""
                INSERT INTO interjections (speech_id, target_key,
                                           interjector_key, interjector_raw,
                                           date, section_header)
                VALUES (%s, %s, %s, 'Vera Councilonly', '2099-01-05',
                        'FOURTH DEBATE')
            """, [other_id, _OTHER_KEY, _KEY])
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    try:
        yield _KEY
    finally:
        conn.rollback()
        with conn.cursor() as cur:
            cur.execute("DELETE FROM interjections WHERE date >= '2099-01-01'")
            cur.execute("DELETE FROM speeches WHERE date >= '2099-01-01'")
            cur.execute("DELETE FROM speaker_roles WHERE speaker_key = ANY(%s)",
                        [[_KEY, _OTHER_KEY]])
            cur.execute("DELETE FROM speaker_parties WHERE name = ANY(%s)",
                        [[_KEY, _OTHER_KEY]])
            cur.execute("DELETE FROM speakers WHERE name = ANY(%s)",
                        [[_KEY, _OTHER_KEY]])
        conn.commit()


def _get(client, key, **params):
    url = f"/members/{quote(key)}"
    return client.get(url, params=params or None)


class TestChamber:
    def test_council_only_member_renders_legislative_council(
            self, client, profile_fixture):
        """Regression: the chamber came from the most common page_header, so a
        Council member printed under an Assembly running head was mislabelled.
        It now comes from speakers.houses."""
        r = _get(client, profile_fixture)
        assert r.status_code == 200
        assert "Legislative Council" in r.text
        assert "Legislative Assembly" not in r.text


class TestRoles:
    def test_roles_line_renders_when_speaker_roles_has_rows(
            self, client, profile_fixture):
        r = _get(client, profile_fixture)
        assert _ROLE in r.text
        # Years, so a reader can see when the role was held.
        assert "2099" in r.text


class TestNotable:
    def test_most_interjected_card_links_to_a_debate_url(
            self, client, profile_fixture):
        r = _get(client, profile_fixture)
        assert "Most interjected" in r.text
        # The most-interjected speech is the members statement. A debate is
        # (date, section_header) — the /debate route recovers the date from the
        # first path segment, and speaker_profile's notable rows carry the date,
        # not a per-speech filename.
        assert re.search(r'href="/debate/2099-02-15/[^"]+"', r.text)

    def test_first_last_longest_cards_present(self, client, profile_fixture):
        r = _get(client, profile_fixture)
        for label in ("First speech", "Latest speech", "Longest speech"):
            assert label in r.text


class TestTopics:
    def test_bill_section_links_to_the_bill_page(self, client, profile_fixture):
        """top_sections entries that name a bill link to /bills/<slug>; the
        slug and the bill test both come from web/app/bills.py, never a second
        copy of the regex."""
        from web.app.bills import bill_slug
        r = _get(client, profile_fixture)
        assert f'href="/bills/{bill_slug(_BILL_SECTION)}"' in r.text

    def test_non_bill_section_links_to_search(self, client, profile_fixture):
        r = _get(client, profile_fixture)
        assert "/search?q=" in r.text


class TestInteractions:
    def test_both_directions_render_with_member_links(
            self, client, profile_fixture):
        r = _get(client, profile_fixture)
        assert "Interjects on" in r.text
        assert "Interjected by" in r.text
        assert f'href="/members/{quote(_OTHER_KEY)}"' in r.text

    def test_lower_bound_caveat_is_verbatim(self, client, profile_fixture):
        r = _get(client, profile_fixture)
        assert ("Named interjections recorded in Hansard — anonymous "
                "interjections aren’t attributable, so these are lower "
                "bounds.") in r.text


class TestScopedAsk:
    def test_ask_form_scopes_to_this_member(self, client, profile_fixture):
        r = _get(client, profile_fixture)
        assert 'action="/ask"' in r.text
        assert f'value="{_KEY}"' in r.text or quote(_KEY) in r.text


class TestSpeechList:
    def test_pagination_shows_totals(self, client, profile_fixture):
        r = _get(client, profile_fixture)
        assert "4 speeches" in r.text

    def test_activity_filter_narrows_the_list(self, client, profile_fixture):
        """Asserted against the htmx partial, not the whole page: the header's
        "Speaks most on" and notable cards legitimately still name every
        section, so only the swapped fragment shows the filter took effect."""
        r = client.get(f"/members/{quote(profile_fixture)}",
                       params={"activity_type": "Petitions"},
                       headers={"HX-Request": "true"})
        assert r.status_code == 200
        assert "1 speech" in r.text
        assert "PETITIONS" in r.text
        assert "MEMBERS STATEMENTS" not in r.text

    def test_htmx_request_returns_only_the_speech_partial(
            self, client, profile_fixture):
        r = client.get(f"/members/{quote(profile_fixture)}",
                       headers={"HX-Request": "true"})
        assert r.status_code == 200
        assert "4 speeches" in r.text
        # No masthead / no header block: the filter swap must not re-render them.
        assert "vh-masthead" not in r.text
        assert "Interjects on" not in r.text

    def test_plain_url_fallback_renders_the_whole_page(
            self, client, profile_fixture):
        r = _get(client, profile_fixture, page=1)
        assert "vh-masthead" in r.text


class TestDebateCount:
    def test_debate_count_is_distinct_from_speech_count(
            self, client, profile_fixture):
        """Regression test for hansard-4yz: debate count equals speech count.
        A member with 4 speeches across 3 debates should show 3 debates, not 4."""
        r = _get(client, profile_fixture)
        assert "3 debates" in r.text
        assert "4 speeches" in r.text


class TestFirstSpeechCaveat:
    def test_caveat_iff_first_seen_is_the_window_start(
            self, client, profile_fixture):
        """When a member's first recorded speech is the first day of the corpus
        window, the record starting there is an artefact of the window, not the
        start of their service."""
        from web.app.corpus import corpus_stats
        start = corpus_stats()["coverage_start"]
        r = _get(client, profile_fixture)
        caveat = "record begins at the corpus window — earlier service not shown"
        if start == "2099-01-01":
            assert caveat in r.text
        else:
            assert caveat not in r.text


class TestNoOutcomeClaims:
    def test_profile_never_claims_a_bill_passed_or_was_defeated(
            self, client, profile_fixture):
        r = _get(client, profile_fixture)
        assert re.search(r"\b(passed|defeated|became law)\b", r.text,
                         re.I) is None


class TestMachineFormats:
    def test_md_on_members_route(self, client, profile_fixture):
        r = _get(client, profile_fixture, format="md")
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/markdown")
        # "This block:", not "Corpus: <n> speeches": the coverage line degrades
        # to "window unavailable" when corpus_stats has nothing to report, and
        # tests must not depend on how much corpus the DB under them holds.
        assert "This block:" in r.text
        assert "Source: https://hansard.realmindsai.com.au/members/" in r.text
        assert "Party record" in r.text
        assert "## Roles" in r.text
        assert "## Interactions" in r.text
        assert _ROLE in r.text

    def test_md_identical_through_the_old_speaker_url(
            self, client, profile_fixture):
        old = client.get(f"/speaker/{quote(profile_fixture)}",
                         params={"format": "md"})
        new = _get(client, profile_fixture, format="md")
        assert old.status_code == 200
        assert old.text == new.text

    def test_json_on_members_route(self, client, profile_fixture):
        r = _get(client, profile_fixture, format="json")
        assert r.status_code == 200
        body = r.json()
        assert body["results"]
        assert body["results"][0]["display_name"] == "Vera Councilonly"

    def test_unknown_member_md_is_out_of_coverage_not_empty(self, client):
        r = client.get("/members/nobody-xyzzy-99999", params={"format": "md"})
        assert r.status_code == 404
        assert "corpus" in r.text.lower()


class TestRedirect:
    def test_speaker_url_301s_to_members(self, client, profile_fixture):
        r = client.get(f"/speaker/{quote(profile_fixture)}",
                       follow_redirects=False)
        assert r.status_code == 301
        assert r.headers["location"] == f"/members/{quote(profile_fixture)}"

    def test_redirect_preserves_the_query_string(self, client, profile_fixture):
        r = client.get(f"/speaker/{quote(profile_fixture)}?format=md&page=2",
                       follow_redirects=False)
        assert r.status_code == 301
        assert r.headers["location"].endswith("?format=md&page=2")


class TestNotFound:
    def test_html_404_offers_suggestions_as_links(self, client,
                                                  profile_fixture):
        """A near-miss name 404s but offers the members it could have meant,
        as links — the old route raised a bare HTTPException."""
        r = client.get("/members/councilonly")
        assert r.status_code == 404
        assert f'href="/members/{quote(_KEY)}"' in r.text

    def test_html_404_for_a_name_with_no_candidates(self, client):
        r = client.get("/members/nobody-xyzzy-99999")
        assert r.status_code == 404
