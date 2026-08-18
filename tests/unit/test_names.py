"""Speaker identity canonicalisation (hansard-ggo).

The source data in speeches.speaker already carries correct casing
("Bev McArthur", "Gabrielle de Vietri", "Kim O’Keeffe"). The duplicate
entities and casing errors on the members page were introduced downstream by
lowercasing for the grouping key and then re-casing with Jinja's `title`
filter. So these helpers canonicalise for *matching* only, and display names
are preserved verbatim from the record rather than reconstructed.
"""
import pytest

from hansard.names import canonical_key, canonical_party, merge_speakers, pick_display_name


class TestCanonicalKey:
    def test_folds_curly_apostrophe_to_straight(self):
        assert canonical_key("Danny O’Brien") == canonical_key("Danny O'Brien")
        assert canonical_key("Lily D’Ambrosio") == canonical_key("Lily D'Ambrosio")
        assert canonical_key("Michael O’Brien") == canonical_key("Michael O'Brien")

    def test_strips_trailing_party_suffix(self):
        assert canonical_key("David Limbrick (Libertarian)") == canonical_key("David Limbrick")
        assert canonical_key("Bernie Finn (Democratic Labour Party)") == canonical_key("Bernie Finn")
        assert canonical_key("Moira Deeming (Independent Liberal)") == canonical_key("Moira Deeming")
        assert canonical_key("Adem Somyurek (Democratic Labour Party)") == canonical_key("Adem Somyurek")
        assert canonical_key("Rikkie-Lee Tyrrell (One Nation)") == canonical_key("Rikkie-Lee Tyrrell")

    def test_case_and_whitespace_insensitive(self):
        assert canonical_key("  BEV   McARTHUR ") == canonical_key("Bev McArthur")

    def test_known_first_name_variants_merge(self):
        # Nicholas McGowan and Nick McGowan are one person; no rule derives
        # this, so it comes from an explicit alias map.
        assert canonical_key("Nicholas McGowan") == canonical_key("Nick McGowan")

    def test_does_not_merge_genuinely_different_people(self):
        # Two real, distinct O'Briens sit in the Victorian parliament.
        assert canonical_key("Danny O'Brien") != canonical_key("Michael O'Brien")

    def test_only_strips_trailing_parenthetical_not_mid_name(self):
        assert canonical_key("Foo (Bar) Baz") == "foo (bar) baz"

    def test_empty_and_none_safe(self):
        assert canonical_key("") == ""
        assert canonical_key(None) == ""


class TestCanonicalParty:
    @pytest.mark.parametrize("a,b", [
        ("LD", "LDP"),      # Liberal Democrats
        ("SA", "SAP"),      # Sustainable Australia
        ("RP", "RVP"),      # Reason Party
        ("SFP", "SFFP"),    # Shooters, Fishers and Farmers
        ("TM", "TMP"),      # Transport Matters
    ])
    def test_merges_codes_the_same_person_used_for_one_party(self, a, b):
        assert canonical_party(a) == canonical_party(b)

    @pytest.mark.parametrize("a,b", [
        ("ALP", "IND"),     # Cheeseman, Vaghela, Fowles genuinely defected
        ("ALP", "DLP"),     # Somyurek
        ("LIB", "IND"),     # Finn
        ("GRN", "ALP"),
    ])
    def test_keeps_genuinely_different_parties_apart(self, a, b):
        assert canonical_party(a) != canonical_party(b)

    def test_passthrough_and_blank(self):
        assert canonical_party("ALP") == "ALP"
        assert canonical_party("") is None
        assert canonical_party(None) is None


class TestPickDisplayName:
    def test_prefers_most_frequent_original_spelling(self):
        # Source casing is authoritative; do not reconstruct it.
        assert pick_display_name([("Danny O’Brien", 444), ("Danny O'Brien", 159)]) == "Danny O’Brien"
        assert pick_display_name([("Nick McGowan", 306), ("Nicholas McGowan", 97)]) == "Nick McGowan"

    def test_strips_party_suffix_from_display(self):
        assert pick_display_name([("David Limbrick (Libertarian)", 792), ("David Limbrick", 447)]) == "David Limbrick"

    def test_suffixed_variant_alone_still_loses_the_suffix(self):
        assert pick_display_name([("Bernie Finn (Democratic Labour Party)", 34)]) == "Bernie Finn"

    def test_preserves_source_casing_exactly(self):
        # The whole point: no title-casing, no Mc/Mac/O' heuristics.
        for name in ["Bev McArthur", "Gabrielle de Vietri", "Daniela De Martino",
                     "Kim O’Keeffe", "Mary-Anne Thomas", "Gordon Rich-Phillips"]:
            assert pick_display_name([(name, 1)]) == name

    def test_deterministic_tie_break(self):
        a = pick_display_name([("Bob Smith", 5), ("bob smith", 5)])
        b = pick_display_name([("bob smith", 5), ("Bob Smith", 5)])
        assert a == b

    def test_empty_input(self):
        assert pick_display_name([]) is None


class TestHouseSittingDayMetric:
    def test_house_sitting_day_denominator(self):
        rows = [{"speaker": "Quiet Member", "party": "ALP", "n": 4,
                 "first_seen": "2023-01-01", "last_seen": "2023-03-01",
                 "electorate": "X", "house": "Legislative Assembly"}]
        sitting = [("Quiet Member", "2023-01-01"), ("Quiet Member", "2023-03-01")]
        # Assembly sat 9 days in the window; the member spoke on 2 of them.
        house_days = [("Legislative Assembly", f"2023-0{m}-0{d}")
                      for m in (1, 2) for d in (1, 2, 3, 4)] + \
                     [("Legislative Assembly", "2023-03-01"),
                      ("Legislative Council", "2023-01-15")]
        speakers, _ = merge_speakers(rows, sitting_rows=sitting,
                                     house_day_rows=house_days)
        s = speakers[0]
        # Window 2023-01-01..2023-03-01 contains all 9 Assembly days; Council
        # days don't count for an Assembly member.
        assert s["house_sitting_days"] == 9
        assert s["speeches_per_sitting_day"] == round(4 / 9, 2)  # < 1.0 now possible
        assert s["sitting_days"] == 2  # unchanged meaning: days spoken

    def test_rate_none_without_house_days(self):
        rows = [{"speaker": "A B", "party": None, "n": 1, "first_seen": "2023-01-01",
                 "last_seen": "2023-01-01", "electorate": None, "house": None}]
        speakers, _ = merge_speakers(rows)
        assert speakers[0]["house_sitting_days"] is None
        assert speakers[0]["speeches_per_sitting_day"] is None
