"""Search and Ask must be distinguishable (hansard-3cs).

Two entry points with no statement anywhere of how they differ or when to reach
for each. The distinction that matters to a reader of a parliamentary record is
not "one is AI": it is that search returns the record and asserts nothing, while
ask synthesises and can be wrong. On a corpus whose whole value is verbatim
fidelity, that difference has to be on the page.
"""
import pytest


class TestSearchPage:
    def test_states_what_it_does(self, client):
        html = client.get("/search").text
        assert "vh-switch" in html

    def test_says_it_does_not_synthesise(self, client):
        """Search must not be mistaken for a thing that answers questions."""
        html = client.get("/search").text.lower()
        assert "does not" in html or "never" in html

    def test_points_at_ask_for_the_other_job(self, client):
        assert 'href="/ask' in client.get("/search").text

    def test_explains_the_matching_mode_in_plain_words(self, client):
        """hansard-b3c: 'semantic' describes our retrieval, not the reader's question."""
        html = client.get("/search").text
        assert "By meaning" in html and "Exact words" in html

    def test_the_active_mode_is_marked(self, client):
        html = client.get("/search?mode=exact").text
        assert "vh-mode__opt--on" in html

    def test_existing_mode_urls_still_work(self, client):
        for mode in ("semantic", "exact"):
            assert client.get(f"/search?mode={mode}").status_code == 200


class TestAskPage:
    def test_states_what_it_does(self, client):
        assert "vh-switch" in client.get("/ask").text

    def test_marks_its_output_as_generated(self, client):
        html = client.get("/ask").text.lower()
        assert "generated" in html

    def test_points_at_search_for_the_other_job(self, client):
        assert 'href="/search' in client.get("/ask").text

    def test_keeps_the_verbatim_caveat(self, client):
        """Regression guard on wording that predates this change."""
        html = client.get("/ask").text
        assert "verbatim Hansard" in html


class TestAnswerView:
    def test_a_cached_answer_is_labelled_generated(self, client, pg_conn):
        """The label has to travel with the answer, not just the empty page."""
        with pg_conn.cursor() as cur:
            cur.execute("SELECT question FROM ask_answers ORDER BY created_at DESC LIMIT 1")
            row = cur.fetchone()
        if row is None:
            pytest.skip("No cached answers to render")
        html = client.get(f"/ask?q={row[0]}").text
        assert "vh-generated" in html


def _bars(html):
    """Bar heights, as the chart's fingerprint for a given query."""
    import re
    return re.findall(r'<rect[^>]*height="(\d+)"', html)


class TestYearChart:
    """hansard-4ra. The chart sat in the results sidebar showing whole-corpus
    totals with no query predicate, so it was identical for every search while
    positioned where it read as "your results by year"."""

    def test_unqueried_chart_is_labelled_as_coverage(self, client):
        html = client.get("/search").text
        assert "Corpus by year" in html
        assert "Every speech in the corpus" in html

    def test_queried_chart_describes_the_query(self, client):
        html = client.get("/search?q=housing").text
        assert "Matches by year" in html
        assert "housing" in html

    def test_queried_chart_differs_from_the_corpus_chart(self, client):
        """The original bug: identical output whatever was searched."""
        assert _bars(client.get("/search").text) != \
            _bars(client.get("/search?q=ambulance").text)

    def test_two_different_queries_give_different_charts(self, client):
        assert _bars(client.get("/search?q=ambulance").text) != \
            _bars(client.get("/search?q=firearms").text)

    def test_chart_states_it_counts_exact_words_only(self, client):
        """Semantic similarity has no cutoff, so counting it would invent numbers."""
        assert "exact words" in client.get("/search?q=housing").text.lower()

    def test_bars_carry_readable_values(self, client):
        html = client.get("/search?q=housing").text
        assert "<title>" in html and "speeches</title>" in html

    def test_chart_has_an_accessible_label(self, client):
        assert 'role="img"' in client.get("/search").text

    def test_a_query_with_no_matches_says_so(self, client):
        html = client.get("/search?q=zzzqqqxxnomatchevereverever").text
        assert "No exact-word matches" in html

    def test_chart_is_swapped_out_of_band_by_htmx_search(self, client):
        """Otherwise it describes the previous query while new results sit beside it."""
        resp = client.post("/search", data={"q": "housing", "mode": "exact"})
        assert 'hx-swap-oob="true"' in resp.text
        assert "Matches by year" in resp.text


class TestHomePage:
    def test_home_distinguishes_the_two_entry_points(self, client):
        """Listing both flatly is what made them look interchangeable."""
        html = client.get("/").text
        assert 'href="/search"' in html and 'href="/ask"' in html
        assert "Ask a question" in html
