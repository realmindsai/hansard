"""HTTP client with on-disk cache, rate limiter, and retries."""
from __future__ import annotations

import logging
import os
import shutil
import threading
import time
from collections.abc import Callable
from datetime import date
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)


class TokenBucket:
    """Thread-safe token-bucket rate limiter.

    consume() blocks until a token is available, then atomically
    deducts one. Intended to be shared across worker threads.
    """

    def __init__(self, rate_per_sec: float, capacity: float | None = None):
        self.rate = float(rate_per_sec)
        self.capacity = float(capacity if capacity is not None else rate_per_sec)
        self._tokens = self.capacity
        self._last_refill = time.monotonic()
        self._lock = threading.Lock()

    def consume(self, n: float = 1.0) -> None:
        while True:
            with self._lock:
                now = time.monotonic()
                self._tokens = min(
                    self.capacity,
                    self._tokens + (now - self._last_refill) * self.rate,
                )
                self._last_refill = now
                if self._tokens >= n:
                    self._tokens -= n
                    return
                wait = (n - self._tokens) / self.rate
            time.sleep(wait)


class HansardClient:
    """HTTP client over the Vic Parliament Hansard search API.

    All responses cached to disk under ``cache_dir`` keyed by caller-supplied
    relative paths (``"enum/2024-08-14_p01.html"`` etc.). Cache hits never
    touch the network or consume rate-limit tokens. Cache writes are atomic
    (tmp + rename) so a crash mid-write never leaves a half-file.

    Pass ``offline=True`` to forbid all network calls — used by tests that
    assert cache-only behaviour, and by callers that want to fail loudly
    rather than fetch.
    """

    BASE_URL = "https://hansard.parliament.vic.gov.au/search"
    DETAIL_URL_TEMPLATE = "https://hansard.parliament.vic.gov.au/isysquery/{uuid}/{n}/doc/"
    ENUM_PAGE_URL_TEMPLATE = "https://hansard.parliament.vic.gov.au/isysquery/{uuid}/{start}-{end}/list/"
    DEFAULT_USER_AGENT = "hansard-extract/1.0 (dewoller@gmail.com)"

    def __init__(
        self,
        cache_dir: Path,
        sleep_s: float = 1.0,
        timeout_s: float = 30.0,
        transport: httpx.BaseTransport | None = None,
        offline: bool = False,
        user_agent: str = DEFAULT_USER_AGENT,
        rate: TokenBucket | None = None,
        max_retries: int = 3,
        backoff_base_s: float = 1.0,
        on_throttle: Callable[[], None] | None = None,
    ):
        self.cache_dir = Path(cache_dir).resolve()
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.sleep_s = sleep_s
        self.timeout_s = timeout_s
        self.user_agent = user_agent
        self.rate = rate or TokenBucket(rate_per_sec=5.0)
        self.offline = offline
        self.max_retries = max_retries
        self.backoff_base_s = backoff_base_s
        self.on_throttle = on_throttle
        self._explicit_transport = transport
        self._client: httpx.Client | None = None
        self._cleanup_stale_tmp()

    def _cleanup_stale_tmp(self) -> None:
        """Remove any *.tmp files left over from a crashed prior run."""
        for tmp in self.cache_dir.rglob("*.tmp"):
            try:
                tmp.unlink()
                logger.warning("removed stale cache tmpfile: %s", tmp)
            except OSError:
                pass

    def _ensure_client(self) -> httpx.Client:
        if self._client is None:
            kwargs: dict = {"headers": {"User-Agent": self.user_agent}, "timeout": self.timeout_s}
            if self._explicit_transport is not None:
                kwargs["transport"] = self._explicit_transport
            self._client = httpx.Client(**kwargs)
        return self._client

    def _resolve_cache_target(self, cache_key: str) -> Path:
        """Join cache_key onto cache_dir and verify the result stays inside."""
        target = (self.cache_dir / cache_key).resolve()
        try:
            target.relative_to(self.cache_dir)
        except ValueError:
            raise ValueError(f"cache_key {cache_key!r} resolves outside cache_dir")
        return target

    @staticmethod
    def _is_retryable(exc: Exception) -> bool:
        if isinstance(exc, httpx.TransportError):
            return True
        if isinstance(exc, httpx.HTTPStatusError):
            code = exc.response.status_code
            return code == 429 or code >= 500
        return False

    def _fetch_url_with_retry(self, url: str, params: dict | None = None) -> str:
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                self.rate.consume()
                client = self._ensure_client()
                r = client.get(url, params=params or {})
                if r.status_code == 429:
                    logger.warning(
                        "429 on attempt %d for %s", attempt + 1, url
                    )
                    if self.on_throttle is not None:
                        self.on_throttle()
                    raise httpx.HTTPStatusError(
                        "rate limited", request=r.request, response=r
                    )
                r.raise_for_status()
                return r.text
            except (httpx.TransportError, httpx.HTTPStatusError) as e:
                last_exc = e
                if not self._is_retryable(e):
                    raise
                if attempt < self.max_retries:
                    wait = self.backoff_base_s * (2 ** attempt)
                    if isinstance(e, httpx.HTTPStatusError):
                        ra = e.response.headers.get("Retry-After")
                        if ra and ra.isdigit():
                            wait = float(ra)
                    time.sleep(wait)
                    continue
                raise
        assert last_exc is not None  # unreachable
        raise last_exc

    def get_cached(self, cache_key: str, params: dict) -> str:
        target = self._resolve_cache_target(cache_key)
        if target.exists():
            return target.read_text("utf-8", errors="replace")
        if self.offline:
            raise RuntimeError(f"cache miss for {cache_key} and offline=True")
        target.parent.mkdir(parents=True, exist_ok=True)
        body = self._fetch_url_with_retry(self.BASE_URL, params)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(body, encoding="utf-8")
        os.replace(tmp, target)
        if self.sleep_s > 0:
            time.sleep(self.sleep_s)
        return body

    def fetch_enum_page_subsequent(
        self, cache_key: str, api_uuid: str, start: int, end: int
    ) -> str:
        """Fetch a path-based pagination page (strategy A from the probe).

        Used by the orchestrator for pages 2+ of a day's enumeration.
        Page 1 still uses get_cached() against /search; pages 2+ use this.
        """
        target = self._resolve_cache_target(cache_key)
        if target.exists():
            return target.read_text("utf-8", errors="replace")
        if self.offline:
            raise RuntimeError(f"cache miss for {cache_key} and offline=True")
        target.parent.mkdir(parents=True, exist_ok=True)
        url = self.ENUM_PAGE_URL_TEMPLATE.format(uuid=api_uuid, start=start, end=end)
        body = self._fetch_url_with_retry(url)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(body, encoding="utf-8")
        os.replace(tmp, target)
        if self.sleep_s > 0:
            time.sleep(self.sleep_s)
        return body

    def fetch_detail(self, cache_key: str, api_uuid: str, api_doc_index: int) -> str:
        """Fetch a /isysquery/<uuid>/<n>/doc/ detail page.

        Same cache + retry semantics as get_cached, but uses DETAIL_URL_TEMPLATE
        instead of BASE_URL.
        """
        target = self._resolve_cache_target(cache_key)
        if target.exists():
            return target.read_text("utf-8", errors="replace")
        if self.offline:
            raise RuntimeError(f"cache miss for {cache_key} and offline=True")
        target.parent.mkdir(parents=True, exist_ok=True)
        url = self.DETAIL_URL_TEMPLATE.format(uuid=api_uuid, n=api_doc_index)
        body = self._fetch_url_with_retry(url)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(body, encoding="utf-8")
        os.replace(tmp, target)
        if self.sleep_s > 0:
            time.sleep(self.sleep_s)
        return body

    def invalidate_date(self, sitting_date: date) -> None:
        """Remove all cached enum + detail files for a sitting date.

        After this, the next get_cached() for that date will hit the network.
        """
        iso = sitting_date.isoformat()
        enum_dir = self.cache_dir / "enum"
        if enum_dir.is_dir():
            for f in enum_dir.glob(f"{iso}_*.html"):
                f.unlink()
        detail_day = self.cache_dir / "detail" / iso
        if detail_day.is_dir():
            shutil.rmtree(detail_day)

    def close(self) -> None:
        """Close the underlying httpx.Client connection pool, if instantiated."""
        if self._client is not None:
            self._client.close()
            self._client = None

    def __enter__(self) -> "HansardClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
