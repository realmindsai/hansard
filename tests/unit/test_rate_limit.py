"""Unit tests for web/app/rate_limit.py — pure logic, injected clock.

The MCP endpoint needs burst tolerance: a client handshake (initialize,
initialized, tools/list) arrives as one burst, and the original min-interval
limiter 429'd the second request of every legitimate connection — which is
exactly how `claude mcp list` failed against production on 2026-08-18.
"""
from web.app import rate_limit


class TestAllowBurst:
    def setup_method(self):
        rate_limit._buckets.clear()

    def test_burst_up_to_capacity_passes(self):
        t = 1000.0
        results = [rate_limit.allow_burst("k", capacity=10, refill_per_sec=2,
                                          now=t) for _ in range(10)]
        assert all(results), "a handshake burst within capacity must pass"

    def test_exhausted_bucket_rejects(self):
        t = 1000.0
        for _ in range(10):
            rate_limit.allow_burst("k", capacity=10, refill_per_sec=2, now=t)
        assert not rate_limit.allow_burst("k", capacity=10, refill_per_sec=2,
                                          now=t)

    def test_refill_restores_tokens(self):
        t = 1000.0
        for _ in range(10):
            rate_limit.allow_burst("k", capacity=10, refill_per_sec=2, now=t)
        assert not rate_limit.allow_burst("k", capacity=10, refill_per_sec=2,
                                          now=t)
        assert rate_limit.allow_burst("k", capacity=10, refill_per_sec=2,
                                      now=t + 1.0)  # 2 tokens refilled

    def test_keys_are_independent(self):
        t = 1000.0
        for _ in range(10):
            rate_limit.allow_burst("a", capacity=10, refill_per_sec=2, now=t)
        assert rate_limit.allow_burst("b", capacity=10, refill_per_sec=2, now=t)

    def test_tokens_never_exceed_capacity(self):
        t = 1000.0
        rate_limit.allow_burst("k", capacity=10, refill_per_sec=2, now=t)
        # a long quiet period must not bank more than `capacity` tokens
        for i in range(10):
            assert rate_limit.allow_burst("k", capacity=10, refill_per_sec=2,
                                          now=t + 3600 + i * 0.001)
        assert not rate_limit.allow_burst("k", capacity=10, refill_per_sec=2,
                                          now=t + 3600.02)


class TestClientKey:
    def test_prefers_cf_connecting_ip(self):
        headers = {"cf-connecting-ip": "1.2.3.4",
                   "x-forwarded-for": "5.6.7.8, 9.9.9.9"}
        assert rate_limit.client_key(headers, "127.0.0.1") == "1.2.3.4"

    def test_falls_back_to_first_xff_hop(self):
        headers = {"x-forwarded-for": "5.6.7.8, 9.9.9.9"}
        assert rate_limit.client_key(headers, "127.0.0.1") == "5.6.7.8"

    def test_falls_back_to_peer(self):
        assert rate_limit.client_key({}, "10.0.0.1") == "10.0.0.1"


class TestBucketEviction:
    """The bucket dict is process-global and keyed on client IP, so without a
    sweep it grows once per distinct visitor and never shrinks. Eviction is
    behaviour-preserving: an entry idle long enough to be dropped had refilled
    to full capacity anyway, so a re-arriving client starts from a full bucket
    either way."""

    def setup_method(self):
        rate_limit._buckets.clear()

    def test_idle_entries_are_evicted_on_insert(self):
        t = 1000.0
        rate_limit.allow_burst("stale", capacity=10, refill_per_sec=2, now=t)
        assert "stale" in rate_limit._buckets
        # capacity/refill = 5s to refill fully; the sweep drops entries idle
        # more than 10x that.
        rate_limit.allow_burst("fresh", capacity=10, refill_per_sec=2,
                               now=t + 51.0)
        assert "stale" not in rate_limit._buckets
        assert "fresh" in rate_limit._buckets

    def test_active_entries_survive_the_sweep(self):
        t = 1000.0
        rate_limit.allow_burst("busy", capacity=10, refill_per_sec=2, now=t)
        rate_limit.allow_burst("other", capacity=10, refill_per_sec=2,
                               now=t + 1.0)
        assert "busy" in rate_limit._buckets

    def test_eviction_does_not_hand_out_free_tokens(self):
        """An evicted key must not be a way to reset a still-exhausted bucket."""
        t = 1000.0
        for _ in range(10):
            rate_limit.allow_burst("k", capacity=10, refill_per_sec=2, now=t)
        assert not rate_limit.allow_burst("k", capacity=10, refill_per_sec=2,
                                          now=t)
        # 1 second later the bucket has 2 tokens, not 10, and is not evicted.
        assert rate_limit.allow_burst("k", capacity=10, refill_per_sec=2,
                                      now=t + 1.0)
        assert rate_limit.allow_burst("k", capacity=10, refill_per_sec=2,
                                      now=t + 1.0)
        assert not rate_limit.allow_burst("k", capacity=10, refill_per_sec=2,
                                          now=t + 1.0)


class TestLastSeenEviction:
    """`_last` (the /ask min-interval limiter) has the same unbounded shape
    `_buckets` had: one entry per client IP, kept for the process's lifetime.
    It is a defaultdict, so even a REJECTED request mints an entry."""

    def setup_method(self):
        rate_limit._last.clear()

    def test_idle_entries_are_evicted_on_insert(self):
        t = 1000.0
        assert rate_limit.allow("stale", 5.0, now=t)
        assert "stale" in rate_limit._last
        # the sweep drops entries idle more than 10x the interval
        assert rate_limit.allow("fresh", 5.0, now=t + 51.0)
        assert "stale" not in rate_limit._last
        assert "fresh" in rate_limit._last

    def test_recent_entries_survive_the_sweep(self):
        t = 1000.0
        rate_limit.allow("busy", 5.0, now=t)
        rate_limit.allow("other", 5.0, now=t + 1.0)
        assert "busy" in rate_limit._last

    def test_eviction_does_not_weaken_the_limit(self):
        """Behaviour-preserving: an evicted client was already past its
        interval and would have been allowed anyway. A client still inside
        its interval must never be evicted and let straight through."""
        t = 1000.0
        assert rate_limit.allow("k", 5.0, now=t)
        assert not rate_limit.allow("k", 5.0, now=t + 1.0)
        assert "k" in rate_limit._last
        assert rate_limit.allow("k", 5.0, now=t + 6.0)

    def test_rejected_requests_do_not_leak_entries_forever(self):
        t = 1000.0
        for i in range(50):
            rate_limit.allow(f"ip{i}", 5.0, now=t)
        rate_limit.allow("later", 5.0, now=t + 100.0)
        assert len(rate_limit._last) == 1
