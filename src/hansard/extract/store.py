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


# One row per (raw spelling, party code). Grouping is deliberately left RAW here
# — collapsing spelling variants is done in Python by hansard.names.merge_speakers,
# where it is unit-tested and where the party timeline is built at the same time.
# Doing it in SQL previously grouped on lower(trim(speaker)), which made every
# spelling variant a separate person; see web/db/migrations/003_speaker_identity.sql.
_SPEAKER_VARIANTS_SQL = """
SELECT
    trim(speaker)                AS speaker,
    nullif(trim(coalesce(speaker_party, '')), '')      AS party,
    nullif(trim(coalesce(speaker_electorate, '')), '') AS electorate,
    nullif(trim(coalesce(house, '')), '')              AS house,
    min(date) AS first_seen,
    max(date) AS last_seen,
    count(*)  AS n
FROM speeches
WHERE source_method = 'api'
  AND speaker IS NOT NULL AND trim(speaker) <> ''
GROUP BY 1, 2, 3, 4;
"""

# Distinct (speaker, sitting day) pairs — the denominator for the per-sitting-day
# rate. Folded onto the canonical key in Python so one day spoken under two
# spellings counts once.
_SITTING_DAYS_SQL = """
SELECT trim(speaker) AS speaker, date
FROM speeches
WHERE source_method = 'api'
  AND speaker IS NOT NULL AND trim(speaker) <> ''
  AND date IS NOT NULL AND date <> ''
GROUP BY 1, 2;
"""

# Every day either chamber sat, regardless of who spoke — the denominator for
# the honest per-sitting-day rate (hansard-t4). house is grouped in, not just
# selected, so DISTINCT-by-construction (GROUP BY) rather than needing a
# separate dedup pass in Python.
_HOUSE_DAYS_SQL = """
SELECT nullif(trim(coalesce(house, '')), '') AS house, date
FROM speeches
WHERE source_method = 'api' AND date IS NOT NULL AND date <> ''
GROUP BY 1, 2;
"""

# Precomputed per-year speech counts (speaker_year_counts) — replaces the
# per-request GROUP BY the homepage sparklines used to run. Grouped on raw
# speaker here; folded onto the canonical key in Python below.
_YEAR_COUNTS_SQL = """
SELECT trim(speaker) AS speaker, left(date, 4)::int AS year, count(*) AS n
FROM speeches
WHERE source_method = 'api' AND speaker IS NOT NULL AND trim(speaker) <> ''
  AND date IS NOT NULL AND date <> ''
GROUP BY 1, 2;
"""

_INSERT_SPEAKER_SQL = """
INSERT INTO speakers (name, display_name, party, electorate, houses,
                      first_seen, last_seen, speech_count,
                      sitting_days, house_sitting_days, speeches_per_sitting_day,
                      is_current, portrait, pov_url)
VALUES (%(name)s, %(display_name)s, %(party)s, %(electorate)s, %(houses)s,
        %(first_seen)s, %(last_seen)s, %(speech_count)s,
        %(sitting_days)s, %(house_sitting_days)s, %(speeches_per_sitting_day)s,
        %(is_current)s, %(portrait)s, %(pov_url)s);
"""

_INSERT_PARTY_SQL = """
INSERT INTO speaker_parties (name, party, first_seen, last_seen, speech_count)
VALUES (%(name)s, %(party)s, %(first_seen)s, %(last_seen)s, %(speech_count)s);
"""

_INSERT_YEAR_COUNTS_SQL = """
INSERT INTO speaker_year_counts (speaker_key, year, n)
VALUES (%(speaker_key)s, %(year)s, %(n)s);
"""


def rebuild_speakers(conn) -> int:
    """Wipe and rebuild speakers + speaker_parties from speeches. Returns row count.

    Spelling variants of one member are merged onto a canonical key and the party
    history is written to speaker_parties. Also rewrites speaker_year_counts.
    Does NOT commit — the caller owns the transaction boundary.

    speakers.is_current, .portrait, .pov_url are owned by a later pipeline stage
    (fetch-portraits) and are not derived from speeches — the DELETE+reinsert
    below would silently wipe them, so their current values are read before the
    DELETE and merged back onto the matching re-inserted row by canonical name.
    """
    from hansard.names import canonical_key, merge_speakers

    with conn.cursor() as cur:
        cur.execute(_SPEAKER_VARIANTS_SQL)
        columns = [d[0] for d in cur.description]
        rows = [dict(zip(columns, r)) for r in cur.fetchall()]

        cur.execute(_SITTING_DAYS_SQL)
        sitting_rows = cur.fetchall()

        cur.execute(_HOUSE_DAYS_SQL)
        house_day_rows = cur.fetchall()

        speakers, parties = merge_speakers(
            rows, sitting_rows=sitting_rows, house_day_rows=house_day_rows
        )

        cur.execute(_YEAR_COUNTS_SQL)
        year_counts: dict[tuple[str, int], int] = {}
        for speaker, year, n in cur.fetchall():
            key = canonical_key(speaker)
            if not key or year is None:
                continue
            year_counts[(key, year)] = year_counts.get((key, year), 0) + int(n or 0)

        # Read before the DELETE — see docstring.
        cur.execute("SELECT name, is_current, portrait, pov_url FROM speakers;")
        preserved = {
            name: (is_current, portrait, pov_url)
            for name, is_current, portrait, pov_url in cur.fetchall()
        }

        # DELETE, not TRUNCATE. TRUNCATE needs ACCESS EXCLUSIVE, so a single
        # concurrent reader — an ordinary search request holding a lock on
        # speakers — blocks the rebuild indefinitely. This runs nightly from the
        # refresh timer against a live site, so it has to coexist with readers.
        # These tables are ~200 and ~200 rows; DELETE costs nothing here.
        cur.execute("DELETE FROM speakers;")
        cur.execute("DELETE FROM speaker_parties;")
        cur.execute("DELETE FROM speaker_year_counts;")
        for s in speakers:
            is_current, portrait, pov_url = preserved.get(s["name"], (None, False, None))
            s["is_current"] = is_current
            s["portrait"] = portrait
            s["pov_url"] = pov_url
            cur.execute(_INSERT_SPEAKER_SQL, s)
        for p in parties:
            cur.execute(_INSERT_PARTY_SQL, p)
        for (key, year), n in year_counts.items():
            cur.execute(_INSERT_YEAR_COUNTS_SQL, {"speaker_key": key, "year": year, "n": n})
    return len(speakers)


_ROLE_SOURCE_SQL = """
SELECT speaker_key, date, left(text, 300) AS text
FROM speeches
WHERE source_method = 'api' AND speaker_key IS NOT NULL AND speaker_key <> ''
  AND date IS NOT NULL AND date <> '';
"""


def rebuild_roles(conn) -> int:
    """Wipe and rebuild speaker_roles from speech preambles; also rewrite
    speakers.electorate with the mined clean value. No commit."""
    from hansard.roles import merge_roles

    with conn.cursor() as cur:
        cur.execute(_ROLE_SOURCE_SQL)
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        roles, electorates = merge_roles(rows)
        cur.execute("DELETE FROM speaker_roles;")
        for r in roles:
            cur.execute("""
                INSERT INTO speaker_roles
                    (speaker_key, role, first_seen, last_seen, speech_count)
                VALUES (%(speaker_key)s, %(role)s, %(first_seen)s,
                        %(last_seen)s, %(speech_count)s)
            """, r)
        for key, elec in electorates.items():
            cur.execute("UPDATE speakers SET electorate = %s WHERE name = %s",
                        [elec, key])
    return len(roles)


_INTERJECTION_SOURCE_SQL = """
    SELECT id, speaker_key, date, section_header, text
    FROM speeches
    WHERE source_method = 'api' AND speaker_key IS NOT NULL
      AND text ILIKE '%interject%';
"""


def rebuild_interjections(conn) -> int:
    """Wipe and rebuild interjections by mining speech text. No commit.

    Only speeches whose text mentions 'interject' are fetched — <5% of the
    corpus — so the full-text transfer stays small.
    """
    from hansard.interject import (build_surname_index, extract_interjections,
                                   resolve_interjector)
    with conn.cursor() as cur:
        cur.execute("SELECT name FROM speakers;")
        known = {r[0] for r in cur.fetchall()}
        surname_index = build_surname_index(known)
        cur.execute(_INTERJECTION_SOURCE_SQL)
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        # DELETE, not TRUNCATE — see rebuild_speakers above for why: TRUNCATE
        # needs ACCESS EXCLUSIVE, which would block behind a concurrent
        # reader indefinitely on a live site. This table is small enough
        # that DELETE costs nothing.
        cur.execute("DELETE FROM interjections;")
        n = 0
        for row in rows:
            for name in extract_interjections(row["text"]):
                key = resolve_interjector(name, known, surname_index) if name else None
                cur.execute("""
                    INSERT INTO interjections
                        (speech_id, target_key, interjector_key,
                         interjector_raw, date, section_header)
                    VALUES (%s, %s, %s, %s, %s, %s)
                """, [row["id"], row["speaker_key"],
                      key,
                      name or "Members interjecting",
                      row["date"] or "", row["section_header"]])
                n += 1
    return n
