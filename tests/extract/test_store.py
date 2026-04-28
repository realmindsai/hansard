"""Store tests against real Postgres (skipped if HANSARD_PG_DSN unset)."""
from datetime import date

from hansard.extract.models import SpeechRef, SpeechDetail
from hansard.extract.store import upsert_speech
from hansard.extract.store import (
    log_attempt_started, log_attempt_failed, log_attempt_completed, pending_dates,
)


def _ref(seq=1, uuid="abc-123", doc=1):
    return SpeechRef(
        api_uuid=uuid, api_doc_index=doc, sequence_id=seq,
        house="Legislative Council", speaker_name="Test Member",
        speaker_party="LIB", activity_type="Members statements",
        debate_title="TEST DEBATE", pdf_url="https://example.com/x.pdf",
        sitting_date=date(2099, 1, 1),
    )


def _detail():
    return SpeechDetail(
        body_text="Test body text.", speaker_formal="Test MEMBER",
        speaker_electorate="Test Region", time_of_day="10:00",
    )


def test_upsert_speech_inserts_new_row(conn):
    upsert_speech(conn, _ref(seq=1), _detail(), raw_html_path="detail/2099-01-01/001.html")
    # Helper does NOT commit — read in same transaction.
    with conn.cursor() as cur:
        cur.execute("""
            SELECT speaker, text, speaker_party, speaker_electorate, time_of_day,
                   activity_type, debate_title, source_method, sequence_id
            FROM speeches WHERE date = '2099-01-01' AND sequence_id = 1
        """)
        row = cur.fetchone()
    assert row is not None
    assert row[0] == "Test Member"
    assert row[1] == "Test body text."
    assert row[2] == "LIB"
    assert row[7] == "api"


def test_upsert_speech_is_idempotent(conn):
    """Running upsert twice with same (date, sequence_id) updates, doesn't duplicate."""
    upsert_speech(conn, _ref(seq=2), _detail(), raw_html_path="detail/2099-01-01/002.html")
    upsert_speech(conn, _ref(seq=2), _detail(), raw_html_path="detail/2099-01-01/002.html")
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM speeches WHERE date='2099-01-01' AND sequence_id=2")
        assert cur.fetchone()[0] == 1


def test_log_attempt_started_creates_row(conn):
    log_attempt_started(conn, date(2099, 2, 1), pages_total=3)
    with conn.cursor() as cur:
        cur.execute("SELECT pages_total, completed, attempt_count FROM extraction_log WHERE sitting_date='2099-02-01'")
        row = cur.fetchone()
    assert row == (3, False, 1)


def test_log_attempt_completed_marks_done(conn):
    log_attempt_started(conn, date(2099, 2, 2), pages_total=2)
    log_attempt_completed(conn, date(2099, 2, 2), speech_count=42, detail_fetched=42)
    with conn.cursor() as cur:
        cur.execute("SELECT completed, speech_count, detail_fetched, last_error FROM extraction_log WHERE sitting_date='2099-02-02'")
        completed, sc, df, err = cur.fetchone()
    assert completed is True and sc == 42 and df == 42 and err is None


def test_log_attempt_failed_records_error(conn):
    log_attempt_started(conn, date(2099, 2, 3), pages_total=1)
    log_attempt_failed(conn, date(2099, 2, 3), "boom")
    with conn.cursor() as cur:
        cur.execute("SELECT completed, last_error FROM extraction_log WHERE sitting_date='2099-02-03'")
        completed, err = cur.fetchone()
    assert completed is False and err == "boom"


def test_pending_dates_excludes_completed(conn):
    log_attempt_started(conn, date(2099, 2, 5), pages_total=1)
    log_attempt_completed(conn, date(2099, 2, 5), speech_count=1, detail_fetched=1)
    log_attempt_started(conn, date(2099, 2, 6), pages_total=1)  # not completed
    pending = pending_dates(conn, since=date(2099, 2, 5), until=date(2099, 2, 6))
    assert date(2099, 2, 5) not in pending
    assert date(2099, 2, 6) in pending
