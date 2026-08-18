"""Pure logic for the paragraph backfill (hansard-klo).

The corpus was stored with every paragraph break destroyed. The cached detail
HTML is intact and complete — 100,517 files, exactly 1:1 with speeches — so the
structure can be recovered locally with no API calls at all.

That makes the risk of the backfill entirely about correctness, not fetching:
it rewrites `speeches.text` on 100k rows of a verbatim parliamentary record.
The guard below is the important part of this module. A re-parse is only ever
allowed to change whitespace; if a single word differs, the row is refused.
"""
import pytest

from scripts.backfill_paragraphs import cache_target, is_whitespace_only_change


class TestCacheTarget:
    def test_maps_a_cache_path_to_date_and_sequence(self):
        assert cache_target("detail/2026-08-13/001.html") == ("2026-08-13", 1)

    def test_handles_sequences_past_three_digits(self):
        """Busy days exceed 999 speeches; :03d stops padding, it does not wrap."""
        assert cache_target("detail/2026-08-13/1234.html") == ("2026-08-13", 1234)

    def test_accepts_an_absolute_path(self):
        got = cache_target("/tank/code/hansard/hansard_cache/detail/2019-02-05/042.html")
        assert got == ("2019-02-05", 42)

    def test_rejects_a_non_detail_path(self):
        assert cache_target("enum/2026-08-13_p01.html") is None

    def test_rejects_a_malformed_sequence(self):
        assert cache_target("detail/2026-08-13/notanumber.html") is None


class TestWhitespaceOnlyGuard:
    """The fidelity gate. Anything but whitespace differing means refuse."""

    def test_added_paragraph_break_is_allowed(self):
        assert is_whitespace_only_change("One. Two.", "One.\n\nTwo.")

    def test_collapsed_run_of_spaces_is_allowed(self):
        assert is_whitespace_only_change("One.   Two.", "One. Two.")

    def test_changed_word_is_refused(self):
        assert not is_whitespace_only_change("One. Two.", "One.\n\nThree.")

    def test_dropped_word_is_refused(self):
        assert not is_whitespace_only_change("One. Two. Three.", "One.\n\nTwo.")

    def test_added_word_is_refused(self):
        assert not is_whitespace_only_change("One. Two.", "One.\n\nTwo. Three.")

    def test_reordered_words_are_refused(self):
        assert not is_whitespace_only_change("One. Two.", "Two.\n\nOne.")

    def test_punctuation_change_is_refused(self):
        assert not is_whitespace_only_change("One, two.", "One two.")

    def test_identical_text_is_allowed_and_is_a_no_op(self):
        assert is_whitespace_only_change("Same.", "Same.")

    def test_empty_replacement_is_refused(self):
        """A parse that yields nothing must never blank a stored speech."""
        assert not is_whitespace_only_change("Real content here.", "")

    @pytest.mark.parametrize("nbsp", ["\xa0", " ", " "])
    def test_unicode_spaces_count_as_whitespace(self, nbsp):
        assert is_whitespace_only_change(f"One.{nbsp}Two.", "One.\n\nTwo.")
