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
