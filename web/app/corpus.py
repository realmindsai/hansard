"""Single source of truth for corpus-wide numbers shown in the UI.

The homepage previously displayed three different member counts — 663 in the
masthead, "193 indexed" above the members table, and roughly 200 rows in the
table itself — plus a hardcoded "94,000+ speeches" and "Est. 1856 / 170 years of
record" beside "Victorian Hansard from 2018" (hansard-zlb, hansard-ux0).

Every one of those was either hardcoded or scoped differently from its label. So
all of them now come from here, derived from the database, with the scope stated
in the label rather than left for the reader to guess.
"""
from __future__ import annotations

import logging
import time

from .db import get_conn

logger = logging.getLogger("hansard.corpus")

# The corpus changes at most once per extraction run, so a short TTL is plenty
# and keeps the masthead off the hot path of every request.
_TTL_SECONDS = 300
_cache: dict | None = None
_cached_at: float = 0.0

_STATS_SQL = """
SELECT
    (SELECT count(*) FROM speeches)                                  AS speech_count,
    (SELECT count(*) FROM speakers)                                  AS member_count,
    (SELECT min(date) FROM speeches WHERE date <> '')                AS coverage_start,
    (SELECT max(date) FROM speeches WHERE date <> '')                AS coverage_end,
    (SELECT count(DISTINCT date) FROM speeches WHERE date <> '')     AS sitting_days,
    (SELECT max(fetched_at) FROM speeches)                           AS last_updated
"""

# Used when the database is unreachable. Deliberately None rather than a
# plausible-looking number: a wrong count is what this module exists to fix, so
# templates render an em dash instead of inventing one.
_EMPTY = {
    "speech_count": None, "member_count": None,
    "coverage_start": None, "coverage_end": None,
    "sitting_days": None, "last_updated": None,
}


def corpus_stats(force: bool = False) -> dict:
    """Return corpus counts and coverage window, cached for _TTL_SECONDS."""
    global _cache, _cached_at
    now = time.monotonic()
    if not force and _cache is not None and (now - _cached_at) < _TTL_SECONDS:
        return _cache
    try:
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(_STATS_SQL)
                columns = [d[0] for d in cur.description]
                stats = dict(zip(columns, cur.fetchone()))
    except Exception:
        # The masthead must not be able to 500 the whole site.
        logger.exception("corpus_stats query failed; rendering without counts")
        stats = dict(_EMPTY)
    _cache, _cached_at = stats, now
    return stats


def reset_cache() -> None:
    """Drop the cache (used by tests)."""
    global _cache, _cached_at
    _cache, _cached_at = None, 0.0


def coverage_sentence(stats: dict | None = None) -> str:
    """One sentence describing what is actually searchable.

    Used identically on the homepage and the Ask page so the two can never
    contradict each other, and derived from the data so it cannot go stale.
    """
    stats = stats or corpus_stats()
    from .display import human_date

    start, end = stats.get("coverage_start"), stats.get("coverage_end")
    if not start or not end:
        return "Coverage window unavailable."
    return (
        f"Searchable record covers {human_date(start)} to {human_date(end)}. "
        "Earlier debates are not in this index."
    )
