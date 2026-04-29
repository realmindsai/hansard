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

    def test_hybrid_search_speaker_filter(self, pg_conn, encoder_available):
        # Should not crash with a speaker filter; result count is unrestricted
        results = hybrid_search(pg_conn, "parliament", speaker="Hon")
        assert isinstance(results, list)

    def test_hybrid_search_empty_query_doesnt_crash(self, pg_conn, encoder_available):
        result = hybrid_search(pg_conn, "xyzzy")
        assert isinstance(result, list)
