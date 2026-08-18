"""Bill page behaviour: chips, scoping and verification (aaq, ypk, bbx).

Three defects reported together, all of the same family — the page showed
controls or links whose behaviour did not match what they appeared to promise.
"""
import pytest


def _multi_day_bill(pg_conn):
    """A bill debated across several sitting days, so one-vs-many is visible."""
    from web.app.bills import BILL_TITLE_SQL, bill_slug

    with pg_conn.cursor() as cur:
        cur.execute(f"""
            SELECT section_header, count(DISTINCT date) AS days
            FROM speeches
            WHERE {BILL_TITLE_SQL} AND pdf_url IS NOT NULL
            GROUP BY section_header
            HAVING count(DISTINCT date) >= 3
            ORDER BY count(*) DESC
            LIMIT 1
        """)
        row = cur.fetchone()
    return (row[0], bill_slug(row[0]), row[1]) if row else (None, None, 0)


def _top_speaker(pg_conn, title):
    with pg_conn.cursor() as cur:
        cur.execute("""
            SELECT speaker_key, count(*) FROM speeches
            WHERE section_header = %s AND speaker_key IS NOT NULL
            GROUP BY 1 ORDER BY 2 DESC LIMIT 1
        """, [title])
        row = cur.fetchone()
    return (row[0], row[1]) if row else (None, 0)


class TestVerificationLinks:
    def test_a_multi_day_bill_offers_a_link_per_sitting_day(self, client, pg_conn):
        """`| first` gave one link for a bill spanning months (hansard-bbx)."""
        _, slug, days = _multi_day_bill(pg_conn)
        if not slug:
            pytest.skip("No multi-day bill with PDFs")
        html = client.get(f"/bills/{slug}").text
        assert html.count('class="vh-link" target="_blank"') >= days

    def test_verification_never_links_the_dead_session_url(self, client, pg_conn):
        """external_url 404s on every row; a citation built on it is worthless."""
        _, slug, _ = _multi_day_bill(pg_conn)
        if not slug:
            pytest.skip("No multi-day bill with PDFs")
        assert "isysquery" not in client.get(f"/bills/{slug}").text


class TestChamberChips:
    def test_chips_are_links_not_inert_spans(self, client, pg_conn):
        _, slug, _ = _multi_day_bill(pg_conn)
        if not slug:
            pytest.skip("No multi-day bill with PDFs")
        html = client.get(f"/bills/{slug}").text
        assert "vh-chip--filter" in html
        assert "aria-pressed" in html

    def test_selecting_a_chamber_narrows_the_page(self, client, pg_conn):
        title, slug, _ = _multi_day_bill(pg_conn)
        if not slug:
            pytest.skip("No multi-day bill with PDFs")
        with pg_conn.cursor() as cur:
            cur.execute("""
                SELECT nullif(trim(coalesce(house,'')),'') AS h, count(*)
                FROM speeches WHERE section_header = %s
                GROUP BY 1 HAVING nullif(trim(coalesce(house,'')),'') IS NOT NULL
                ORDER BY 2 DESC LIMIT 1
            """, [title])
            row = cur.fetchone()
        if not row:
            pytest.skip("Bill has no chamber recorded")
        house, _count = row
        html = client.get(f"/bills/{slug}?chamber={house}").text
        assert "Showing" in html and house in html

    def test_the_active_chip_is_marked_pressed(self, client, pg_conn):
        title, slug, _ = _multi_day_bill(pg_conn)
        if not slug:
            pytest.skip("No multi-day bill with PDFs")
        with pg_conn.cursor() as cur:
            cur.execute("""
                SELECT nullif(trim(coalesce(house,'')),'') FROM speeches
                WHERE section_header = %s
                  AND nullif(trim(coalesce(house,'')),'') IS NOT NULL
                LIMIT 1
            """, [title])
            row = cur.fetchone()
        if not row:
            pytest.skip("Bill has no chamber recorded")
        html = client.get(f"/bills/{slug}?chamber={row[0]}").text
        assert 'aria-pressed="true"' in html


class TestMemberScoping:
    def test_member_link_stays_on_the_bill(self, client, pg_conn):
        """hansard-ypk: the question was about this bill, not their whole record."""
        title, slug, _ = _multi_day_bill(pg_conn)
        if not slug:
            pytest.skip("No multi-day bill with PDFs")
        key, _ = _top_speaker(pg_conn, title)
        if not key:
            pytest.skip("No speakers on this bill")
        html = client.get(f"/bills/{slug}").text
        assert "?member=" in html

    def test_scoped_view_shows_only_that_members_contributions(self, client, pg_conn):
        title, slug, _ = _multi_day_bill(pg_conn)
        if not slug:
            pytest.skip("No multi-day bill with PDFs")
        key, count = _top_speaker(pg_conn, title)
        if not key:
            pytest.skip("No speakers on this bill")
        html = client.get(f"/bills/{slug}?member={key}").text
        assert "said on this bill" in html
        assert f"{count} contribution" in html

    def test_scoped_view_states_its_scope(self, client, pg_conn):
        title, slug, _ = _multi_day_bill(pg_conn)
        if not slug:
            pytest.skip("No multi-day bill with PDFs")
        key, _ = _top_speaker(pg_conn, title)
        if not key:
            pytest.skip("No speakers on this bill")
        html = client.get(f"/bills/{slug}?member={key}").text
        assert "Show everything" in html

    def test_whole_record_link_is_still_offered_and_labelled(self, client, pg_conn):
        """Their full profile is a different question, reachable and named as one."""
        title, slug, _ = _multi_day_bill(pg_conn)
        if not slug:
            pytest.skip("No multi-day bill with PDFs")
        html = client.get(f"/bills/{slug}").text
        assert "whole record" in html
        assert "/speaker/" in html

    def test_unknown_member_yields_an_empty_scope_not_the_whole_bill(self, client,
                                                                    pg_conn):
        _, slug, _ = _multi_day_bill(pg_conn)
        if not slug:
            pytest.skip("No multi-day bill with PDFs")
        html = client.get(f"/bills/{slug}?member=nobody+at+all").text
        assert "said on this bill" not in html

    def test_scoped_markdown_declares_the_member(self, client, pg_conn):
        """An AI must not read one member's words as the bill's whole debate."""
        title, slug, _ = _multi_day_bill(pg_conn)
        if not slug:
            pytest.skip("No multi-day bill with PDFs")
        key, _ = _top_speaker(pg_conn, title)
        if not key:
            pytest.skip("No speakers on this bill")
        body = client.get(f"/bills/{slug}?format=md&full=1&member={key}").text
        assert key in body
        assert "only" in body.split("\n## ", 1)[0]
