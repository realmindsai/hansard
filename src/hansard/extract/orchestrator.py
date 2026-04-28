"""Day-by-day extraction loop with resume."""
from __future__ import annotations

import calendar
import logging
import math
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date as date_t
from typing import List

from .client import HansardClient
from .parser import parse_enum_page, parse_detail_page, parse_total_result_count
from .store import (
    log_attempt_started, log_attempt_completed, log_attempt_failed,
    pending_dates, upsert_speech,
)
from .models import SpeechRef

logger = logging.getLogger(__name__)


def _enum_params(sitting_date: date_t, batch_size: int) -> dict:
    """Build query params for the FIRST enum page request.

    Subsequent pages (page > 1) use Strategy A — path-based pagination
    via ENUM_PAGE_URL_TEMPLATE, NOT a query-param. Page 1 always uses /search.
    """
    return {
        "IW_DATABASE": "*",
        "IW_FILTER_CATEGORY_LIKE": "59;60",
        "IW_FIELD_ADVANCE_AND": "the",  # near-universal token per probe findings
        "IW_FIELD_IN_SittingYear": str(sitting_date.year),
        "IW_FIELD_IN_SittingMonth": calendar.month_name[sitting_date.month],
        "IW_FIELD_IN_SittingDay": str(sitting_date.day),
        "IW_BATCHSIZE": str(batch_size),
    }


def extract_one_day(
    *,
    client: HansardClient,
    conn,
    sitting_date: date_t,
    batch_size: int = 100,
    detail_workers: int = 5,
    min_parse_rate: float = 0.8,
) -> int:
    """Enumerate, fetch, parse, upsert all speeches for one sitting date.

    Returns the number of speeches successfully upserted. Marks extraction_log
    complete on success, or failed (with error text) on any unrecoverable error.

    Caller owns the transaction. extract_one_day calls store helpers but never
    commits; caller (typically extract_range or the CLI) must commit at the
    appropriate boundary.

    min_parse_rate: per-day parse-success threshold. Set via HANSARD_MIN_PARSE_RATE env var.
    """
    iso = sitting_date.isoformat()

    # 1. Enumerate page 1 to discover total result count.
    try:
        page1_html = client.get_cached(
            f"enum/{iso}_p01.html",
            params=_enum_params(sitting_date, batch_size),
        )
    except Exception as e:
        log_attempt_failed(conn, sitting_date, f"enum_page1: {e}")
        raise

    total = parse_total_result_count(page1_html)
    if total == 0:
        # Non-sitting day; mark complete with zero count so we never re-fetch.
        log_attempt_completed(conn, sitting_date, speech_count=0, detail_fetched=0)
        logger.info("%s: no results; marked as non-sitting day", iso)
        return 0

    pages_total = max(1, math.ceil(total / batch_size))
    log_attempt_started(conn, sitting_date, pages_total=pages_total)

    refs: List[SpeechRef] = list(
        parse_enum_page(page1_html, sitting_date, starting_sequence_id=1)
    )

    # Capture the session UUID from page 1's HTML for path-based pagination.
    m = re.search(r"isysquery/([a-f0-9-]+)", page1_html)
    session_uuid = m.group(1) if m else ""

    # 2. Enumerate remaining pages via path-based form: /isysquery/<uuid>/<start>-<end>/list/
    for page in range(2, pages_total + 1):
        if not session_uuid:
            log_attempt_failed(conn, sitting_date, "no session_uuid found in page-1 HTML")
            raise RuntimeError(f"{iso}: no session_uuid in page-1 HTML, cannot paginate")
        cache_key = f"enum/{iso}_p{page:02d}.html"
        start = (page - 1) * batch_size + 1
        end = page * batch_size
        page_html = client.fetch_enum_page_subsequent(
            cache_key, api_uuid=session_uuid, start=start, end=end
        )
        refs.extend(parse_enum_page(
            page_html, sitting_date, starting_sequence_id=len(refs) + 1
        ))

    # 3. Parallel detail fetches.
    def fetch_one(ref: SpeechRef):
        cache_key = f"detail/{iso}/{ref.sequence_id:03d}.html"
        return ref, client.fetch_detail(cache_key, ref.api_uuid, ref.api_doc_index)

    successes = 0
    failures: list[tuple[SpeechRef, Exception]] = []
    with ThreadPoolExecutor(max_workers=detail_workers) as pool:
        futures = {pool.submit(fetch_one, r): r for r in refs}
        for fut in as_completed(futures):
            try:
                ref, html = fut.result()
                detail = parse_detail_page(html)
                upsert_speech(conn, ref, detail,
                              raw_html_path=f"detail/{iso}/{ref.sequence_id:03d}.html")
                successes += 1
            except Exception as e:
                failures.append((futures[fut], e))
                logger.warning("%s seq=%d failed: %s", iso, futures[fut].sequence_id, e)

    rate = successes / len(refs) if refs else 1.0
    if rate < min_parse_rate:
        msg = (f"parse-success rate {rate:.2%} below threshold "
               f"{min_parse_rate:.2%}; {len(failures)} failures")
        log_attempt_failed(conn, sitting_date, msg)
        raise RuntimeError(msg)

    log_attempt_completed(conn, sitting_date, speech_count=len(refs), detail_fetched=successes)
    return successes


def extract_range(
    *, client: HansardClient, conn, since: date_t, until: date_t,
    batch_size: int = 100, detail_workers: int = 5, min_parse_rate: float = 0.8,
) -> dict[date_t, int]:
    """Extract all pending sitting days in [since, until]. Returns {date: speech_count}.

    Skips days already marked completed in extraction_log. Each day is committed
    atomically: success → all the day's speech upserts + log_attempt_completed
    commit together; failure → rollback partial state, then commit a fresh
    log_attempt_failed so the failure is durable for resume on the next run.
    The loop continues past per-day failures so one bad day doesn't block 2,500.
    """
    pending = pending_dates(conn, since=since, until=until)
    out: dict[date_t, int] = {}
    for d in pending:
        try:
            out[d] = extract_one_day(
                client=client, conn=conn, sitting_date=d,
                batch_size=batch_size, detail_workers=detail_workers,
                min_parse_rate=min_parse_rate,
            )
            conn.commit()
        except Exception as e:
            conn.rollback()
            # Re-record the failure in a fresh transaction so it's durable for resume.
            try:
                from .store import log_attempt_failed
                log_attempt_failed(conn, d, str(e)[:8000])
                conn.commit()
            except Exception as inner:
                conn.rollback()
                logger.error("%s: failed to record failure: %s", d.isoformat(), inner)
            logger.error("%s: extraction failed: %s", d.isoformat(), e)
            continue
    return out
