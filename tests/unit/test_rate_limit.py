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
