"""End-to-end orchestrator against fixture HTTP server.

Real client (no offline mode), real fetch_detail / fetch_enum_page_subsequent
/ retry logic. URL templates are repointed at the fixture server via class-attr
monkeypatch — single line each.
"""
from datetime import date
from pathlib import Path

import pytest

from hansard.extract.client import HansardClient
from hansard.extract.orchestrator import extract_one_day

FIX = Path(__file__).parent.parent / "fixtures"


def test_full_day_extracts_via_fixture_server(fixture_server, tmp_path, conn, monkeypatch):
    """Real client path: enumerate -> parse -> parallel detail fetches -> upsert.

    Uses the same fixture HTML as the chunk-5 unit test, but instead of
    pre-populating the cache, the client actually fetches via HTTP from
    the fixture server. Exercises retry/backoff/atomic-write code paths
    that the cache-pre-populated test bypasses.
    """
    base_url, register = fixture_server
    register("/search", (FIX / "enum_2024-08-14_p01_bs10.html").read_bytes())
    register("/isysquery/", (FIX / "detail_davis_council.html").read_bytes())

    # Repoint URL templates only — class attributes mean monkeypatch is one line each.
    monkeypatch.setattr(HansardClient, "BASE_URL", f"{base_url}/search")
    monkeypatch.setattr(
        HansardClient, "DETAIL_URL_TEMPLATE",
        f"{base_url}/isysquery/{{uuid}}/{{n}}/doc/",
    )
    monkeypatch.setattr(
        HansardClient, "ENUM_PAGE_URL_TEMPLATE",
        f"{base_url}/isysquery/{{uuid}}/{{start}}-{{end}}/list/",
    )

    cache = tmp_path / "cache"
    client = HansardClient(cache_dir=cache, sleep_s=0)
    n = extract_one_day(
        client=client, conn=conn,
        sitting_date=date(2099, 6, 1),  # 2099-* date so conftest cleans up if commits leak
        batch_size=1000,  # fits the 10-result fixture into 1 page (avoids paginated probe of fixture server)
    )
    # Caller-owned txn — read in same transaction (orchestrator + helpers don't commit).
    assert n >= 1, f"expected ≥1 speech, got {n}"
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM speeches "
                    "WHERE date='2099-06-01' AND source_method='api'")
        assert cur.fetchone()[0] == n
