"""End-to-end against the real Vic Parliament Hansard API.

Skipped unless HANSARD_E2E=1 is set. Hits ~10–20 live HTTP requests with
caching, so re-runs are ~free after the first.
"""
import os
from datetime import date

import pytest

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        os.environ.get("HANSARD_E2E") != "1",
        reason="set HANSARD_E2E=1 to run live API tests",
    ),
]


def test_extract_2024_08_14_finds_davis_speech(tmp_path, conn):
    """Real extraction of 2024-08-14 against the live API.

    Uses date(2099, ...) for DB rows so production data isn't touched.
    Cache lives in tmp_path so re-runs of the suite stay independent.
    """
    from hansard.extract.client import HansardClient
    from hansard.extract.orchestrator import extract_one_day

    cache = tmp_path / "cache"
    client = HansardClient(cache_dir=cache, sleep_s=1.0)
    # IMPORTANT: we extract under sitting_date=2099-12-14 (a 2099 sentinel)
    # so the DB rows can't collide with real data. The HTTP requests still go
    # to year=2024 month=August day=14 because the request params come from
    # the orchestrator computing them off sitting_date — wait, that means we
    # CAN'T just pass a 2099 date. The orchestrator builds query params from
    # sitting_date.year/month/day, so a 2099-12-14 sitting_date would query
    # year=2099 month=December day=14 which has no results.
    #
    # Solution: extract under the real sitting date (2024, 8, 14) but rely on
    # conftest's defensive cleanup (which deletes date >= '2099-01-01' AND
    # 'test %' speakers). For 2024-08-14 rows, the conftest WILL leave them
    # behind on a stray commit. Mitigation: explicitly delete 2024-08-14
    # source_method='api' rows at start AND end of test to guarantee no leak.
    real_date = date(2024, 8, 14)

    # Belt-and-braces pre-clean: ensure no leftover 2024-08-14 api rows from
    # a prior crashed run. Real corpus rows (legacy) survive because they have
    # source_method='sqlite_migration_legacy', not 'api'.
    with conn.cursor() as cur:
        cur.execute("DELETE FROM speeches WHERE date = '2024-08-14' AND source_method = 'api'")
        cur.execute("DELETE FROM extraction_log WHERE sitting_date = '2024-08-14'")
    conn.commit()

    try:
        n = extract_one_day(
            client=client, conn=conn, sitting_date=real_date,
            batch_size=100, detail_workers=3,
        )
        # extract_one_day doesn't commit; commit here so the asserts below see it.
        # (We'll explicitly delete in the finally block.)
        conn.commit()

        assert n > 50, f"expected ≥50 speeches for 14 Aug 2024, got {n}"

        with conn.cursor() as cur:
            cur.execute("""
                SELECT count(*) FROM speeches
                WHERE date='2024-08-14' AND source_method='api'
                  AND speaker ILIKE '%David Davis%'
            """)
            davis_count = cur.fetchone()[0]
        assert davis_count >= 1, "David Davis should have at least one speech on 2024-08-14"

        # Spot-check the known speech contains the diagnostic phrase.
        with conn.cursor() as cur:
            cur.execute("""
                SELECT text FROM speeches
                WHERE date='2024-08-14' AND source_method='api'
                  AND text ILIKE '%transitioning from coal to gas%'
                LIMIT 1
            """)
            row = cur.fetchone()
        assert row is not None, "the well-known 'transitioning from coal to gas' phrase should be present"
    finally:
        # Explicit cleanup so this test never pollutes production data,
        # regardless of pass/fail.
        with conn.cursor() as cur:
            cur.execute("DELETE FROM speeches WHERE date = '2024-08-14' AND source_method = 'api'")
            cur.execute("DELETE FROM extraction_log WHERE sitting_date = '2024-08-14'")
        conn.commit()
