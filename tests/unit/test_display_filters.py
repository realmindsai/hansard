"""Display filters: human dates (hansard-r2g) and bill-title casing (hansard-eh7)."""
import pytest

from web.app.display import human_date, sentence_case_title, is_procedural


class TestHumanDate:
    def test_renders_iso_as_prose(self):
        assert human_date("2026-04-02") == "2 April 2026"

    def test_no_leading_zero_on_day(self):
        assert human_date("2026-04-09") == "9 April 2026"

    def test_accepts_date_objects(self):
        from datetime import date
        assert human_date(date(2026, 12, 25)) == "25 December 2026"

    def test_passes_through_unparseable_untouched(self):
        # speeches.date is TEXT, so bad values exist; never crash a page over one.
        assert human_date("not a date") == "not a date"

    def test_blank_and_none(self):
        assert human_date("") == ""
        assert human_date(None) == ""

    def test_ignores_time_component(self):
        assert human_date("2026-04-02T14:30:00+10:00") == "2 April 2026"


class TestSentenceCaseTitle:
    def test_lowers_shouty_bill_title(self):
        assert sentence_case_title("BUILDING AND PLUMBING ADMINISTRATION AND ENFORCEMENT BILL 2026") == \
            "Building and Plumbing Administration and Enforcement Bill 2026"

    def test_keeps_small_words_lower_but_not_first(self):
        assert sentence_case_title("THE ROLE OF THE STATE") == "The Role of the State"

    def test_preserves_known_acronyms(self):
        assert sentence_case_title("REPORT ON VCAT AND TAFE FUNDING") == \
            "Report on VCAT and TAFE Funding"
        assert sentence_case_title("GST DISTRIBUTION") == "GST Distribution"
        assert sentence_case_title("COVID-19 RESPONSE") == "COVID-19 Response"

    def test_preserves_worksafe_camelcase(self):
        assert sentence_case_title("WORKSAFE VICTORIA") == "WorkSafe Victoria"

    def test_leaves_already_cased_text_alone(self):
        # Only all-caps input is reformatted; mixed case is assumed intentional.
        assert sentence_case_title("Building and Plumbing Bill 2026") == \
            "Building and Plumbing Bill 2026"

    def test_year_untouched(self):
        assert sentence_case_title("APPROPRIATION (2026-2027) BILL") == \
            "Appropriation (2026-2027) Bill"

    def test_blank_and_none(self):
        assert sentence_case_title("") == ""
        assert sentence_case_title(None) == ""


class TestIsProcedural:
    @pytest.mark.parametrize("text", [
        "I move that the bill be now read a second time.",
        "I lay on the table a statement of compatibility with the Charter of Human Rights and Responsibilities.",
        "Ordered that second-reading speech be incorporated into Hansard.",
        "That the bill be now read a first time.",
        "I present a statement of compatibility.",
    ])
    def test_flags_boilerplate(self, text):
        assert is_procedural(text) is True

    @pytest.mark.parametrize("text", [
        "Housing costs in this state have risen by 40 per cent over five years, "
        "and the government has failed to act on supply.",
        "The Victorian Institute of Forensic Medicine studied 5000 injured drivers "
        "and found THC nearly doubles crash risk.",
    ])
    def test_keeps_substantive_content(self, text):
        assert is_procedural(text) is False

    def test_blank_counts_as_procedural_so_it_is_never_chosen(self):
        assert is_procedural("") is True
        assert is_procedural(None) is True


class TestStripSpeechPreamble:
    """Hansard embeds the attribution in the text itself, so a naive pull quote
    opens with the member's name and full ministerial title instead of substance.
    """

    def test_strips_name_electorate_roles_and_timestamp(self):
        from web.app.display import strip_speech_preamble
        text = ("Anthony CARBINES (Ivanhoe – Leader of the House, Minister for Police, "
                "Minister for Community Safety) (09:39): Just very briefly, I acknowledge "
                "that the government has worked with my community.")
        assert strip_speech_preamble(text).startswith("Just very briefly, I acknowledge")

    def test_strips_simple_name_and_electorate(self):
        from web.app.display import strip_speech_preamble
        text = "Brad ROWSWELL (Sandringham) (09:39): The bill fails to address supply."
        assert strip_speech_preamble(text) == "The bill fails to address supply."

    def test_strips_adjournment_reference_number(self):
        from web.app.display import strip_speech_preamble
        text = "Matt FREGON (Ashwood) (17:10): (1720) My adjournment matter is for the Minister."
        assert strip_speech_preamble(text) == "My adjournment matter is for the Minister."

    def test_leaves_text_without_a_preamble_alone(self):
        from web.app.display import strip_speech_preamble
        text = "Housing costs have risen by 40 per cent in five years."
        assert strip_speech_preamble(text) == text

    def test_does_not_strip_a_mid_sentence_colon(self):
        from web.app.display import strip_speech_preamble
        text = "The report says this: costs have risen sharply across the state."
        assert strip_speech_preamble(text) == text

    def test_blank_safe(self):
        from web.app.display import strip_speech_preamble
        assert strip_speech_preamble("") == ""
        assert strip_speech_preamble(None) == ""

    def test_quote_selection_applies_the_strip(self):
        """The feed must not show attribution as the quote."""
        from web.app.feed import build_debate_cards
        rows = [{
            "speaker": "Brad Rowswell", "speaker_key": "brad rowswell",
            "section_header": "SOME BILL 2026", "debate_title": "SOME BILL 2026",
            "text": ("Brad ROWSWELL (Sandringham) (09:39): This bill does not address "
                     "the supply shortfall that drives rents up across the state."),
            "date": "2026-06-18", "filename": "f.pdf", "summary": None,
            "representative_quote": None, "party": "LIB", "electorate": "Sandringham",
            "page_header": "LEGISLATIVE ASSEMBLY", "pdf_url": None, "page_no": 1,
        }]
        card = build_debate_cards(rows)[0]
        assert card["quote"].startswith("This bill does not address")


class TestDebateKey:
    """speeches.filename is per-SPEECH (`YYYY-MM-DD_<position>`), not per sitting
    file, so it can never identify a debate. A debate is (date, section_header).
    """

    def test_extracts_date_from_per_speech_filename(self):
        from web.app.display import date_from_filename
        assert date_from_filename("2026-07-29_259") == "2026-07-29"
        assert date_from_filename("2026-03-20_419") == "2026-03-20"

    def test_handles_legacy_pdf_style_filename(self):
        from web.app.display import date_from_filename
        assert date_from_filename("2026-08-14_Legislative_Council_Proof.pdf") == "2026-08-14"

    def test_returns_none_when_no_leading_date(self):
        from web.app.display import date_from_filename
        assert date_from_filename("something_else") is None
        assert date_from_filename("") is None
        assert date_from_filename(None) is None


class TestAssetVersion:
    """Stale-CSS guard (found when a homepage redesign rendered unstyled).

    style.css was appended to repeatedly while base.html kept requesting
    ?v=2, so browsers served a cached stylesheet from before the changes.
    The version must follow the file's contents.
    """

    def test_version_is_derived_from_file_contents(self, tmp_path):
        from web.app.assets import asset_version
        f = tmp_path / "style.css"
        f.write_text("a{}")
        first = asset_version(f)
        f.write_text("a{} b{}")
        assert asset_version(f) != first

    def test_same_contents_give_the_same_version(self, tmp_path):
        from web.app.assets import asset_version
        f = tmp_path / "style.css"
        f.write_text("a{}")
        assert asset_version(f) == asset_version(f)

    def test_version_is_short_and_url_safe(self, tmp_path):
        from web.app.assets import asset_version
        f = tmp_path / "style.css"
        f.write_text("a{}")
        v = asset_version(f)
        assert 6 <= len(v) <= 12
        assert v.isalnum()

    def test_missing_file_does_not_crash_the_page(self, tmp_path):
        from web.app.assets import asset_version
        assert asset_version(tmp_path / "nope.css")


# --- paragraph rendering (hansard-klo) --------------------------------------

class TestParagraphs:
    """Split restored speech text for rendering, without inventing structure.

    The corpus is being backfilled with the paragraph breaks the source HTML
    always had. This filter turns them into markup. Its one hard rule: it
    splits only where a break exists. Guessing breaks from sentence endings
    would fabricate structure in a verbatim record.
    """

    def test_splits_on_blank_lines(self):
        from web.app.display import paragraphs
        assert paragraphs("One.\n\nTwo.\n\nThree.") == ["One.", "Two.", "Three."]

    def test_single_paragraph_stays_whole(self):
        from web.app.display import paragraphs
        text = "One sentence. Then another. And a third."
        assert paragraphs(text) == [text]

    def test_never_splits_on_sentence_boundaries(self):
        """The bug this guards: reflowing a verbatim record into invented paras."""
        from web.app.display import paragraphs
        assert len(paragraphs("A. B. C. D. E. F.")) == 1

    def test_no_text_is_added_or_lost(self):
        from web.app.display import paragraphs
        text = "First para here.\n\nSecond para here.\n\nThird."
        assert "".join("".join(p.split()) for p in paragraphs(text)) == \
            "".join(text.split())

    def test_runs_of_blank_lines_do_not_create_empty_paragraphs(self):
        from web.app.display import paragraphs
        assert paragraphs("One.\n\n\n\nTwo.") == ["One.", "Two."]

    def test_empty_and_none_yield_nothing(self):
        from web.app.display import paragraphs
        assert paragraphs("") == []
        assert paragraphs(None) == []

    def test_legacy_unbroken_text_yields_one_paragraph(self):
        """Pre-backfill rows have no newlines; they must still render."""
        from web.app.display import paragraphs
        assert paragraphs("A very long unbroken speech " * 50) != []
