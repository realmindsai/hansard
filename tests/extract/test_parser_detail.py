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


# --- paragraph structure (hansard-klo) --------------------------------------
#
# The corpus was extracted with every paragraph break destroyed: 100,517 rows,
# zero newlines, the longest speech 322,876 characters unbroken. The cause was
# here — the source's real <p> elements were joined with a single space and then
# a blanket \s+ collapse removed any structure that survived.
#
# The fidelity rule these tests defend: paragraph breaks may be PRESERVED from
# the source, never INVENTED. This is a verbatim parliamentary record, so a test
# that lets us insert breaks at guessed sentence boundaries would be worse than
# the bug.

def test_paragraph_breaks_survive_extraction():
    """The fixture has 12 real <p> elements; the body must keep them apart."""
    html = (FIX / "detail_davis_council.html").read_text("utf-8")
    detail = parse_detail_page(html)
    assert detail.body_text.count("\n\n") == 11


def test_extraction_changes_whitespace_only():
    """Fidelity guard: no word may be added, dropped or reordered.

    Compares against the source's own paragraph text. If this ever fails, the
    parser is editing the record rather than formatting it.
    """
    from selectolax.parser import HTMLParser

    html = (FIX / "detail_davis_council.html").read_text("utf-8")
    node = HTMLParser(html).css("div.speech-content")[-1]
    for noisy in node.css("script, style, meta"):
        noisy.decompose()
    source_words = "".join(
        " ".join(p.text(separator=" ") for p in node.css("p")).split())

    body = parse_detail_page(html).body_text
    # The parser strips a leading "Search terms:" banner and nothing else, so
    # compare on the tail that both share.
    assert "".join(body.split())[-4000:] in source_words


def test_single_paragraph_speech_is_not_split():
    """One <p> in, one paragraph out — we never infer breaks from sentences."""
    html = """
    <html><body>
      <div class="speech-content">
        <p>Ms SYMES (Northern Victoria) (17:41): I lay on the table a statement.
        It runs to several sentences. None of them is a paragraph break.</p>
      </div>
    </body></html>
    """
    assert "\n" not in parse_detail_page(html).body_text


def test_internal_whitespace_runs_still_collapse():
    """Newlines and indentation inside one <p> are layout, not structure."""
    html = """
    <html><body>
      <div class="speech-content">
        <p>Ms SYMES (Northern Victoria) (17:41): I lay
             on   the

             table a statement.</p>
      </div>
    </body></html>
    """
    body = parse_detail_page(html).body_text
    assert "lay on the table a statement." in body
    assert "\n" not in body


def test_paragraphs_are_separated_by_exactly_one_blank_line():
    html = """
    <html><body>
      <div class="speech-content">
        <p>Ms SYMES (Northern Victoria) (17:41): First paragraph.</p>
        <p>Second paragraph.</p>
        <p>Third paragraph.</p>
      </div>
    </body></html>
    """
    # The attribution stays in body_text — display.strip_speech_preamble removes
    # it at render time, so the stored record keeps what Hansard wrote.
    body = parse_detail_page(html).body_text
    assert body == ("Ms SYMES (Northern Victoria) (17:41): First paragraph."
                    "\n\nSecond paragraph.\n\nThird paragraph.")


def test_empty_paragraphs_do_not_become_blank_gaps():
    """Hansard pages carry spacer <p> elements; they must not open holes."""
    html = """
    <html><body>
      <div class="speech-content">
        <p>Ms SYMES (Northern Victoria) (17:41): First paragraph.</p>
        <p>   </p>
        <p>&nbsp;</p>
        <p>Second paragraph.</p>
      </div>
    </body></html>
    """
    assert parse_detail_page(html).body_text == (
        "Ms SYMES (Northern Victoria) (17:41): First paragraph."
        "\n\nSecond paragraph.")
