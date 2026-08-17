"""Bills index (hansard-gx0). Spec: docs/superpowers/specs/2026-08-18-bills-index-design.md

Two things this must get right, both established from the data:

* Bill identity needs NO canonicalisation. The full title IS the identity —
  stripping the parenthetical (as originally proposed) merges five different
  JUSTICE LEGISLATION AMENDMENT bills into one.
* Status must never be asserted. Royal assent is recorded for 157 of 568 bills
  while 392 reached third reading, so absence of assent is not evidence of
  failure.
"""
import pytest

from web.app.bills import (
    is_bill_title,
    bill_slug,
    order_stages,
    build_bill,
    STAGE_ORDER,
)


class TestIsBillTitle:
    @pytest.mark.parametrize("title", [
        "HEALTH LEGISLATION AMENDMENT (INFORMATION SHARING) BILL 2023",
        "CLADDING SAFETY VICTORIA BILL 2020",
        "APPROPRIATION (2020–2021) BILL 2020",
        "JUSTICE LEGISLATION AMENDMENT (MISCELLANEOUS) BILL 2025",
    ])
    def test_accepts_real_bills(self, title):
        assert is_bill_title(title) is True

    @pytest.mark.parametrize("title", [
        # Tributes and condolence motions for people named Bill. The looser
        # "contains BILL" test matched all of these.
        "BILL CHANDLER",
        "BILL GREENFIELD",
        "BROTHER BILL FIRMAN",
        "WILLIAM ‘BILL’ CHURCH, OAM",
        "BILL HEALY, AM",
        "DOUG SARAH, BILL MCGREGOR AND EWAN JONES",
        # Not a specific bill.
        "BILL BRIEFINGS",
        "FIRE SERVICES BILL",
        # Bill-like business, but not a bill.
        "BUDGET PAPERS 2026–27",
        # Ordinary topics.
        "COVID-19",
        "HOUSING",
        "NORTHERN VICTORIA REGION",
    ])
    def test_rejects_non_bills(self, title):
        assert is_bill_title(title) is False

    def test_blank_and_none(self):
        assert is_bill_title("") is False
        assert is_bill_title(None) is False


class TestBillIdentity:
    def test_parenthetical_bills_stay_distinct(self):
        """The premise correction: these are five different bills."""
        titles = [
            "JUSTICE LEGISLATION AMENDMENT (POLICE AND OTHER MATTERS) BILL 2025",
            "JUSTICE LEGISLATION AMENDMENT (MISCELLANEOUS) BILL 2025",
            "JUSTICE LEGISLATION AMENDMENT (COMMUNITY SAFETY) BILL 2025",
            "JUSTICE LEGISLATION AMENDMENT (VICARIOUS LIABILITY FOR CHILD ABUSE) BILL 2025",
            "JUSTICE LEGISLATION AMENDMENT (FAMILY VIOLENCE, STALKING AND OTHER MATTERS) BILL 2025",
        ]
        assert len({bill_slug(t) for t in titles}) == 5

    def test_same_bill_different_year_is_a_different_bill(self):
        assert bill_slug("JUSTICE LEGISLATION AMENDMENT BILL 2022") != \
               bill_slug("JUSTICE LEGISLATION AMENDMENT BILL 2019")


class TestBillSlug:
    def test_readable_and_lowercase(self):
        assert bill_slug("HEALTH LEGISLATION AMENDMENT (INFORMATION SHARING) BILL 2023") == \
            "health-legislation-amendment-information-sharing-bill-2023"

    def test_deterministic(self):
        t = "CLADDING SAFETY VICTORIA BILL 2020"
        assert bill_slug(t) == bill_slug(t)

    def test_handles_en_dashes_and_commas(self):
        slug = bill_slug("APPROPRIATION (2020–2021) BILL 2020")
        assert slug == "appropriation-2020-2021-bill-2020"

    def test_no_leading_or_trailing_separators(self):
        slug = bill_slug("  (SOMETHING) BILL 2024  ")
        assert not slug.startswith("-") and not slug.endswith("-")

    def test_no_double_separators(self):
        assert "--" not in bill_slug("A  (B),  C BILL 2024")


class TestOrderStages:
    def test_canonical_legislative_order(self):
        stages = [
            {"stage": "Royal assent", "first": "2022-02-08"},
            {"stage": "Second reading", "first": "2021-10-27"},
            {"stage": "Introduction and first reading", "first": "2021-10-26"},
            {"stage": "Third reading", "first": "2021-10-28"},
            {"stage": "Committee", "first": "2021-11-30"},
        ]
        names = [s["stage"] for s in order_stages(stages)]
        assert names == ["Introduction and first reading", "Second reading",
                         "Committee", "Third reading", "Royal assent"]

    def test_unknown_stage_is_appended_not_dropped(self):
        """An unrecognised stage is still part of the record. Hiding it would be
        the same class of error as the empty Activity column."""
        stages = [
            {"stage": "Second reading", "first": "2024-01-02"},
            {"stage": "Some Novel Procedure", "first": "2024-01-05"},
        ]
        names = [s["stage"] for s in order_stages(stages)]
        assert names == ["Second reading", "Some Novel Procedure"]

    def test_multiple_unknown_stages_ordered_by_first_date(self):
        stages = [
            {"stage": "Zebra Procedure", "first": "2024-03-01"},
            {"stage": "Alpha Procedure", "first": "2024-02-01"},
        ]
        assert [s["stage"] for s in order_stages(stages)] == \
            ["Alpha Procedure", "Zebra Procedure"]

    def test_a_bill_with_only_a_second_reading_still_renders(self):
        assert len(order_stages([{"stage": "Second reading", "first": "2024-01-01"}])) == 1

    def test_empty(self):
        assert order_stages([]) == []

    def test_stage_order_has_no_duplicates(self):
        assert len(STAGE_ORDER) == len(set(STAGE_ORDER))


class TestBuildBill:
    ROWS = [
        {"activity_type": "Introduction and first reading", "date": "2021-10-26",
         "contributions": 7, "speakers": 3, "filename": "2021-10-26_1",
         "pdf_url": "https://p/1.pdf", "house": "Legislative Assembly"},
        {"activity_type": "Second reading", "date": "2021-10-27",
         "contributions": 56, "speakers": 20, "filename": "2021-10-27_9",
         "pdf_url": "https://p/2.pdf", "house": "Legislative Assembly"},
        {"activity_type": "Third reading", "date": "2021-10-28",
         "contributions": 2, "speakers": 2, "filename": "2021-10-28_3",
         "pdf_url": "https://p/3.pdf", "house": "Legislative Assembly"},
    ]

    def test_reports_last_recorded_stage_not_a_verdict(self):
        bill = build_bill("PUBLIC HEALTH AND WELLBEING AMENDMENT (PANDEMIC MANAGEMENT) BILL 2021", self.ROWS)
        assert bill["last_stage"] == "Third reading"
        assert bill["last_stage_date"] == "2021-10-28"
        # No verdict field of any kind.
        assert "status" not in bill
        assert "passed" not in bill

    def test_third_reading_without_assent_is_not_called_passed(self):
        bill = build_bill("A BILL 2021", self.ROWS)
        blob = " ".join(str(v).lower() for v in bill.values())
        assert "passed" not in blob
        assert "defeated" not in blob

    def test_totals_and_date_range(self):
        bill = build_bill("A BILL 2021", self.ROWS)
        assert bill["contributions"] == 65
        assert bill["first_seen"] == "2021-10-26"
        assert bill["last_seen"] == "2021-10-28"

    def test_display_title_is_sentence_cased(self):
        bill = build_bill("CLADDING SAFETY VICTORIA BILL 2020", self.ROWS)
        assert bill["title"] == "Cladding Safety Victoria Bill 2020"
        # The verbatim Hansard title is preserved for citation.
        assert bill["formal_title"] == "CLADDING SAFETY VICTORIA BILL 2020"

    def test_slug_present(self):
        assert build_bill("A BILL 2021", self.ROWS)["slug"] == "a-bill-2021"

    def test_stages_in_legislative_order(self):
        bill = build_bill("A BILL 2021", self.ROWS)
        assert [s["stage"] for s in bill["stages"]] == [
            "Introduction and first reading", "Second reading", "Third reading"]

    def test_year_extracted_for_filtering(self):
        assert build_bill("A BILL 2021", self.ROWS)["year"] == 2021

    def test_no_rows(self):
        assert build_bill("A BILL 2021", []) is None


class TestStagesVersusOtherBusiness:
    """Appending unrecognised activity types to the passage timeline mislabels
    them: 'Questions without notice', 'Members statements' and 'Petitions' are
    business that MENTIONED the bill, not stages of its passage. Keep them (the
    record is complete) but present them separately.
    """

    ROWS = [
        {"activity_type": "Second reading", "date": "2021-10-27", "contributions": 56,
         "speakers": 20, "filename": "f1", "pdf_url": None, "house": "Legislative Assembly"},
        {"activity_type": "Royal assent", "date": "2022-02-08", "contributions": 1,
         "speakers": 1, "filename": "f2", "pdf_url": None, "house": "Legislative Assembly"},
        {"activity_type": "Questions without notice and ministers statements",
         "date": "2021-11-17", "contributions": 16, "speakers": 8,
         "filename": "f3", "pdf_url": None, "house": "Legislative Assembly"},
        {"activity_type": "Members statements", "date": "2021-11-18", "contributions": 2,
         "speakers": 2, "filename": "f4", "pdf_url": None, "house": "Legislative Assembly"},
    ]

    def test_passage_contains_only_recognised_stages(self):
        bill = build_bill("A BILL 2021", self.ROWS)
        assert [s["stage"] for s in bill["stages"]] == ["Second reading", "Royal assent"]

    def test_other_business_is_kept_not_dropped(self):
        bill = build_bill("A BILL 2021", self.ROWS)
        names = {s["stage"] for s in bill["other_business"]}
        assert names == {"Questions without notice and ministers statements",
                         "Members statements"}

    def test_other_business_ordered_by_date(self):
        bill = build_bill("A BILL 2021", self.ROWS)
        dates = [s["first"] for s in bill["other_business"]]
        assert dates == sorted(dates)

    def test_last_recorded_stage_ignores_other_business(self):
        """The headline stage must come from the passage, not from a mention in
        question time that happens to be later."""
        rows = self.ROWS + [{
            "activity_type": "Petitions", "date": "2026-01-01", "contributions": 1,
            "speakers": 1, "filename": "f5", "pdf_url": None, "house": "Legislative Council"}]
        bill = build_bill("A BILL 2021", rows)
        assert bill["last_stage"] == "Royal assent"
        assert bill["last_stage_date"] == "2022-02-08"

    def test_bill_with_only_other_business_has_no_last_stage(self):
        rows = [self.ROWS[2]]
        bill = build_bill("A BILL 2021", rows)
        assert bill["stages"] == []
        assert bill["last_stage"] is None
        assert len(bill["other_business"]) == 1
