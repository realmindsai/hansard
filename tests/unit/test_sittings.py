"""Sittings index (hansard-cbi).

"Sittings" was a nav item pointing at a "Coming soon." stub. Of the three dead
ends it was the one with an obvious meaning and the data already behind it: the
corpus knows every day Parliament sat, so "what happened on 14 August?" is a
question it can answer and search cannot.

Grouping is a pure function so it is testable without a database.
"""
from web.app.sittings import group_by_period, SittingDay


def day(date, debates=5, speeches=50, speakers=10, houses=("Legislative Assembly",)):
    return SittingDay(date=date, debates=debates, speeches=speeches,
                      speakers=speakers, houses=list(houses))


class TestGroupByPeriod:
    def test_groups_days_under_year_and_month(self):
        days = [day("2026-08-14"), day("2026-08-12"), day("2026-07-30")]
        grouped = group_by_period(days)
        assert [g["year"] for g in grouped] == [2026]
        months = grouped[0]["months"]
        assert [m["label"] for m in months] == ["August", "July"]
        assert len(months[0]["days"]) == 2

    def test_newest_first_within_a_month(self):
        days = [day("2026-08-12"), day("2026-08-14")]
        grouped = group_by_period(days)
        dates = [d.date for d in grouped[0]["months"][0]["days"]]
        assert dates == ["2026-08-14", "2026-08-12"]

    def test_newest_year_first(self):
        grouped = group_by_period([day("2019-03-05"), day("2026-08-14")])
        assert [g["year"] for g in grouped] == [2026, 2019]

    def test_year_totals_are_summed(self):
        days = [day("2026-08-14", debates=3, speeches=30),
                day("2026-07-30", debates=2, speeches=20)]
        grouped = group_by_period(days)
        assert grouped[0]["sitting_days"] == 2
        assert grouped[0]["speeches"] == 50
        assert grouped[0]["debates"] == 5

    def test_month_totals_are_summed(self):
        days = [day("2026-08-14", speeches=30), day("2026-08-12", speeches=20)]
        month = group_by_period(days)[0]["months"][0]
        assert month["speeches"] == 50
        assert month["sitting_days"] == 2

    def test_both_houses_recorded_on_a_day(self):
        days = [day("2026-08-14", houses=("Legislative Assembly", "Legislative Council"))]
        d = group_by_period(days)[0]["months"][0]["days"][0]
        assert sorted(d.houses) == ["Legislative Assembly", "Legislative Council"]

    def test_skips_unparseable_dates_rather_than_crashing(self):
        """speeches.date is TEXT, so a bad value must not take down the page."""
        grouped = group_by_period([day("not-a-date"), day("2026-08-14")])
        assert [g["year"] for g in grouped] == [2026]

    def test_empty(self):
        assert group_by_period([]) == []


class TestSittingDay:
    def test_exposes_a_human_label(self):
        assert day("2026-08-14").label == "14 August 2026"

    def test_weekday_available_for_display(self):
        assert day("2026-08-14").weekday == "Friday"

    def test_label_falls_back_to_raw_value(self):
        assert day("not-a-date").label == "not-a-date"


class TestHouseChips:
    """hansard-tvn: cards showed 'LA LA LC'.

    speeches.house holds an empty string on 1,391 rows; array_remove(..., NULL)
    strips NULL but not '', and the template treated 'not Council' as Assembly,
    so the blank rendered as a second Assembly chip.
    """

    def test_blank_house_is_dropped(self):
        d = day("2026-08-13", houses=("", "Legislative Assembly", "Legislative Council"))
        assert d.chambers == ["Legislative Assembly", "Legislative Council"]

    def test_whitespace_only_house_is_dropped(self):
        d = day("2026-08-13", houses=("   ", "Legislative Council"))
        assert d.chambers == ["Legislative Council"]

    def test_no_duplicate_chambers(self):
        d = day("2026-08-13", houses=("Legislative Assembly", "Legislative Assembly"))
        assert d.chambers == ["Legislative Assembly"]

    def test_unknown_house_is_not_reported_as_assembly(self):
        """Defaulting an unknown chamber to the Assembly is a factual claim the
        data does not support."""
        d = day("2026-08-13", houses=("Something Else",))
        assert d.chambers == []

    def test_short_codes_for_display(self):
        d = day("2026-08-13", houses=("Legislative Assembly", "Legislative Council"))
        assert d.chamber_codes == [("Legislative Assembly", "LA"), ("Legislative Council", "LC")]

    def test_no_houses_at_all(self):
        assert day("2026-08-13", houses=()).chambers == []


class TestChamberNote:
    """hansard-vg7: replace the LA/LC badges with an inverted signal.

    Measured on the live page: 334 of 370 cards showed exactly 'LA LC'. Two
    badges repeated on nine cards in ten is noise that distinguishes almost
    nothing — and it read as accidental duplication. The informative case is the
    36 days when only ONE house sat, so say that in words and show nothing
    otherwise. Spelling it out also removes the need for a legend.
    """

    def test_both_houses_is_the_norm_and_gets_no_note(self):
        d = day("2026-08-13", houses=("Legislative Assembly", "Legislative Council"))
        assert d.chamber_note is None

    def test_council_only_is_stated_in_words(self):
        d = day("2026-08-14", houses=("Legislative Council",))
        assert d.chamber_note == "Council only"

    def test_assembly_only_is_stated_in_words(self):
        d = day("2026-08-14", houses=("Legislative Assembly",))
        assert d.chamber_note == "Assembly only"

    def test_blank_house_does_not_create_a_false_single_house_note(self):
        """A blank alongside a real chamber must not look like 'both sat'."""
        d = day("2026-08-14", houses=("", "Legislative Council"))
        assert d.chamber_note == "Council only"

    def test_unknown_house_yields_no_note_rather_than_a_guess(self):
        d = day("2026-08-14", houses=("Something Else",))
        assert d.chamber_note is None

    def test_no_house_data_yields_no_note(self):
        assert day("2026-08-14", houses=()).chamber_note is None

    def test_note_is_never_a_bare_abbreviation(self):
        """The whole point: a reader should not have to decode LA or LC."""
        for houses in (("Legislative Council",), ("Legislative Assembly",)):
            note = day("2026-08-14", houses=houses).chamber_note
            assert note not in ("LA", "LC")
            assert len(note) > 4
