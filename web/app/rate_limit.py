import time
from collections import defaultdict

_last: dict[str, float] = defaultdict(float)

def allow(ip: str, interval: float) -> bool:
    now = time.time()
    if now - _last[ip] < interval:
        return False
    _last[ip] = now
    return True


# --- token bucket (used by /mcp) ---------------------------------------------
# A min-interval limiter (allow() above) rejects the second request of every
# burst, and an MCP handshake IS a burst — initialize, notifications/initialized
# and tools/list arrive within milliseconds, which is how `claude mcp list`
# got 429'd by production on 2026-08-18. A token bucket admits short bursts
# while still capping the sustained rate.

_buckets: dict[str, tuple[float, float]] = {}  # key -> (tokens, last_ts)


def allow_burst(key: str, capacity: float = 10.0, refill_per_sec: float = 2.0,
                now: float | None = None) -> bool:
    """True if *key* may make a request. Burst up to *capacity*, then
    *refill_per_sec* sustained. *now* is injectable for tests."""
    ts = time.time() if now is None else now
    tokens, last = _buckets.get(key, (capacity, ts))
    tokens = min(capacity, tokens + max(0.0, ts - last) * refill_per_sec)
    if tokens >= 1.0:
        _buckets[key] = (tokens - 1.0, ts)
        return True
    _buckets[key] = (tokens, ts)
    return False


def client_key(headers, peer_host: str) -> str:
    """The real client identity behind the Cloudflare tunnel.

    The app sits behind cloudflared, so the socket peer is always localhost —
    keying on it would give every visitor on Earth one shared bucket. Cloudflare
    sets CF-Connecting-IP (authoritative); X-Forwarded-For's first hop is the
    fallback for any other proxy; the socket peer covers direct/local access.
    *headers* is any case-insensitive mapping (Starlette's request.headers).
    """
    cf = headers.get("cf-connecting-ip")
    if cf:
        return cf.strip()
    xff = headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return peer_host
