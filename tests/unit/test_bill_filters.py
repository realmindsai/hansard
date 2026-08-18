"""Bill page filtering and verification links (hansard-aaq, hansard-bbx).

Two defects these cover:

- The chamber chips were decoration that looked interactive. They are now
  filters, so appearance matches behaviour (hansard-aaq).
- "Verify against the official record" took `| first` over every stage's PDFs,
  so a bill debated across many sitting days offered one link, pointing at
  whichever day sorted first. Verifying the third reading sent you to the first
  reading's PDF (hansard-bbx).
"""
import pytest

from web.app.bills import build_bill, filter_bill_by_house, filter_bill_by_speaker


def _rows():
    """Two chambers, three stages, four sitting days — each with its own PDF."""
    return [
        {"activity_type": "Second reading", "date": "2026-03-02",
         "house": "Legislative Assembly", "contributions": 12, "speakers": 5,
         "filename": "2026-03-02_10", "pdf_url": "https://x/assembly-0302.pdf"},
        {"activity_type": "Second reading", "date": "2026-03-09",
         "house": "Legislative Assembly", "contributions": 8, "speakers": 4,
         "filename": "2026-03-09_22", "pdf_url": "https://x/assembly-0309.pdf"},
        {"activity_type": "Third reading", "date": "2026-04-01",
         "house": "Legislative Council", "contributions": 6, "speakers": 3,
         "filename": "2026-04-01_31", "pdf_url": "https://x/council-0401.pdf"},
        {"activity_type": "Questions without notice", "date": "2026-04-15",
         "house": "Legislative Council", "contributions": 2, "speakers": 2,
         "filename": "2026-04-15_07", "pdf_url": "https://x/council-0415.pdf"},
    ]


@pytest.fixture
def bill():
    return build_bill("EXAMPLE AMENDMENT BILL 2026", _rows())


class TestPerDayVerification:
    def test_every_day_keeps_its_own_pdf(self, bill):
        """The data was always there; only the template collapsed it."""
        days = [d for s in bill["stages"] for d in s["days"]]
        assert {d["pdf_url"] for d in days} == {
            "https://x/assembly-0302.pdf",
            "https://x/assembly-0309.pdf",
            "https://x/council-0401.pdf",
        }

    def test_other_business_days_keep_their_pdf_too(self, bill):
        days = [d for s in bill["other_business"] for d in s["days"]]
        assert days[0]["pdf_url"] == "https://x/council-0415.pdf"


class TestHouseIsCarriedPerDay:
    def test_each_day_records_its_chamber(self, bill):
        """Needed for the chamber filter; houses was only aggregated before."""
        days = [d for s in bill["stages"] for d in s["days"]]
        assert {d["house"] for d in days} == {
            "Legislative Assembly", "Legislative Council"}


class TestFilterByHouse:
    def test_keeps_only_stages_sitting_in_that_chamber(self, bill):
        filtered = filter_bill_by_house(bill, "Legislative Assembly")
        assert [s["stage"] for s in filtered["stages"]] == ["Second reading"]

    def test_drops_days_from_the_other_chamber(self, bill):
        filtered = filter_bill_by_house(bill, "Legislative Council")
        days = [d for s in filtered["stages"] for d in s["days"]]
        assert all(d["house"] == "Legislative Council" for d in days)

    def test_filters_other_business_as_well(self, bill):
        filtered = filter_bill_by_house(bill, "Legislative Assembly")
        assert filtered["other_business"] == []

    def test_recomputes_contributions_for_the_filtered_view(self, bill):
        """A count that still reports the whole bill would be the 5689/5689 bug again."""
        filtered = filter_bill_by_house(bill, "Legislative Assembly")
        assert filtered["contributions"] == 20

    def test_records_the_active_filter_for_the_page_to_state(self, bill):
        filtered = filter_bill_by_house(bill, "Legislative Council")
        assert filtered["active_house"] == "Legislative Council"

    def test_unknown_chamber_yields_no_stages_rather_than_everything(self, bill):
        """Silently ignoring a filter is how a page lies about what it shows."""
        filtered = filter_bill_by_house(bill, "Legislative Nowhere")
        assert filtered["stages"] == []

    def test_no_filter_returns_the_bill_untouched(self, bill):
        assert filter_bill_by_house(bill, None) is bill

    def test_original_bill_is_not_mutated(self, bill):
        filter_bill_by_house(bill, "Legislative Assembly")
        assert len(bill["stages"]) == 2


class TestFilterBySpeaker:
    def test_narrows_the_speaker_list_to_one_member(self, bill):
        bill["speakers"] = [
            {"name": "Jaclyn Symes", "speaker_key": "jaclyn symes",
             "party": "ALP", "contributions": 9},
            {"name": "David Davis", "speaker_key": "david davis",
             "party": "LIB", "contributions": 4},
        ]
        filtered = filter_bill_by_speaker(bill, "david davis")
        assert [s["speaker_key"] for s in filtered["speakers"]] == ["david davis"]

    def test_records_the_active_member(self, bill):
        bill["speakers"] = [{"name": "David Davis", "speaker_key": "david davis",
                             "party": "LIB", "contributions": 4}]
        filtered = filter_bill_by_speaker(bill, "david davis")
        assert filtered["active_speaker"]["name"] == "David Davis"

    def test_unknown_member_is_reported_not_silently_dropped(self, bill):
        bill["speakers"] = [{"name": "David Davis", "speaker_key": "david davis",
                             "party": "LIB", "contributions": 4}]
        filtered = filter_bill_by_speaker(bill, "nobody at all")
        assert filtered["active_speaker"] is None

    def test_no_filter_returns_the_bill_untouched(self, bill):
        assert filter_bill_by_speaker(bill, None) is bill
