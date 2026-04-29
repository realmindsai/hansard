"""Postgres reads/writes for the extraction pipeline. The only Pg-aware module."""
from __future__ import annotations

import os
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

import psycopg2
import psycopg2.extras

from .models import SpeechRef, SpeechDetail

DEFAULT_DSN = "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev"


@contextmanager
def open_db(dsn: str | None = None) -> Iterator[psycopg2.extensions.connection]:
    """Open a Postgres connection (DSN from arg, env HANSARD_PG_DSN, or default)."""
    dsn = dsn or os.environ.get("HANSARD_PG_DSN", DEFAULT_DSN)
    conn = psycopg2.connect(dsn)
    try:
        yield conn
    finally:
        conn.close()


_UPSERT_SQL = """
INSERT INTO speeches (
    speaker, text, date, section_header, filename, sequence_id,
    api_uuid, api_doc_index, speaker_formal, speaker_party, speaker_electorate,
    house, time_of_day, activity_type, debate_title, external_url, pdf_url,
    raw_html_path, fetched_at, source_method
) VALUES (
    %(speaker)s, %(text)s, %(date)s, %(section_header)s, %(filename)s, %(sequence_id)s,
    %(api_uuid)s, %(api_doc_index)s, %(speaker_formal)s, %(speaker_party)s, %(speaker_electorate)s,
    %(house)s, %(time_of_day)s, %(activity_type)s, %(debate_title)s, %(external_url)s, %(pdf_url)s,
    %(raw_html_path)s, %(fetched_at)s, 'api'
)
ON CONFLICT (date, sequence_id) WHERE source_method = 'api'
DO UPDATE SET
    speaker = EXCLUDED.speaker, text = EXCLUDED.text,
    section_header = EXCLUDED.section_header, filename = EXCLUDED.filename,
    api_uuid = EXCLUDED.api_uuid, api_doc_index = EXCLUDED.api_doc_index,
    speaker_formal = EXCLUDED.speaker_formal, speaker_party = EXCLUDED.speaker_party,
    speaker_electorate = EXCLUDED.speaker_electorate, house = EXCLUDED.house,
    time_of_day = EXCLUDED.time_of_day, activity_type = EXCLUDED.activity_type,
    debate_title = EXCLUDED.debate_title, external_url = EXCLUDED.external_url,
    pdf_url = EXCLUDED.pdf_url, raw_html_path = EXCLUDED.raw_html_path,
    fetched_at = EXCLUDED.fetched_at;
"""


def upsert_speech(conn, ref: SpeechRef, detail: SpeechDetail, *, raw_html_path: str) -> None:
    """Insert or update one speech. Idempotent on (date, sequence_id) for source_method='api'.

    Does NOT commit. The caller owns the transaction boundary.
    """
    external_url = (
        f"https://hansard.parliament.vic.gov.au/isysquery/{ref.api_uuid}/{ref.api_doc_index}/doc/"
    )
    # filename is used as a URL segment in /debate/{filename}/{section} — must NOT
    # contain slashes. Store a stable, slash-free identifier built from the sitting
    # date and per-speech sequence id. The original cache path is preserved in
    # raw_html_path for audit/reproducibility.
    filename = f"{ref.sitting_date.isoformat()}_{ref.sequence_id}"
    params = {
        "speaker": ref.speaker_name,
        "text": detail.body_text,
        "date": ref.sitting_date.isoformat(),
        "section_header": ref.debate_title,
        "filename": filename,
        "sequence_id": ref.sequence_id,
        "api_uuid": ref.api_uuid,
        "api_doc_index": ref.api_doc_index,
        "speaker_formal": detail.speaker_formal,
        "speaker_party": ref.speaker_party,
        "speaker_electorate": detail.speaker_electorate,
        "house": ref.house,
        "time_of_day": detail.time_of_day,
        "activity_type": ref.activity_type,
        "debate_title": ref.debate_title,
        "external_url": external_url,
        "pdf_url": ref.pdf_url,
        "raw_html_path": raw_html_path,
        "fetched_at": datetime.now(timezone.utc),
    }
    with conn.cursor() as cur:
        cur.execute(_UPSERT_SQL, params)


from datetime import date as date_t
from typing import List


def log_attempt_started(conn, sitting_date: date_t, *, pages_total: int) -> None:
    """Mark a sitting date as in-progress. Does NOT commit; caller owns the txn."""
    sql = """
    INSERT INTO extraction_log (sitting_date, enumerated_at, pages_total, completed,
                                last_attempt_at, attempt_count)
    VALUES (%s, now(), %s, false, now(), 1)
    ON CONFLICT (sitting_date) DO UPDATE SET
        enumerated_at = now(),
        pages_total = EXCLUDED.pages_total,
        last_attempt_at = now(),
        attempt_count = extraction_log.attempt_count + 1,
        last_error = NULL
    """
    with conn.cursor() as cur:
        cur.execute(sql, (sitting_date, pages_total))


def log_attempt_completed(conn, sitting_date: date_t, *, speech_count: int, detail_fetched: int) -> None:
    """Mark complete. Does NOT commit."""
    sql = """
    INSERT INTO extraction_log (sitting_date, enumerated_at, speech_count, detail_fetched,
                                completed, last_attempt_at, attempt_count, last_error)
    VALUES (%s, now(), %s, %s, true, now(), 1, NULL)
    ON CONFLICT (sitting_date) DO UPDATE SET
        speech_count = EXCLUDED.speech_count,
        detail_fetched = EXCLUDED.detail_fetched,
        completed = true,
        last_attempt_at = now(),
        last_error = NULL
    """
    with conn.cursor() as cur:
        cur.execute(sql, (sitting_date, speech_count, detail_fetched))


def log_attempt_failed(conn, sitting_date: date_t, error: str) -> None:
    """Record a failure. Does NOT commit."""
    sql = """
    INSERT INTO extraction_log (sitting_date, last_error, last_attempt_at, completed, attempt_count)
    VALUES (%s, %s, now(), false, 1)
    ON CONFLICT (sitting_date) DO UPDATE SET
        last_error = EXCLUDED.last_error,
        last_attempt_at = now(),
        attempt_count = extraction_log.attempt_count + 1
    """
    with conn.cursor() as cur:
        cur.execute(sql, (sitting_date, error[:8000]))


def pending_dates(conn, *, since: date_t, until: date_t) -> List[date_t]:
    """Return dates in [since, until] that are NOT marked completed.

    Includes dates with no row in extraction_log at all (so first runs see them).
    """
    sql = """
    WITH days AS (
        SELECT generate_series(%s::date, %s::date, '1 day')::date AS d
    )
    SELECT days.d
    FROM days
    LEFT JOIN extraction_log el ON el.sitting_date = days.d
    WHERE COALESCE(el.completed, false) = false
    ORDER BY days.d
    """
    with conn.cursor() as cur:
        cur.execute(sql, (since, until))
        return [row[0] for row in cur.fetchall()]


_REBUILD_SPEAKERS_SQL = """
TRUNCATE speakers;
INSERT INTO speakers (name, formal_name, party, electorate, houses,
                     first_seen, last_seen, speech_count)
SELECT
    lower(trim(speaker)) AS name,
    -- pick the most recent formal_name observed
    (array_agg(speaker_formal ORDER BY date DESC NULLS LAST)
        FILTER (WHERE speaker_formal IS NOT NULL AND speaker_formal <> ''))[1] AS formal_name,
    -- mode of party
    (array_agg(speaker_party ORDER BY date DESC NULLS LAST)
        FILTER (WHERE speaker_party IS NOT NULL AND speaker_party <> ''))[1] AS party,
    (array_agg(speaker_electorate ORDER BY date DESC NULLS LAST)
        FILTER (WHERE speaker_electorate IS NOT NULL AND speaker_electorate <> ''))[1] AS electorate,
    array_agg(DISTINCT house) FILTER (WHERE house IS NOT NULL AND house <> '') AS houses,
    min(date) AS first_seen,
    max(date) AS last_seen,
    count(*) AS speech_count
FROM speeches
WHERE source_method = 'api'
  AND speaker IS NOT NULL AND trim(speaker) <> ''
GROUP BY lower(trim(speaker));
"""


def rebuild_speakers(conn) -> int:
    """Wipe and rebuild the speakers table from speeches aggregation. Returns row count.

    Does NOT commit. The caller owns the transaction boundary.
    """
    with conn.cursor() as cur:
        cur.execute(_REBUILD_SPEAKERS_SQL)
        cur.execute("SELECT count(*) FROM speakers")
        n = cur.fetchone()[0]
    return n
