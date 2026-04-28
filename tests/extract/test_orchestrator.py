"""Orchestrator tests using cached fixtures + real Postgres (or skipped)."""
from datetime import date
from pathlib import Path

import pytest

from hansard.extract.orchestrator import extract_one_day


@pytest.fixture
def fixtures_cache(tmp_path):
    """Build a cache_dir pre-populated with real fixture HTML so the orchestrator
    runs end-to-end without any network calls."""
    src = Path(__file__).parent / "fixtures"
    cache = tmp_path / "cache"
    (cache / "enum").mkdir(parents=True)
    (cache / "detail" / "2099-01-14").mkdir(parents=True)

    # Page 1 of a real sitting day. The fixture HTML reports "302 results" in
    # its banner; the test uses batch_size=1000 so pages_total = ceil(302/1000)
    # = 1 and no page-2 fetch is attempted (the 10 detail HTMLs we pre-populate
    # only cover sequence_ids 1..10).
    (cache / "enum" / "2099-01-14_p01.html").write_text(
        (src / "enum_2024-08-14_p01_bs10.html").read_text(), encoding="utf-8"
    )

    # Use the davis detail HTML for ALL detail slots (test data — fine).
    detail_html = (src / "detail_davis_council.html").read_text()
    for i in range(1, 11):
        (cache / "detail" / "2099-01-14" / f"{i:03d}.html").write_text(detail_html, encoding="utf-8")
    return cache


def test_extract_one_day_writes_speeches_and_marks_complete(fixtures_cache, conn):
    """End-to-end: fixtures → parse → upsert → extraction_log marked done."""
    from hansard.extract.client import HansardClient
    client = HansardClient(cache_dir=fixtures_cache, offline=True, sleep_s=0)
    n = extract_one_day(
        client=client, conn=conn,
        sitting_date=date(2099, 1, 14),
        batch_size=1000,
    )
    assert n >= 1, "expected >=1 speech extracted"

    # Verify extraction_log marked complete (caller hasn't committed yet, so
    # read in same transaction).
    with conn.cursor() as cur:
        cur.execute("SELECT completed, speech_count FROM extraction_log "
                    "WHERE sitting_date='2099-01-14'")
        row = cur.fetchone()
    assert row is not None, "extraction_log row should exist"
    completed, sc = row
    assert completed is True
    assert sc == n

    # Verify speeches table populated for this date with source_method='api'.
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM speeches "
                    "WHERE date='2099-01-14' AND source_method='api'")
        assert cur.fetchone()[0] == n


def test_extract_range_skips_completed_days(fixtures_cache, conn):
    """extract_range must skip dates already marked completed in extraction_log."""
    from hansard.extract.client import HansardClient
    from hansard.extract.orchestrator import extract_range
    from hansard.extract.store import log_attempt_completed

    # Pre-mark 2099-01-14 as completed; extract_range should skip it.
    log_attempt_completed(conn, date(2099, 1, 14), speech_count=99, detail_fetched=99)
    client = HansardClient(cache_dir=fixtures_cache, offline=True, sleep_s=0)
    extracted = extract_range(client=client, conn=conn,
                              since=date(2099, 1, 14), until=date(2099, 1, 14))
    assert extracted == {}, "completed day should have been skipped"
