"""Full-text copy targets for sitting days and bills (hansard-8no, hansard-ioc).

Both copy controls previously pointed at the *index* variant of their endpoint.
`/sittings/<date>?format=md` announces "sitting-day overview, N debates (no
speech text)" and returned ~10KB for a day carrying hundreds of speeches — so a
button labelled "Copy this sitting" handed over a table of contents. An AI given
that answers from headings without knowing anything is missing, which is worse
than an empty response.

These tests pin the two things that were wrong: the payload must contain speech
bodies, and the preamble must describe what is actually in the block. The index
variant stays reachable and keeps its honest disclaimer.
"""
import pytest


def _busiest_sitting_date(pg_conn):
    """A date with enough speeches that index-vs-full is unambiguous."""
    with pg_conn.cursor() as cur:
        cur.execute("""
            SELECT date FROM speeches
            WHERE text <> ''
            GROUP BY date
            HAVING count(*) > 50
            ORDER BY count(*) DESC
            LIMIT 1
        """)
        row = cur.fetchone()
    return row[0] if row else None


def _bill_with_most_speeches(pg_conn):
    from web.app.bills import BILL_TITLE_SQL, bill_slug

    with pg_conn.cursor() as cur:
        cur.execute(f"""
            SELECT section_header FROM speeches
            WHERE {BILL_TITLE_SQL} AND text <> ''
            GROUP BY section_header
            ORDER BY count(*) DESC
            LIMIT 1
        """)
        row = cur.fetchone()
    return (row[0], bill_slug(row[0])) if row else (None, None)


def _longest_speech_text(pg_conn, date):
    with pg_conn.cursor() as cur:
        cur.execute("""
            SELECT text FROM speeches
            WHERE date = %s AND text <> ''
            ORDER BY length(text) DESC LIMIT 1
        """, [date])
        row = cur.fetchone()
    return row[0] if row else None


class TestSittingFullText:
    def test_full_variant_contains_speech_bodies(self, client, pg_conn):
        """The whole point: copying a sitting must copy what was said."""
        date = _busiest_sitting_date(pg_conn)
        if not date:
            pytest.skip("No sitting day with enough speeches")
        body = client.get(f"/sittings/{date}?format=md&full=1").text
        longest = _longest_speech_text(pg_conn, date)
        # A distinctive interior slice, past any attribution preamble we strip.
        probe = longest[200:320]
        assert probe in body, "full=1 does not contain the day's speech text"

    def test_full_variant_is_much_larger_than_the_index(self, client, pg_conn):
        date = _busiest_sitting_date(pg_conn)
        if not date:
            pytest.skip("No sitting day with enough speeches")
        index = client.get(f"/sittings/{date}?format=md").text
        full = client.get(f"/sittings/{date}?format=md&full=1").text
        assert len(full) > len(index) * 5

    def test_full_variant_does_not_claim_to_omit_speech_text(self, client, pg_conn):
        """The preamble is what an AI trusts; it must not contradict the payload."""
        date = _busiest_sitting_date(pg_conn)
        if not date:
            pytest.skip("No sitting day with enough speeches")
        body = client.get(f"/sittings/{date}?format=md&full=1").text
        assert "no speech text" not in body.lower()

    def test_index_variant_still_declares_its_limits(self, client, pg_conn):
        """Regression guard: the index stays honest and stays reachable."""
        date = _busiest_sitting_date(pg_conn)
        if not date:
            pytest.skip("No sitting day with enough speeches")
        body = client.get(f"/sittings/{date}?format=md").text
        assert "no speech text" in body.lower()

    def test_full_variant_carries_coverage_envelope(self, client, pg_conn):
        date = _busiest_sitting_date(pg_conn)
        if not date:
            pytest.skip("No sitting day with enough speeches")
        body = client.get(f"/sittings/{date}?format=md&full=1").text
        assert "Corpus:" in body
        assert "does not make it true" in body

    def test_stated_contribution_count_matches_blocks_emitted(self, client, pg_conn):
        """A count in the preamble that overstates the payload is the original bug."""
        date = _busiest_sitting_date(pg_conn)
        if not date:
            pytest.skip("No sitting day with enough speeches")
        with pg_conn.cursor() as cur:
            cur.execute(
                "SELECT count(*) FROM speeches WHERE date = %s AND text <> ''", [date])
            expected = cur.fetchone()[0]
        body = client.get(f"/sittings/{date}?format=md&full=1").text
        assert str(expected) in body
        assert body.count("\n## ") == expected


class TestBillFullText:
    def test_full_variant_contains_speech_bodies(self, client, pg_conn):
        title, slug = _bill_with_most_speeches(pg_conn)
        if not slug:
            pytest.skip("No bills loaded")
        with pg_conn.cursor() as cur:
            cur.execute("""
                SELECT text FROM speeches
                WHERE section_header = %s AND text <> ''
                ORDER BY length(text) DESC LIMIT 1
            """, [title])
            longest = cur.fetchone()[0]
        body = client.get(f"/bills/{slug}?format=md&full=1").text
        assert longest[200:320] in body

    def test_full_variant_is_much_larger_than_the_summary(self, client, pg_conn):
        _, slug = _bill_with_most_speeches(pg_conn)
        if not slug:
            pytest.skip("No bills loaded")
        summary = client.get(f"/bills/{slug}?format=md").text
        full = client.get(f"/bills/{slug}?format=md&full=1").text
        assert len(full) > len(summary) * 5

    def test_full_variant_covers_every_contribution(self, client, pg_conn):
        """Stage ordering must not silently drop speeches outside STAGE_ORDER."""
        title, slug = _bill_with_most_speeches(pg_conn)
        if not slug:
            pytest.skip("No bills loaded")
        with pg_conn.cursor() as cur:
            cur.execute("""
                SELECT count(*) FROM speeches
                WHERE section_header = %s AND text <> ''
            """, [title])
            expected = cur.fetchone()[0]
        body = client.get(f"/bills/{slug}?format=md&full=1").text
        assert body.count("\n## ") == expected

    def test_full_variant_makes_no_passage_claim(self, client, pg_conn):
        """Same rule as the bill pages: absence of assent is not evidence of failure.

        Scoped to the envelope — the prose we generate — and NOT to the speech
        bodies. Members say "that bill was passed by this parliament" all the
        time; that is the record speaking, and editing it to satisfy a test
        would be the real violation. The rule constrains our claims, not theirs.
        """
        _, slug = _bill_with_most_speeches(pg_conn)
        if not slug:
            pytest.skip("No bills loaded")
        body = client.get(f"/bills/{slug}?format=md&full=1").text
        envelope = body.split("\n## ", 1)[0].lower()
        for claim in ("was passed", "was defeated", "did not pass", "failed to pass"):
            assert claim not in envelope
        assert "makes no claim" in envelope

    def test_full_variant_carries_the_bill_status_caveat(self, client, pg_conn):
        """The caveat has to travel with the debate, not just the summary."""
        _, slug = _bill_with_most_speeches(pg_conn)
        if not slug:
            pytest.skip("No bills loaded")
        body = client.get(f"/bills/{slug}?format=md&full=1").text
        assert "absence of a later stage is not evidence" in body


class TestCopyControlsTargetFullText:
    def test_sitting_copy_button_targets_full_variant(self, client, pg_conn):
        date = _busiest_sitting_date(pg_conn)
        if not date:
            pytest.skip("No sitting day with enough speeches")
        html = client.get(f"/sittings/{date}").text
        assert f'data-copy-url="/sittings/{date}?format=md&amp;full=1"' in html

    def test_bill_page_offers_a_full_debate_copy_control(self, client, pg_conn):
        """hansard-ioc: following a bill is the reason the page exists."""
        _, slug = _bill_with_most_speeches(pg_conn)
        if not slug:
            pytest.skip("No bills loaded")
        html = client.get(f"/bills/{slug}").text
        assert f'data-copy-url="/bills/{slug}?format=md&amp;full=1"' in html

    def test_bill_page_keeps_both_copy_controls_distinguishable(self, client, pg_conn):
        """Two buttons that read the same is how the sitting bug fooled people."""
        _, slug = _bill_with_most_speeches(pg_conn)
        if not slug:
            pytest.skip("No bills loaded")
        html = client.get(f"/bills/{slug}").text
        assert html.count("data-copy-url") >= 2
        assert "Copy all debate" in html


class TestParagraphRendering:
    """hansard-klo end to end: restored breaks must reach the page.

    Skips until the backfill has run, rather than asserting a state the DB may
    not be in yet. Pre-2020 speeches are excluded because their upstream HTML
    is a flat blob with no paragraph markup at all (0.3% of 2019 pages carry
    more than one <p>), so there is nothing there to restore.
    """

    def test_multi_paragraph_speech_renders_multiple_p_elements(self, client, pg_conn):
        with pg_conn.cursor() as cur:
            cur.execute("""
                SELECT filename, section_header FROM speeches
                WHERE text LIKE %s AND date >= '2020-01-01'
                ORDER BY length(text) DESC LIMIT 1
            """, ["%" + chr(10) + chr(10) + "%"])
            row = cur.fetchone()
        if row is None:
            pytest.skip("Paragraph backfill has not run against this database")
        filename, section = row
        html = client.get(f"/debate/{filename}/{section}").text
        assert html.count('class="vh-speaker-turn__text"') > 1

    def test_markdown_output_keeps_paragraph_breaks(self, client, pg_conn):
        with pg_conn.cursor() as cur:
            cur.execute("""
                SELECT id FROM speeches
                WHERE text LIKE %s AND date >= '2020-01-01'
                ORDER BY length(text) DESC LIMIT 1
            """, ["%" + chr(10) + chr(10) + "%"])
            row = cur.fetchone()
        if row is None:
            pytest.skip("Paragraph backfill has not run against this database")
        body = client.get(f"/speech/{row[0]}").text
        # Past the envelope, the speech body must still carry blank lines.
        assert "\n\n" in body.split("does not make it true", 1)[-1]
