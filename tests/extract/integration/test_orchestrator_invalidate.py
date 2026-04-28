"""After invalidate_date, all that day's cached files are gone."""
from datetime import date

from hansard.extract.client import HansardClient


def test_invalidate_removes_cached_files(tmp_path):
    cache = tmp_path / "cache"
    (cache / "enum").mkdir(parents=True)
    (cache / "detail" / "2024-08-14").mkdir(parents=True)
    (cache / "enum" / "2024-08-14_p01.html").write_text("a")
    (cache / "detail" / "2024-08-14" / "001.html").write_text("b")
    # Different date — must NOT be removed
    (cache / "enum" / "2024-08-15_p01.html").write_text("c")

    client = HansardClient(cache_dir=cache, offline=True, sleep_s=0)
    client.invalidate_date(date(2024, 8, 14))

    assert not (cache / "enum" / "2024-08-14_p01.html").exists()
    assert not (cache / "detail" / "2024-08-14").exists()
    assert (cache / "enum" / "2024-08-15_p01.html").exists()
