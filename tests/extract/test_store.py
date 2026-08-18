"""Store tests against real Postgres (skipped if HANSARD_PG_DSN unset)."""
from datetime import date

from hansard.extract.models import SpeechRef, SpeechDetail
from hansard.extract.store import upsert_speech
from hansard.extract.store import (
    log_attempt_started, log_attempt_failed, log_attempt_completed, pending_dates,
)
from hansard.extract.store import rebuild_speakers
from hansard.extract.store import rebuild_roles
from hansard.extract.store import rebuild_interjections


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


def test_rebuild_speakers_aggregates_from_speeches(conn):
    # Insert two speeches by the same person on the same day, one in each chamber over two dates.
    upsert_speech(conn, _ref(seq=10, uuid="u1", doc=1), _detail(), raw_html_path="x")
    r2 = SpeechRef(
        api_uuid="u2", api_doc_index=1, sequence_id=11,
        house="Legislative Assembly", speaker_name="Test Member",
        speaker_party="LIB", activity_type="Bills",
        debate_title="OTHER", pdf_url="https://e/y.pdf",
        sitting_date=date(2099, 1, 2),
    )
    upsert_speech(conn, r2, _detail(), raw_html_path="y")
    rebuild_speakers(conn)
    with conn.cursor() as cur:
        cur.execute("""
            SELECT name, party, electorate, houses, speech_count, first_seen, last_seen
            FROM speakers WHERE name = 'test member'
        """)
        row = cur.fetchone()
    assert row is not None
    name, party, elec, houses, sc, fs, ls = row
    assert party == "LIB"
    assert sc == 2
    assert sorted(houses) == ["Legislative Assembly", "Legislative Council"]
    # speeches.date is TEXT in the existing schema (per CLAUDE.md), so first_seen/last_seen come back as strings.
    assert fs == "2099-01-01" and ls == "2099-01-02"


def test_rebuild_speakers_computes_house_sitting_days_and_year_counts(conn):
    """hansard-t4: house_sitting_days and speaker_year_counts are rewritten."""
    upsert_speech(conn, _ref(seq=20, uuid="u20", doc=1), _detail(), raw_html_path="a")
    r2 = SpeechRef(
        api_uuid="u21", api_doc_index=1, sequence_id=21,
        house="Legislative Assembly", speaker_name="Test Member",
        speaker_party="LIB", activity_type="Bills",
        debate_title="OTHER", pdf_url="https://e/y.pdf",
        sitting_date=date(2099, 1, 2),
    )
    upsert_speech(conn, r2, _detail(), raw_html_path="b")
    rebuild_speakers(conn)
    with conn.cursor() as cur:
        cur.execute("SELECT house_sitting_days, speeches_per_sitting_day FROM speakers WHERE name = 'test member'")
        hsd, rate = cur.fetchone()
        cur.execute("SELECT n FROM speaker_year_counts WHERE speaker_key = 'test member' AND year = 2099")
        year_row = cur.fetchone()
    # Both chambers sat exactly on the two days the member spoke on.
    assert hsd == 2
    assert float(rate) == 1.0
    assert year_row is not None and year_row[0] == 2


def test_rebuild_speakers_preserves_is_current_across_rebuild(conn):
    """is_current is owned by fetch-portraits (Task 7); DELETE+reinsert must not wipe it."""
    upsert_speech(conn, _ref(seq=22, uuid="u22", doc=1), _detail(), raw_html_path="c")
    rebuild_speakers(conn)
    with conn.cursor() as cur:
        cur.execute("UPDATE speakers SET is_current = TRUE WHERE name = 'test member'")
    rebuild_speakers(conn)
    with conn.cursor() as cur:
        cur.execute("SELECT is_current FROM speakers WHERE name = 'test member'")
        (is_current,) = cur.fetchone()
    assert is_current is True


def test_rebuild_roles_creates_ranges_and_cleans_electorate(conn):
    """hansard-role: rebuild_roles mines speaker_roles from speech preambles
    and rewrites speakers.electorate to the clean (dash-stripped) value."""
    preamble1 = (
        "Ms TEST MEMBER (Testville – Minister for Widgets) (10:00): "
        "I move that this bill be read a second time."
    )
    preamble2 = (
        "Ms TEST MEMBER (Testville – Minister for Widgets) (10:05): "
        "Further remarks on the same matter."
    )
    upsert_speech(
        conn, _ref(seq=30, uuid="u30", doc=1),
        SpeechDetail(body_text=preamble1, speaker_formal="Test MEMBER",
                     speaker_electorate="Testville", time_of_day="10:00"),
        raw_html_path="d",
    )
    r2 = SpeechRef(
        api_uuid="u31", api_doc_index=1, sequence_id=31,
        house="Legislative Assembly", speaker_name="Test Member",
        speaker_party="LIB", activity_type="Bills",
        debate_title="OTHER", pdf_url="https://e/y.pdf",
        sitting_date=date(2099, 1, 2),
    )
    upsert_speech(
        conn, r2,
        SpeechDetail(body_text=preamble2, speaker_formal="Test MEMBER",
                     speaker_electorate="Testville", time_of_day="10:05"),
        raw_html_path="e",
    )

    # rebuild_roles reads speeches.speaker_key, which is only populated by the
    # canonical_key sweep the `rebuild-speakers` CLI command runs before calling
    # store.rebuild_speakers — reproduce that step here rather than in store.rebuild_speakers.
    rebuild_speakers(conn)
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE speeches SET speaker_key = 'test member' "
            "WHERE date >= '2099-01-01' AND speaker = 'Test Member'"
        )
        # Fixture: dirty electorate (as it would look before roles are mined).
        cur.execute(
            "UPDATE speakers SET electorate = 'Testville – Minister for Widgets' "
            "WHERE name = 'test member'"
        )

    n = rebuild_roles(conn)

    with conn.cursor() as cur:
        cur.execute(
            "SELECT role, first_seen, last_seen, speech_count FROM speaker_roles "
            "WHERE speaker_key = 'test member'"
        )
        rows = cur.fetchall()
        cur.execute("SELECT electorate FROM speakers WHERE name = 'test member'")
        (electorate,) = cur.fetchone()

    assert n == 1
    assert len(rows) == 1
    role, first_seen, last_seen, speech_count = rows[0]
    assert role == "Minister for Widgets"
    assert first_seen == "2099-01-01" and last_seen == "2099-01-02"
    assert speech_count == 2
    assert electorate == "Testville"


def test_rebuild_interjections_resolves_named_and_anonymous(conn):
    """hansard-interject: rebuild_interjections mines interjections from speech
    text — one named+resolvable (interjector exists in speakers), one
    named+unresolvable (no matching speaker), one anonymous."""
    text = (
        "I move that this bill be read a second time. "
        "Jane Citizen interjected. "
        "John Doe interjected. "
        "Members interjecting. "
        "Thank you, Speaker."
    )
    upsert_speech(
        conn, _ref(seq=40, uuid="u40", doc=1),
        SpeechDetail(body_text=text, speaker_formal="Test MEMBER",
                     speaker_electorate="Testville", time_of_day="10:00"),
        raw_html_path="f",
    )
    # "Jane Citizen" must exist in `speakers` for interjector_key to resolve.
    r_other = SpeechRef(
        api_uuid="u41", api_doc_index=1, sequence_id=41,
        house="Legislative Assembly", speaker_name="Jane Citizen",
        speaker_party="LIB", activity_type="Bills",
        debate_title="OTHER", pdf_url="https://e/z.pdf",
        sitting_date=date(2099, 1, 3),
    )
    upsert_speech(conn, r_other, _detail(), raw_html_path="g")
    rebuild_speakers(conn)
    # rebuild_interjections reads speeches.speaker_key, populated separately
    # by the `rebuild-speakers` CLI's canonical_key sweep — reproduce here.
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE speeches SET speaker_key = 'test member' "
            "WHERE date = '2099-01-01' AND sequence_id = 40"
        )

    n = rebuild_interjections(conn)

    with conn.cursor() as cur:
        cur.execute(
            "SELECT target_key, interjector_key, interjector_raw, date, section_header "
            "FROM interjections ORDER BY id"
        )
        rows = cur.fetchall()

    assert n == 3
    assert len(rows) == 3
    target_key, interjector_key, interjector_raw, iday, section = rows[0]
    assert target_key == "test member" and iday == "2099-01-01"
    assert interjector_key == "jane citizen" and interjector_raw == "Jane Citizen"
    assert rows[1][1] is None and rows[1][2] == "John Doe"
    assert rows[2][1] is None and rows[2][2] == "Members interjecting"
