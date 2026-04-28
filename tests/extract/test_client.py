"""HansardClient tests: rate limiter, cache, fetch, retries."""
import time

import pytest
from pathlib import Path

from hansard.extract.client import HansardClient, TokenBucket


def test_token_bucket_initial_capacity_full():
    """A new bucket starts full."""
    b = TokenBucket(rate_per_sec=5, capacity=5)
    # 5 immediate consume() calls succeed without blocking.
    start = time.monotonic()
    for _ in range(5):
        b.consume()
    elapsed = time.monotonic() - start
    assert elapsed < 0.05, f"5 immediate consumes took {elapsed:.3f}s, expected <0.05"


def test_token_bucket_refill_blocks_until_token_available():
    """The 6th consume on a 5-cap bucket at 5 rps blocks ~0.2s for refill."""
    b = TokenBucket(rate_per_sec=5, capacity=5)
    for _ in range(5):
        b.consume()
    start = time.monotonic()
    b.consume()
    elapsed = time.monotonic() - start
    # 1 token at 5 rps = 0.2s wait. Wide window for slow CI / GIL contention.
    assert 0.15 < elapsed < 0.8, f"6th consume took {elapsed:.3f}s, expected 0.15–0.8"


def test_token_bucket_thread_safe():
    """Concurrent consumers share the bucket; total wall-clock respects rate."""
    import threading
    b = TokenBucket(rate_per_sec=10, capacity=2)
    start = time.monotonic()
    threads = [threading.Thread(target=b.consume) for _ in range(10)]
    for t in threads: t.start()
    for t in threads: t.join()
    elapsed = time.monotonic() - start
    # 10 tokens at 10 rps with cap 2 = first 2 free, then 8 more at 0.1s each ≈ 0.8s nominal.
    # Wide window for scheduler jitter on loaded CI.
    assert 0.5 < elapsed < 2.0, f"10 concurrent consumes took {elapsed:.3f}s, expected 0.5–2.0"


@pytest.fixture
def cache_dir(tmp_path):
    return tmp_path / "cache"


def test_cache_hit_returns_disk_contents_without_network(cache_dir):
    """offline=True asserts no network call ever happens; cache hit must return disk."""
    cache_dir.mkdir()
    target = cache_dir / "enum" / "2024-08-14_p01.html"
    target.parent.mkdir(parents=True)
    target.write_text("<html>cached</html>", encoding="utf-8")

    client = HansardClient(cache_dir=cache_dir, offline=True, sleep_s=0)
    out = client.get_cached("enum/2024-08-14_p01.html", params={"x": "y"})
    assert out == "<html>cached</html>"


def test_offline_mode_raises_on_cache_miss(cache_dir):
    """offline=True with no cached file must raise — never reaches the network."""
    cache_dir.mkdir()
    client = HansardClient(cache_dir=cache_dir, offline=True, sleep_s=0)
    with pytest.raises(RuntimeError, match="cache miss"):
        client.get_cached("detail/missing.html", params={})


def test_cache_key_path_traversal_blocked(cache_dir):
    """A cache_key that escapes cache_dir must raise — not write outside the cache."""
    cache_dir.mkdir()
    client = HansardClient(cache_dir=cache_dir, offline=True, sleep_s=0)
    with pytest.raises(ValueError, match="outside cache_dir"):
        client.get_cached("../../etc/foo.html", params={})


def test_cache_miss_writes_atomically(cache_dir):
    """A cache miss writes via tmp+rename; verify no .tmp file remains on success."""
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>fetched</html>")

    transport = httpx.MockTransport(handler)
    client = HansardClient(cache_dir=cache_dir, transport=transport, sleep_s=0)
    out = client.get_cached("detail/2024-08-14/001.html", params={"q": "x"})
    assert out == "<html>fetched</html>"
    cached = cache_dir / "detail" / "2024-08-14" / "001.html"
    assert cached.read_text("utf-8") == "<html>fetched</html>"
    assert not list(cache_dir.rglob("*.tmp"))


def test_constructor_cleans_stale_tmp_files(cache_dir):
    """A leftover .tmp from a crashed prior run must be removed on construction."""
    cache_dir.mkdir()
    (cache_dir / "detail" / "2024-08-14").mkdir(parents=True)
    stale = cache_dir / "detail" / "2024-08-14" / "001.html.tmp"
    stale.write_text("partial garbage")

    HansardClient(cache_dir=cache_dir, offline=True, sleep_s=0)
    assert not stale.exists()


def test_close_releases_underlying_httpx_client(cache_dir):
    """close() must shut down the connection pool; safe to call when no client was built."""
    import httpx
    cache_dir.mkdir()

    # Case 1: client never instantiated (offline) — close() is a no-op, no error.
    c1 = HansardClient(cache_dir=cache_dir, offline=True, sleep_s=0)
    c1.close()  # must not raise

    # Case 2: client built via a fetch — close() shuts it down and clears the slot.
    transport = httpx.MockTransport(lambda req: httpx.Response(200, text="x"))
    c2 = HansardClient(cache_dir=cache_dir, transport=transport, sleep_s=0)
    c2.get_cached("a.html", params={})
    assert c2._client is not None
    c2.close()
    assert c2._client is None  # cleared so a re-use rebuilds


def test_context_manager_closes_on_exit(cache_dir):
    """`with HansardClient(...)` calls close() on exit even if a fetch was made."""
    import httpx
    cache_dir.mkdir()
    transport = httpx.MockTransport(lambda req: httpx.Response(200, text="x"))
    with HansardClient(cache_dir=cache_dir, transport=transport, sleep_s=0) as c:
        c.get_cached("b.html", params={})
        assert c._client is not None
    assert c._client is None


def test_retry_on_5xx_then_succeeds(cache_dir):
    """Server returns 503 twice, then 200; client succeeds with the 200 body."""
    import httpx
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(503, text="busy")
        return httpx.Response(200, text="ok")

    transport = httpx.MockTransport(handler)
    from hansard.extract.client import TokenBucket
    client = HansardClient(cache_dir=cache_dir, transport=transport, sleep_s=0,
                           rate=TokenBucket(rate_per_sec=1000),
                           backoff_base_s=0.001)
    out = client.get_cached("enum/x.html", params={})
    assert out == "ok"
    assert calls["n"] == 3


def test_retry_exhausts_then_raises(cache_dir):
    """After max_retries failures, get_cached raises."""
    import httpx
    from hansard.extract.client import TokenBucket
    transport = httpx.MockTransport(lambda r: httpx.Response(503, text="still busy"))
    client = HansardClient(cache_dir=cache_dir, transport=transport, sleep_s=0,
                           max_retries=2, backoff_base_s=0.001,
                           rate=TokenBucket(rate_per_sec=1000))
    with pytest.raises(httpx.HTTPStatusError):
        client.get_cached("enum/y.html", params={})


def test_429_triggers_retry_with_warning(cache_dir, caplog):
    """429 is retried (with backoff) and emits a warning so operators see throttling."""
    import logging
    import httpx
    from hansard.extract.client import TokenBucket
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(200, text="ok") if calls["n"] >= 2 else httpx.Response(429, text="slow down")

    transport = httpx.MockTransport(handler)
    client = HansardClient(cache_dir=cache_dir, transport=transport, sleep_s=0,
                           backoff_base_s=0.001,
                           rate=TokenBucket(rate_per_sec=1000))
    with caplog.at_level(logging.WARNING):
        out = client.get_cached("enum/z.html", params={})
    assert out == "ok"
    assert any("429" in r.getMessage() for r in caplog.records)


def test_429_honours_retry_after_header(cache_dir):
    """If 429 includes Retry-After, sleep that many seconds before retry."""
    import time as _time
    import httpx
    from hansard.extract.client import TokenBucket
    calls = {"n": 0, "first_t": None, "second_t": None}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            calls["first_t"] = _time.monotonic()
            return httpx.Response(429, text="slow down", headers={"Retry-After": "1"})
        calls["second_t"] = _time.monotonic()
        return httpx.Response(200, text="ok")

    transport = httpx.MockTransport(handler)
    client = HansardClient(cache_dir=cache_dir, transport=transport, sleep_s=0,
                           backoff_base_s=0.001,
                           rate=TokenBucket(rate_per_sec=1000))
    out = client.get_cached("enum/ra.html", params={})
    assert out == "ok"
    gap = calls["second_t"] - calls["first_t"]
    assert 0.9 < gap < 1.5, f"expected ~1s gap from Retry-After, got {gap:.3f}s"


def test_4xx_other_does_not_retry(cache_dir):
    """A 404 is permanent; client raises immediately without retry."""
    import httpx
    from hansard.extract.client import TokenBucket
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(404, text="not found")

    transport = httpx.MockTransport(handler)
    client = HansardClient(cache_dir=cache_dir, transport=transport, sleep_s=0,
                           max_retries=5, backoff_base_s=0.001,
                           rate=TokenBucket(rate_per_sec=1000))
    with pytest.raises(httpx.HTTPStatusError):
        client.get_cached("enum/missing.html", params={})
    assert calls["n"] == 1, f"expected 1 call (no retry on 404), got {calls['n']}"


def test_on_throttle_callback_fires_on_429(cache_dir):
    """The orchestrator hooks on_throttle to halve worker count; verify it fires."""
    import httpx
    from hansard.extract.client import TokenBucket
    fired: list[int] = []

    def handler(request):
        return httpx.Response(429, text="slow down")

    transport = httpx.MockTransport(handler)
    client = HansardClient(
        cache_dir=cache_dir, transport=transport, sleep_s=0,
        max_retries=0,
        backoff_base_s=0.001,
        rate=TokenBucket(rate_per_sec=1000),
        on_throttle=lambda: fired.append(1),
    )
    with pytest.raises(httpx.HTTPStatusError):
        client.get_cached("enum/q.html", params={})
    assert fired == [1], f"on_throttle should fire exactly once on 429, got {fired}"


def test_invalidate_date_removes_enum_and_detail_files(cache_dir):
    """invalidate_date(date) deletes enum/<date>_*.html and detail/<date>/*.html."""
    cache_dir.mkdir()
    (cache_dir / "enum").mkdir()
    (cache_dir / "enum" / "2024-08-14_p01.html").write_text("a")
    (cache_dir / "enum" / "2024-08-14_p02.html").write_text("b")
    (cache_dir / "enum" / "2024-08-15_p01.html").write_text("c")  # different date — must be kept
    (cache_dir / "detail" / "2024-08-14").mkdir(parents=True)
    (cache_dir / "detail" / "2024-08-14" / "001.html").write_text("x")
    (cache_dir / "detail" / "2024-08-15").mkdir()
    (cache_dir / "detail" / "2024-08-15" / "001.html").write_text("y")

    from datetime import date as date_t
    client = HansardClient(cache_dir=cache_dir, offline=True, sleep_s=0)
    client.invalidate_date(date_t(2024, 8, 14))

    assert not (cache_dir / "enum" / "2024-08-14_p01.html").exists()
    assert not (cache_dir / "enum" / "2024-08-14_p02.html").exists()
    assert (cache_dir / "enum" / "2024-08-15_p01.html").exists()
    assert not (cache_dir / "detail" / "2024-08-14").exists()
    assert (cache_dir / "detail" / "2024-08-15" / "001.html").exists()


def test_fetch_enum_page_subsequent_uses_path_template(cache_dir):
    """fetch_enum_page_subsequent fetches /isysquery/<uuid>/<start>-<end>/list/."""
    import httpx
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        return httpx.Response(200, text="<html>page2</html>")

    transport = httpx.MockTransport(handler)
    client = HansardClient(cache_dir=cache_dir, transport=transport, sleep_s=0,
                           rate=TokenBucket(rate_per_sec=1000))
    body = client.fetch_enum_page_subsequent(
        "enum/2024-08-14_p02.html", api_uuid="abc-uuid-123", start=11, end=20,
    )
    assert body == "<html>page2</html>"
    assert "/isysquery/abc-uuid-123/11-20/list/" in captured["url"]


def test_fetch_enum_page_subsequent_cache_hit(cache_dir):
    """Cache hit short-circuits, no network call."""
    cache_dir.mkdir()
    target = cache_dir / "enum" / "2024-08-14_p02.html"
    target.parent.mkdir(parents=True)
    target.write_text("<html>cached_page2</html>", encoding="utf-8")

    client = HansardClient(cache_dir=cache_dir, offline=True, sleep_s=0)
    body = client.fetch_enum_page_subsequent(
        "enum/2024-08-14_p02.html", api_uuid="any", start=11, end=20,
    )
    assert body == "<html>cached_page2</html>"


def test_fetch_detail_uses_detail_template(cache_dir):
    """fetch_detail fetches /isysquery/<uuid>/<n>/doc/."""
    import httpx
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        return httpx.Response(200, text="<html>detail</html>")

    transport = httpx.MockTransport(handler)
    client = HansardClient(cache_dir=cache_dir, transport=transport, sleep_s=0,
                           rate=TokenBucket(rate_per_sec=1000))
    body = client.fetch_detail("detail/2024-08-14/001.html", api_uuid="abc-uuid-123", api_doc_index=7)
    assert body == "<html>detail</html>"
    assert "/isysquery/abc-uuid-123/7/doc/" in captured["url"]
