"""Merging raw per-(speaker, party) aggregates into canonical speaker entities.

Fixtures use the real duplicates found in the corpus (hansard-ggo).
"""
from hansard.names import merge_speakers


def row(speaker, party, n, first, last, electorate=None, house="Legislative Assembly"):
    return {
        "speaker": speaker, "party": party, "n": n,
        "first_seen": first, "last_seen": last,
        "electorate": electorate, "house": house,
    }


class TestMergeSpeakers:
    def test_merges_party_suffix_duplicate_and_recovers_party(self):
        """The suffixed variant had a NULL party; merging must fill it in.

        This is the causal link behind two reported symptoms: the duplicate row
        AND the blank party cell were the same bug.
        """
        rows = [
            row("David Limbrick", "LD", 447, "2019-01-01", "2022-06-01"),
            row("David Limbrick (Libertarian)", None, 792, "2022-07-01", "2026-04-02"),
        ]
        speakers, _ = merge_speakers(rows)
        assert len(speakers) == 1
        s = speakers[0]
        assert s["display_name"] == "David Limbrick"
        assert s["speech_count"] == 1239
        assert s["party"] == "LD"          # recovered from the non-suffixed variant
        assert s["first_seen"] == "2019-01-01"
        assert s["last_seen"] == "2026-04-02"

    def test_merges_apostrophe_variants(self):
        rows = [
            row("Michael O'Brien", "LIB", 364, "2019-01-01", "2023-01-01"),
            row("Michael O’Brien", "LIB", 195, "2023-02-01", "2026-04-02"),
        ]
        speakers, _ = merge_speakers(rows)
        assert len(speakers) == 1
        assert speakers[0]["speech_count"] == 559

    def test_keeps_distinct_people_distinct(self):
        rows = [
            row("Danny O'Brien", "NAT", 159, "2019-01-01", "2026-01-01"),
            row("Michael O'Brien", "LIB", 364, "2019-01-01", "2026-01-01"),
        ]
        speakers, _ = merge_speakers(rows)
        assert len(speakers) == 2

    def test_party_alias_codes_collapse(self):
        rows = [
            row("Tim Quilty", "LD", 300, "2019-01-01", "2021-01-01"),
            row("Tim Quilty", "LDP", 100, "2021-02-01", "2022-01-01"),
        ]
        _, parties = merge_speakers(rows)
        assert len(parties) == 1
        assert parties[0]["party"] == "LD"
        assert parties[0]["speech_count"] == 400

    def test_real_defection_is_preserved_as_timeline(self):
        """Somyurek genuinely held three parties — must not be flattened."""
        rows = [
            row("Adem Somyurek", "ALP", 500, "2019-01-01", "2020-06-01"),
            row("Adem Somyurek", "IND", 200, "2020-07-01", "2022-01-01"),
            row("Adem Somyurek (Democratic Labour Party)", None, 3, "2022-02-01", "2022-06-01"),
            row("Adem Somyurek", "DLP", 20, "2022-03-01", "2022-06-01"),
        ]
        speakers, parties = merge_speakers(rows)
        assert len(speakers) == 1
        got = {p["party"]: p for p in parties}
        assert set(got) == {"ALP", "IND", "DLP"}
        assert got["ALP"]["first_seen"] == "2019-01-01"
        assert got["DLP"]["last_seen"] == "2022-06-01"

    def test_current_party_is_the_most_recent_one(self):
        rows = [
            row("Will Fowles", "ALP", 400, "2019-01-01", "2023-05-01"),
            row("Will Fowles", "IND", 50, "2023-06-01", "2026-01-01"),
        ]
        speakers, _ = merge_speakers(rows)
        assert speakers[0]["party"] == "IND"

    def test_display_name_preserves_source_casing(self):
        rows = [row("Bev McArthur", "LIB", 1783, "2019-01-01", "2026-01-01")]
        speakers, _ = merge_speakers(rows)
        assert speakers[0]["display_name"] == "Bev McArthur"

    def test_name_key_is_the_lookup_join_key(self):
        rows = [row("Bev McArthur", "LIB", 10, "2019-01-01", "2026-01-01")]
        speakers, _ = merge_speakers(rows)
        assert speakers[0]["name"] == "bev mcarthur"

    def test_houses_collected_across_variants(self):
        rows = [
            row("Someone Else", "ALP", 5, "2019-01-01", "2020-01-01", house="Legislative Council"),
            row("Someone Else", "ALP", 5, "2020-02-01", "2021-01-01", house="Legislative Assembly"),
        ]
        speakers, _ = merge_speakers(rows)
        assert sorted(speakers[0]["houses"]) == ["Legislative Assembly", "Legislative Council"]

    def test_blank_party_only_speaker_has_null_party_not_crash(self):
        rows = [row("Mystery Member", None, 3, "2019-01-01", "2019-02-01")]
        speakers, parties = merge_speakers(rows)
        assert speakers[0]["party"] is None
        assert parties == []

    def test_no_duplicate_keys_in_output(self):
        rows = [
            row("Nick McGowan", "LIB", 306, "2022-01-01", "2026-01-01"),
            row("Nicholas McGowan", "LIB", 97, "2022-01-01", "2026-01-01"),
        ]
        speakers, _ = merge_speakers(rows)
        assert len(speakers) == 1
        assert speakers[0]["speech_count"] == 403

    def test_empty_input(self):
        assert merge_speakers([]) == ([], [])


class TestSittingDayMetric:
    """hansard-ws5: raw speech counts rank longevity, not contribution.

    hansard-t4: the rate's denominator was originally "days this member spoke
    on" (dishonest — a member can't beat their own attendance). It is now
    "days the member's house sat" (``house_day_rows``); ``sitting_days`` keeps
    its original meaning of days spoken. Each fixture below supplies
    ``house_day_rows`` for exactly the days the house sat, so the numbers match
    what the pre-rewrite tests asserted.
    """

    def test_counts_distinct_sitting_days_and_computes_rate(self):
        rows = [row("Alice Member", "ALP", 10, "2024-01-01", "2024-01-03")]
        sittings = [("Alice Member", "2024-01-01"), ("Alice Member", "2024-01-02"),
                    ("Alice Member", "2024-01-03")]
        house_days = [("Legislative Assembly", "2024-01-01"),
                      ("Legislative Assembly", "2024-01-02"),
                      ("Legislative Assembly", "2024-01-03")]
        speakers, _ = merge_speakers(rows, sitting_rows=sittings, house_day_rows=house_days)
        assert speakers[0]["sitting_days"] == 3
        assert speakers[0]["house_sitting_days"] == 3
        assert speakers[0]["speeches_per_sitting_day"] == 3.33

    def test_sitting_days_merge_across_name_variants(self):
        rows = [
            row("Michael O'Brien", "LIB", 2, "2024-01-01", "2024-01-01"),
            row("Michael O’Brien", "LIB", 2, "2024-01-02", "2024-01-02"),
        ]
        sittings = [("Michael O'Brien", "2024-01-01"), ("Michael O’Brien", "2024-01-02")]
        house_days = [("Legislative Assembly", "2024-01-01"),
                      ("Legislative Assembly", "2024-01-02")]
        speakers, _ = merge_speakers(rows, sitting_rows=sittings, house_day_rows=house_days)
        assert len(speakers) == 1
        assert speakers[0]["sitting_days"] == 2
        assert speakers[0]["house_sitting_days"] == 2
        assert speakers[0]["speeches_per_sitting_day"] == 2.0

    def test_same_day_counted_once_across_variants(self):
        rows = [
            row("Michael O'Brien", "LIB", 1, "2024-01-01", "2024-01-01"),
            row("Michael O’Brien", "LIB", 1, "2024-01-01", "2024-01-01"),
        ]
        sittings = [("Michael O'Brien", "2024-01-01"), ("Michael O’Brien", "2024-01-01")]
        house_days = [("Legislative Assembly", "2024-01-01")]
        speakers, _ = merge_speakers(rows, sitting_rows=sittings, house_day_rows=house_days)
        assert speakers[0]["sitting_days"] == 1
        assert speakers[0]["house_sitting_days"] == 1
        assert speakers[0]["speeches_per_sitting_day"] == 2.0

    def test_metric_is_none_when_no_sitting_data_supplied(self):
        rows = [row("Alice Member", "ALP", 10, "2024-01-01", "2024-01-03")]
        speakers, _ = merge_speakers(rows)
        assert speakers[0]["sitting_days"] is None
        assert speakers[0]["house_sitting_days"] is None
        assert speakers[0]["speeches_per_sitting_day"] is None

    def test_longevity_does_not_beat_rate(self):
        """A long-serving occasional speaker should rank below a prolific one."""
        rows = [
            row("Long Serving", "ALP", 300, "2019-01-01", "2026-01-01"),
            row("Prolific Newcomer", "LIB", 100, "2025-01-01", "2026-01-01"),
        ]
        sittings = ([("Long Serving", f"2019-01-{d:02d}") for d in range(1, 29)] * 1
                    + [("Long Serving", f"2020-01-{d:02d}") for d in range(1, 29)]
                    + [("Prolific Newcomer", f"2025-01-{d:02d}") for d in range(1, 11)])
        # The house sat on exactly the days each member spoke on, so
        # house_sitting_days reproduces the same denominators as the old
        # sitting_days-based rate did, preserving this test's comparison.
        house_days = [("Legislative Assembly", d) for _, d in sittings]
        speakers, _ = merge_speakers(rows, sitting_rows=sittings, house_day_rows=house_days)
        by = {s["display_name"]: s for s in speakers}
        assert by["Prolific Newcomer"]["speeches_per_sitting_day"] > \
               by["Long Serving"]["speeches_per_sitting_day"]
