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
