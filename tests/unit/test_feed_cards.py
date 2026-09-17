"""Feed cards: one card per debate, substantive quotes (hansard-5q4, hansard-eh7).

The homepage showed the same speaker/bill/date twice — once as a hero card with a
quote, once as a bare repeat with no snippet — because the feed iterated speeches
and one debate holds several speeches by the same member.
"""
from web.app.feed import build_debate_cards


def sp(speaker, section, text, date="2026-04-02", filename="2026-04-02_LA.pdf",
       summary=None, quote=None, party="ALP", electorate="Somewhere",
       page_header="LEGISLATIVE ASSEMBLY", pdf_url="https://example/x.pdf",
       speaker_key=None, page_no=1):
    return {
        "speaker": speaker, "speaker_key": speaker_key or speaker.lower(),
        "section_header": section, "text": text, "date": date,
        "filename": filename, "summary": summary, "representative_quote": quote,
        "party": party, "electorate": electorate, "page_header": page_header,
        "pdf_url": pdf_url, "page_no": page_no, "debate_title": section,
    }


PROCEDURAL = ("I lay on the table a statement of compatibility with the "
              "Charter of Human Rights and Responsibilities.")
SUBSTANTIVE = ("Housing costs across this state have risen by more than 40 per cent "
               "in five years, and supply has not kept pace with demand.")


class TestOneCardPerDebate:
    def test_repeated_speaker_in_one_debate_yields_a_single_card(self):
        rows = [
            sp("Colin Brooks", "BUILDING AND PLUMBING BILL 2026", PROCEDURAL),
            sp("Colin Brooks", "BUILDING AND PLUMBING BILL 2026", SUBSTANTIVE),
        ]
        cards = build_debate_cards(rows)
        assert len(cards) == 1

    def test_card_reports_contribution_and_speaker_counts(self):
        rows = [
            sp("Colin Brooks", "BILL A", SUBSTANTIVE),
            sp("Colin Brooks", "BILL A", SUBSTANTIVE),
            sp("Bev McArthur", "BILL A", SUBSTANTIVE),
        ]
        card = build_debate_cards(rows)[0]
        assert card["contributions"] == 3
        assert card["speaker_count"] == 2

    def test_distinct_debates_stay_separate(self):
        rows = [sp("A Member", "BILL A", SUBSTANTIVE),
                sp("B Member", "BILL B", SUBSTANTIVE)]
        assert len(build_debate_cards(rows)) == 2

    def test_same_section_groups_despite_differing_filenames(self):
        """speeches.filename is per-speech ("2026-07-29_259"), so two
        contributions to ONE debate always carry different filenames. Keying on
        filename gave every speech its own card and made every card read
        "1 contribution".
        """
        rows = [sp("A Member", "QUESTIONS", SUBSTANTIVE, filename="2026-07-29_12"),
                sp("B Member", "QUESTIONS", SUBSTANTIVE, filename="2026-07-29_84")]
        cards = build_debate_cards(rows)
        assert len(cards) == 1
        assert cards[0]["contributions"] == 2
        assert cards[0]["speaker_count"] == 2

    def test_same_section_on_a_different_sitting_day_is_a_different_debate(self):
        rows = [sp("A Member", "QUESTIONS", SUBSTANTIVE, date="2026-07-29"),
                sp("B Member", "QUESTIONS", SUBSTANTIVE, date="2026-07-30")]
        assert len(build_debate_cards(rows)) == 2

    def test_every_card_has_a_quote(self):
        rows = [sp("A Member", "BILL A", SUBSTANTIVE),
                sp("B Member", "BILL B", SUBSTANTIVE)]
        for card in build_debate_cards(rows):
            assert card["quote"]

    def test_speaker_counts_use_canonical_key_not_raw_spelling(self):
        rows = [
            sp("Michael O'Brien", "BILL A", SUBSTANTIVE, speaker_key="michael o'brien"),
            sp("Michael O’Brien", "BILL A", SUBSTANTIVE, speaker_key="michael o'brien"),
        ]
        assert build_debate_cards(rows)[0]["speaker_count"] == 1


class TestQuoteSelection:
    def test_prefers_substantive_over_procedural(self):
        rows = [sp("Colin Brooks", "BILL A", PROCEDURAL),
                sp("Colin Brooks", "BILL A", SUBSTANTIVE)]
        assert "Housing costs" in build_debate_cards(rows)[0]["quote"]

    def test_prefers_curated_representative_quote_when_substantive(self):
        rows = [sp("A Member", "BILL A", SUBSTANTIVE, quote="The bill fails renters outright.")]
        assert build_debate_cards(rows)[0]["quote"] == "The bill fails renters outright."

    def test_ignores_curated_quote_when_it_is_boilerplate(self):
        rows = [sp("A Member", "BILL A", SUBSTANTIVE, quote=PROCEDURAL)]
        assert "Housing costs" in build_debate_cards(rows)[0]["quote"]

    def test_falls_back_to_procedural_only_when_nothing_else_exists(self):
        rows = [sp("A Member", "BILL A", PROCEDURAL)]
        card = build_debate_cards(rows)[0]
        assert card["quote"]  # never empty


class TestCardTitleAndOrdering:
    def test_title_appears_once_and_is_cased(self):
        rows = [sp("A Member", "BUILDING AND PLUMBING ADMINISTRATION BILL 2026", SUBSTANTIVE)]
        card = build_debate_cards(rows)[0]
        assert card["title"] == "Building and Plumbing Administration Bill 2026"

    def test_busiest_debate_comes_first(self):
        rows = ([sp("A Member", "QUIET BILL", SUBSTANTIVE)]
                + [sp(f"M{i}", "BUSY BILL", SUBSTANTIVE) for i in range(5)])
        cards = build_debate_cards(rows)
        assert cards[0]["title"] == "Busy Bill"

    def test_lead_speaker_is_the_biggest_contributor(self):
        rows = [sp("Minor Voice", "BILL A", SUBSTANTIVE),
                sp("Main Voice", "BILL A", SUBSTANTIVE),
                sp("Main Voice", "BILL A", SUBSTANTIVE)]
        assert build_debate_cards(rows)[0]["lead_speaker"] == "Main Voice"

    def test_chamber_derived_from_page_header(self):
        rows = [sp("A Member", "BILL A", SUBSTANTIVE, page_header="LEGISLATIVE COUNCIL")]
        assert build_debate_cards(rows)[0]["chamber"] == "Legislative Council"

    def test_limit_respected(self):
        rows = [sp(f"M{i}", f"BILL {i}", SUBSTANTIVE) for i in range(10)]
        assert len(build_debate_cards(rows, limit=3)) == 3

    def test_carries_provenance_link(self):
        rows = [sp("A Member", "BILL A", SUBSTANTIVE, pdf_url="https://p.vic/x.pdf")]
        assert build_debate_cards(rows)[0]["pdf_url"] == "https://p.vic/x.pdf"

    def test_empty_input(self):
        assert build_debate_cards([]) == []


class TestChamberSource:
    """speeches.page_header is NULL for all 100k+ rows and always has been; the
    populated column is `house`. Deriving the chamber from page_header therefore
    labelled every debate 'Legislative Assembly' (the else branch).
    """

    def test_uses_house_when_present(self):
        rows = [dict(sp("A Member", "BILL A", SUBSTANTIVE, page_header=None),
                     house="Legislative Council")]
        assert build_debate_cards(rows)[0]["chamber"] == "Legislative Council"

    def test_house_assembly(self):
        rows = [dict(sp("A Member", "BILL A", SUBSTANTIVE, page_header=None),
                     house="Legislative Assembly")]
        assert build_debate_cards(rows)[0]["chamber"] == "Legislative Assembly"

    def test_falls_back_to_page_header_when_house_missing(self):
        rows = [dict(sp("A Member", "BILL A", SUBSTANTIVE,
                        page_header="LEGISLATIVE COUNCIL"), house=None)]
        assert build_debate_cards(rows)[0]["chamber"] == "Legislative Council"

    def test_unknown_chamber_is_not_silently_called_assembly(self):
        rows = [dict(sp("A Member", "BILL A", SUBSTANTIVE, page_header=None), house=None)]
        assert build_debate_cards(rows)[0]["chamber"] is None


class TestQuoteAttribution:
    """A quote's byline must be the person who said it (2026-08-19 front-page
    bug: the busiest contributor was an ALP minister, the chosen quote a
    Liberal's — the card put her words under his name)."""

    def test_byline_follows_the_quote_when_lead_has_no_usable_quote(self):
        rows = [
            sp("Enver Erdogan", "RACING BILL 2026", PROCEDURAL, party="ALP"),
            sp("Enver Erdogan", "RACING BILL 2026", PROCEDURAL, party="ALP"),
            sp("Enver Erdogan", "RACING BILL 2026", PROCEDURAL, party="ALP"),
            sp("Bev McArthur", "RACING BILL 2026", SUBSTANTIVE, party="LIB",
               electorate="Western Victoria",
               quote="I am a Liberal, so the word 'company' holds no terrors for me."),
        ]
        card = build_debate_cards(rows)[0]
        assert "no terrors" in card["quote"]
        assert card["lead_speaker"] == "Enver Erdogan"
        assert card["quote_speaker"] == "Bev McArthur"
        assert card["quote_party"] == "LIB"
        assert card["quote_electorate"] == "Western Victoria"

        # assert card["party"] == "LIB"
        # assert card["electorate"] == "Western Victoria"
        # Debate-level counts are unchanged by the byline switch.
        assert card["contributions"] == 4
        assert card["speaker_count"] == 2

    def test_lead_speakers_own_quote_is_preferred(self):
        rows = [
            sp("Enver Erdogan", "RACING BILL 2026", SUBSTANTIVE, party="ALP",
               quote="This bill modernises the governance of racing entities."),
            sp("Enver Erdogan", "RACING BILL 2026", PROCEDURAL, party="ALP"),
            sp("Bev McArthur", "RACING BILL 2026", SUBSTANTIVE, party="LIB",
               quote="I am a Liberal, so the word 'company' holds no terrors for me."),
        ]
        card = build_debate_cards(rows)[0]
        assert card["lead_speaker"] == "Enver Erdogan"
        assert card["party"] == "ALP"
        assert "modernises" in card["quote"]

    def test_all_procedural_fallback_still_attributes_correctly(self):
        rows = [
            sp("Enver Erdogan", "RACING BILL 2026", PROCEDURAL, party="ALP"),
            sp("Enver Erdogan", "RACING BILL 2026", PROCEDURAL, party="ALP"),
        ]
        card = build_debate_cards(rows)[0]
        assert card["lead_speaker"] == "Enver Erdogan"
        assert card["quote"]  # never quote-less
