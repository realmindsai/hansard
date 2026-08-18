import time
from collections import defaultdict

_last: dict[str, float] = defaultdict(float)

# Same unbounded shape the token buckets below had: one entry per client IP,
# never reclaimed — and because this is a defaultdict, even a REJECTED request
# mints an entry. Sweeping on insert is behaviour-preserving here too: an entry
# idle this long is already well past its interval, so the client would have
# been allowed whether the entry survived or not.
_LAST_IDLE_MULTIPLE = 10.0


def _evict_stale_last(now: float, interval: float) -> None:
    if interval <= 0:
        return
    idle_max = _LAST_IDLE_MULTIPLE * interval
    for k, last in list(_last.items()):
        if now - last > idle_max:
            del _last[k]


def allow(ip: str, interval: float, now: float | None = None) -> bool:
    """True if *ip* may make a request now. *now* is injectable for tests,
    matching allow_burst below."""
    now = time.time() if now is None else now
    _evict_stale_last(now, interval)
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

# The bucket dict is keyed on client IP and lives for the process's lifetime,
# so left alone it grows by one entry per distinct visitor and never shrinks.
# Sweeping on insert is safe *because* an entry idle for this long has already
# refilled to full capacity — dropping it and re-creating it at full capacity
# are the same thing, so eviction can never hand out tokens a client hadn't
# earned back anyway.
_BUCKET_IDLE_MULTIPLE = 10.0


def _evict_idle(now: float, capacity: float, refill_per_sec: float) -> None:
    if refill_per_sec <= 0:
        return
    idle_max = _BUCKET_IDLE_MULTIPLE * (capacity / refill_per_sec)
    for k, (_, last) in list(_buckets.items()):
        if now - last > idle_max:
            del _buckets[k]


def allow_burst(key: str, capacity: float = 10.0, refill_per_sec: float = 2.0,
                now: float | None = None) -> bool:
    """True if *key* may make a request. Burst up to *capacity*, then
    *refill_per_sec* sustained. *now* is injectable for tests."""
    ts = time.time() if now is None else now
    _evict_idle(ts, capacity, refill_per_sec)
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
