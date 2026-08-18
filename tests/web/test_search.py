"""Tests for web.app.search hybrid search module."""

import pytest
from web.app.search import embed_query, hybrid_search


class TestEmbedQuery:
    def test_embed_query_returns_1024_floats(self, encoder_available):
        result = embed_query("housing")
        assert len(result) == 1024, f"Expected 1024 floats, got {len(result)}"
        assert all(isinstance(v, float) for v in result), "All values must be float"


class TestHybridSearch:
    def test_hybrid_search_returns_results(self, pg_conn, encoder_available):
        results = hybrid_search(pg_conn, "parliament")
        assert isinstance(results, list)
        assert len(results) <= 10
        for row in results:
            assert "chunk_text" in row
            assert "speech_id" in row
            assert "rrf_score" in row

    def test_hybrid_search_limit_respected(self, pg_conn, encoder_available):
        results = hybrid_search(pg_conn, "parliament", limit=3)
        assert len(results) <= 3

    def test_hybrid_search_speaker_key_filter(self, pg_conn, encoder_available):
        # Should not crash with a speaker_key filter; result count is unrestricted
        results = hybrid_search(pg_conn, "parliament", speaker_key="hon")
        assert isinstance(results, list)

    def test_hybrid_search_empty_query_doesnt_crash(self, pg_conn, encoder_available):
        result = hybrid_search(pg_conn, "xyzzy")
        assert isinstance(result, list)


class TestHybridSearchFilters:
    def test_chamber_assembly_filter(self, pg_conn, encoder_available):
        results = hybrid_search(pg_conn, "parliament", chamber=["assembly"])
        assert isinstance(results, list)
        # For results that have a page_header, it must contain 'assembly'
        results_with_header = [r for r in results if r.get("page_header")]
        if results_with_header:
            for r in results_with_header:
                assert "assembly" in r["page_header"].lower(), (
                    f"Expected assembly in page_header, got: {r['page_header']!r}"
                )

    def test_era_filter_returns_subset(self, pg_conn, encoder_available):
        all_results = hybrid_search(pg_conn, "parliament", limit=20)
        era_results = hybrid_search(pg_conn, "parliament", era=["andrews"], limit=20)
        assert len(era_results) <= len(all_results)

    def test_era_multi_select_uses_or(self, pg_conn, encoder_available):
        one = hybrid_search(pg_conn, "parliament", era=["andrews"], limit=20)
        two = hybrid_search(pg_conn, "parliament", era=["andrews", "bracks"], limit=20)
        assert len(two) >= len(one)

    def test_party_filter(self, pg_conn, encoder_available):
        results = hybrid_search(pg_conn, "housing", party=["ALP"])
        assert isinstance(results, list)

    def test_exact_mode_skips_embedding(self, pg_conn):
        # exact mode must not call embed_query — no encoder_available fixture
        results = hybrid_search(pg_conn, "housing", mode="exact")
        assert isinstance(results, list)

    def test_semantic_mode_uses_embedding(self, pg_conn, encoder_available):
        results = hybrid_search(pg_conn, "housing", mode="semantic")
        assert isinstance(results, list)

    def test_empty_filters_return_results(self, pg_conn, encoder_available):
        results = hybrid_search(pg_conn, "parliament", chamber=[], era=[], party=[])
        assert len(results) > 0

    def test_results_include_party(self, pg_conn, encoder_available):
        results = hybrid_search(pg_conn, "parliament", limit=5)
        for r in results:
            assert "party" in r  # key must exist (value may be None)


class TestYearChartSingleInstance:
    """The results partial appends the year chart as its htmx OOB payload;
    when that partial is included inline on the initial GET, the chart must
    be suppressed or the page carries two id="year-chart" divs — visibly
    duplicated, and the OOB swap then updates only the first (2026-08-19)."""

    def test_initial_search_page_has_exactly_one_chart(self, client):
        resp = client.get("/search")
        assert resp.status_code == 200
        assert resp.text.count('id="year-chart"') == 1
