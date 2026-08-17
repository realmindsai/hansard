"""Copy-for-AI formatting changes (hansard-7pk).

Builds on the formatter shipped with hansard-a7e rather than adding a second
one. Three gaps this closes:

* Hansard embeds the attribution in the speech text, so every block repeated the
  member's name and full ministerial title under a heading that already named
  them.
* Search rows carry `chunk_text` (the matched passage), not the whole speech, so
  "full text" needs the complete text joined in and preferred when present.
* There was no way to format a single contribution.
"""
from web.app import aiformat

STATS = {
    "speech_count": 100517,
    "coverage_start": "2018-12-19",
    "coverage_end": "2026-08-14",
    "last_updated": "2026-08-18",
}

BODY = ("Rachel PAYNE (South-Eastern Metropolitan) (15:55): I move: That this "
        "house notes that cannabis law reform has broad public support.")

ROW = {
    "id": 525213,
    "display_name": "Rachel Payne",
    "party": "LC",
    "electorate": "South-Eastern Metropolitan",
    "date": "2026-08-12",
    "house": "Legislative Council",
    "section_header": "CANNABIS LAW REFORM",
    "text": BODY,
    "chunk_text": "cannabis law reform has broad public support.",
    "pdf_url": "https://hansard.parliament.vic.gov.au/x.pdf",
}


class TestPreambleStripping:
    def test_preamble_stripped_from_block_body(self):
        block = aiformat.speech_block(ROW, full=True)
        body = block.split("\n\n", 1)[1]
        assert "Rachel PAYNE (South-Eastern Metropolitan) (15:55):" not in body
        assert "I move: That this house notes" in body

    def test_heading_still_names_the_speaker(self):
        block = aiformat.speech_block(ROW, full=True)
        assert block.startswith("## Rachel Payne")
        assert "South-Eastern Metropolitan" in block.splitlines()[0]

    def test_body_without_a_preamble_is_untouched(self):
        row = dict(ROW, text="Housing costs have risen sharply across the state.")
        assert "Housing costs have risen sharply" in aiformat.speech_block(row)


class TestFullTextPreference:
    def test_full_prefers_full_text_over_chunk(self):
        row = dict(ROW, full_text="The complete speech, every word of it.")
        block = aiformat.speech_block(row, full=True)
        assert "The complete speech, every word of it." in block
        assert "cannabis law reform has broad public support." not in block

    def test_falls_back_to_chunk_when_no_full_text(self):
        """Search rows carry chunk_text only until the join lands."""
        row = {k: v for k, v in ROW.items() if k != "text"}
        block = aiformat.speech_block(row, full=True)
        assert "cannabis law reform has broad public support." in block

    def test_excerpt_mode_unchanged(self):
        block = aiformat.speech_block(ROW, full=False)
        assert "cannabis law reform has broad public support." in block
        assert "I move: That this house notes" not in block

    def test_blank_body_does_not_crash(self):
        row = dict(ROW, text="", chunk_text="", full_text="")
        assert aiformat.speech_block(row, full=True).startswith("## Rachel Payne")


class TestFormatSpeech:
    def test_format_speech_has_coverage_envelope(self):
        md = aiformat.format_speech(STATS, ROW)
        assert "Corpus: 100,517 speeches" in md
        assert "Nothing before that window is in this index." in md

    def test_format_speech_scope_says_full_text(self):
        md = aiformat.format_speech(STATS, ROW)
        assert "full text" in md.lower()

    def test_format_speech_includes_citation(self):
        md = aiformat.format_speech(STATS, ROW)
        assert "speech_id: 525213" in md
        assert "Official PDF" in md

    def test_format_speech_carries_the_verbatim_caveat(self):
        assert "does not make it true" in aiformat.format_speech(STATS, ROW)


class TestScopeHonesty:
    """"all N" must mean the matches were exhausted, not that we hit the limit."""

    def test_says_all_when_matches_were_exhausted(self):
        from web.app.routers.search import search_scope
        assert search_scope(n=37, limit=500, full=True) == "all 37 matching speeches, full text"

    def test_says_top_when_the_limit_was_reached(self):
        from web.app.routers.search import search_scope
        scope = search_scope(n=500, limit=500, full=True)
        assert scope.startswith("top 500")
        assert "all 500" not in scope

    def test_excerpt_wording_unchanged(self):
        from web.app.routers.search import search_scope
        assert search_scope(n=20, limit=20, full=False) == "top 20 matching excerpts"

    def test_full_wording_says_speeches_not_excerpts(self):
        from web.app.routers.search import search_scope
        assert "speeches" in search_scope(n=5, limit=500, full=True)
        assert "excerpt" not in search_scope(n=5, limit=500, full=True)
