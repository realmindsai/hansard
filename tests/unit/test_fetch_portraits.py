"""Pure matching/path logic for `hansard fetch-portraits` (hansard members-pages Task 7).

The Parliament members API row shape mirrors web/db/scrape_electorates.py: a
`title` field holding "First Last". Matching reuses hansard.names.canonical_key
so it lines up with speakers.name (see that module's docstring on why display
casing is never reconstructed from a title-cased source).

Only the pure pieces are tested here — no network, no DB. The download +
DB-write path (web/db/fetch_portraits.run) is exercised manually at rollout,
per the task brief.
"""
from pathlib import Path

from web.db.fetch_portraits import match_member, portrait_path, portrait_tmp_path


class TestMatchMember:
    def test_matches_known_member_by_title(self):
        row = {"title": "Anthony Carbines"}
        known_keys = {"anthony carbines", "bev mcarthur"}
        assert match_member(row, known_keys) == "anthony carbines"

    def test_returns_none_when_not_in_known_keys(self):
        row = {"title": "Some New Member"}
        known_keys = {"anthony carbines"}
        assert match_member(row, known_keys) is None

    def test_canonicalises_before_matching(self):
        # Curly apostrophe in the API title should still match a speakers.name
        # keyed on the straight-quote canonical form.
        row = {"title": "Kim O’Keeffe"}
        known_keys = {"kim o'keeffe"}
        assert match_member(row, known_keys) == "kim o'keeffe"

    def test_strips_trailing_party_suffix_before_matching(self):
        row = {"title": "David Limbrick (Libertarian)"}
        known_keys = {"david limbrick"}
        assert match_member(row, known_keys) == "david limbrick"

    def test_missing_title_returns_none(self):
        assert match_member({}, {"anthony carbines"}) is None
        assert match_member({"title": ""}, {"anthony carbines"}) is None
        assert match_member({"title": "   "}, {"anthony carbines"}) is None

    def test_empty_known_keys_returns_none(self):
        assert match_member({"title": "Anthony Carbines"}, set()) is None


class TestPortraitPath:
    def test_builds_dest_slash_key_dot_jpg(self):
        dest = Path("/tmp/portraits")
        assert portrait_path(dest, "anthony carbines") == dest / "anthony carbines.jpg"

    def test_preserves_spaces_in_key(self):
        # Keys are casefolded display names; filenames keep the spaces, and
        # callers URL-encode them from templates rather than us slugifying.
        dest = Path("/var/www/portraits")
        assert portrait_path(dest, "gabrielle de vietri") == dest / "gabrielle de vietri.jpg"


class TestPortraitTmpPath:
    """A portrait is written to a temp file and renamed into place, so a
    download killed mid-write (SIGTERM during the nightly refresh, disk full)
    can never leave a truncated JPEG at the final path — where download_portrait
    would then skip it forever, since it treats "file exists" as done."""

    def test_tmp_is_a_sibling_of_the_final_path(self):
        final = Path("/tmp/portraits/anthony carbines.jpg")
        tmp = portrait_tmp_path(final)
        # os.replace is only atomic within one filesystem; same directory
        # guarantees that.
        assert tmp.parent == final.parent
        assert tmp != final

    def test_tmp_is_not_itself_a_portrait_path(self):
        # The final name always ends .jpg; the temp name must not, or a
        # leftover temp file would be served as somebody's portrait.
        final = Path("/var/www/portraits/bev mcarthur.jpg")
        assert not portrait_tmp_path(final).name.endswith(".jpg")
