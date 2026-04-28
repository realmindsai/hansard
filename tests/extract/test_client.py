"""HansardClient tests: rate limiter, cache, fetch, retries."""
import time

from hansard.extract.client import TokenBucket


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
