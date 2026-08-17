"""Answer caching for /ask (hansard-rv9).

Revisiting an answered question — the back button, or following a shared link —
re-ran the whole pipeline: embed, retrieve, and a fresh paid LLM answer. The
answer could come back differently worded than the one just read, and the rate
limiter could reject the involuntary repeat and replace a good answer with an
error.
"""
import pytest

from web.app.ask_cache import (
    normalise_question,
    corpus_fingerprint_sql,
    render_answer_html,
)


class TestNormaliseQuestion:
    def test_case_and_whitespace_insensitive(self):
        assert normalise_question("  What About  Housing? ") == normalise_question("what about housing?")

    def test_collapses_internal_whitespace(self):
        assert normalise_question("housing\n\tcosts") == normalise_question("housing costs")

    def test_distinct_questions_stay_distinct(self):
        assert normalise_question("housing") != normalise_question("health")

    def test_trailing_punctuation_is_not_stripped(self):
        """"Is X true?" and "Is X true" are the same ask, but "X." vs "X" could
        be a deliberate exact-phrase difference. Only trim, do not rewrite."""
        assert normalise_question("housing?") != normalise_question("housing")

    def test_empty(self):
        assert normalise_question("") == ""
        assert normalise_question(None) == ""


class TestCorpusFingerprint:
    def test_sql_is_a_single_scalar_select(self):
        sql = corpus_fingerprint_sql()
        assert sql.strip().lower().startswith("select")
        # Must change when new speeches land, or a stale answer outlives its corpus.
        assert "speeches" in sql


class TestRenderAnswerHtml:
    def test_wraps_citation_markers_in_anchors(self):
        html = str(render_answer_html("Housing costs rose [1] sharply [2]."))
        assert 'href="#src-1"' in html
        assert 'href="#src-2"' in html

    def test_escapes_html_in_model_output(self):
        """The answer is model output over retrieved Hansard text, so it is
        untrusted. The streaming client assigned it straight to innerHTML."""
        html = str(render_answer_html('<img src=x onerror=alert(1)> [1]'))
        assert "<img" not in html
        assert "&lt;img" in html
        assert 'href="#src-1"' in html   # citations still work after escaping

    def test_escapes_script_tags(self):
        html = str(render_answer_html("<script>alert('x')</script>"))
        assert "<script>" not in html

    def test_preserves_paragraph_breaks(self):
        html = str(render_answer_html("First para.\n\nSecond para."))
        assert "<br" in html or "</p>" in html

    def test_plain_text_untouched_otherwise(self):
        html = str(render_answer_html("No citations here."))
        assert "No citations here." in html

    def test_blank(self):
        assert str(render_answer_html("")) == ""
        assert str(render_answer_html(None)) == ""

    def test_double_digit_citations(self):
        html = str(render_answer_html("As noted [12]."))
        assert 'href="#src-12"' in html
