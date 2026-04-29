"""Parser tests for speech detail pages."""
from pathlib import Path

from hansard.extract.parser import parse_detail_page

FIX = Path(__file__).parent / "fixtures"


def test_davis_council_full_speech_extracted():
    html = (FIX / "detail_davis_council.html").read_text("utf-8")
    detail = parse_detail_page(html)
    # The body should contain the speech text (>= 1000 chars for a full speech turn).
    assert len(detail.body_text) >= 1000, f"body too short: {len(detail.body_text)}"
    # Highlighted search-term markup must be stripped from body_text.
    assert "<a href" not in detail.body_text
    assert "<b style" not in detail.body_text
    # The recognisable opening phrase from this speech.
    assert "draw attention to the budget papers" in detail.body_text


def test_davis_speaker_prefix_parsed():
    html = (FIX / "detail_davis_council.html").read_text("utf-8")
    detail = parse_detail_page(html)
    assert detail.speaker_formal == "David DAVIS"
    assert detail.speaker_electorate == "Southern Metropolitan"
    assert detail.time_of_day == "17:17"


def test_strips_search_terms_banner_when_outside_p_tags():
    """The upstream Hansard search 'Search terms:' banner is a bare text node
    outside any tag — decompose() of <script>/<style>/<meta> leaves it behind.
    The parser must strip the leading "Search terms:" prefix so it never lands
    in body_text. About 13% of real api detail pages exhibit this shape.

    With the prefix stripped, the standard speaker-prefix regex now matches
    cleanly, recovering the speaker_formal / electorate / time_of_day fields
    that would otherwise be empty.
    """
    html = """
    <html><body>
      <div class="speech-content">
        Search terms:
        <script>document.write("...");</script>
        Ms SYMES (Northern Victoria) (17:41): I lay on the table a statement.
      </div>
    </body></html>
    """
    detail = parse_detail_page(html)
    assert "Search terms" not in detail.body_text
    assert detail.body_text.startswith("Ms SYMES")
    assert detail.speaker_formal == "Ms SYMES"
    assert detail.speaker_electorate == "Northern Victoria"
    assert detail.time_of_day == "17:41"


def test_optional_fields_default_empty_when_absent():
    """A speech without an obvious speaker prefix yields empty speaker_formal etc.,
    but body_text is still extracted."""
    minimal = """
    <html><body>
      <div class="speech-content">
        <a>Search term</a>
      </div>
      <div class="speech-content">
        Procedural text without a typical 'NAME (Electorate) (HH:MM):' opener.
        Just plain body.
      </div>
    </body></html>
    """
    detail = parse_detail_page(minimal)
    assert "Procedural text" in detail.body_text
    assert detail.speaker_formal == ""
    assert detail.speaker_electorate == ""
    assert detail.time_of_day == ""
