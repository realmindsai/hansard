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
    params = {
        "speaker": ref.speaker_name,
        "text": detail.body_text,
        "date": ref.sitting_date.isoformat(),
        "section_header": ref.debate_title,
        "filename": raw_html_path,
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
