"""Store tests against real Postgres (skipped if HANSARD_PG_DSN unset)."""
from datetime import date

from hansard.extract.models import SpeechRef, SpeechDetail
from hansard.extract.store import upsert_speech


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
