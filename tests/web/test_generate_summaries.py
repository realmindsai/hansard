"""Unit tests for the AI summary batch job."""
import json
import pytest


def test_parse_valid_response():
    from web.db.generate_summaries import parse_response
    payload = json.dumps({
        "summary": "The MP argued for housing reform.",
        "representative_quote": "We need to act now on housing."
    })
    result = parse_response(payload)
    assert result["summary"] == "The MP argued for housing reform."
    assert result["representative_quote"] == "We need to act now on housing."


def test_parse_malformed_response_returns_none():
    from web.db.generate_summaries import parse_response
    assert parse_response("not json at all") is None
    assert parse_response('{"only_summary": "x"}') is None


def test_parse_extra_keys_ignored():
    from web.db.generate_summaries import parse_response
    payload = json.dumps({
        "summary": "s", "representative_quote": "q", "extra": "ignored"
    })
    result = parse_response(payload)
    assert result is not None
    assert "extra" not in result


def test_resume_skips_populated_rows(pg_conn):
    """fetch_batch must exclude rows that already have a summary.

    Uses two controlled fixture rows rather than sampling the real table: the
    scheduled refresh writes summaries continuously, so a test that read live
    rows and then re-checked them raced against the summariser and failed
    intermittently. (The version before that asserted row["summary"], a key
    fetch_batch never returns, and only passed while the batch came back empty.)
    """
    from web.db.generate_summaries import fetch_batch
    import psycopg2.extras

    ids = {}
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        for label, summary in (("_test_unsummarised", None), ("_test_summarised", "done")):
            cur.execute("""
                INSERT INTO speeches (speaker, text, date, section_header, filename,
                                      sequence_id, source_method, summary)
                VALUES (%s, %s, '2999-01-01', '_test', '_test.pdf', -1, 'legacy', %s)
                RETURNING id
            """, [label, "x" * 200, summary])
            ids[label] = cur.fetchone()["id"]
    pg_conn.commit()

    try:
        # date '2999-01-01' sorts first under ORDER BY date DESC, so both
        # fixtures land in the first batch regardless of corpus size.
        batch_ids = {r["id"] for r in fetch_batch(pg_conn, batch_size=50)}
        assert ids["_test_unsummarised"] in batch_ids
        assert ids["_test_summarised"] not in batch_ids
    finally:
        with pg_conn.cursor() as cur:
            cur.execute("DELETE FROM speeches WHERE id = ANY(%s)", [list(ids.values())])
        pg_conn.commit()


def test_write_back_updates_row(pg_conn):
    """write_back updates summary + representative_quote for a given speech_id."""
    from web.db.generate_summaries import write_back
    import psycopg2.extras

    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            INSERT INTO speeches (speaker, text, date, section_header, filename, sequence_id, source_method)
            VALUES ('_test_speaker', '_test_text', '1900-01-01', '_test', '_test.pdf', -1, 'legacy')
            RETURNING id
        """)
        speech_id = cur.fetchone()["id"]
    pg_conn.commit()

    try:
        write_back(pg_conn, speech_id, "Test summary.", "Test quote.")

        with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("SELECT summary, representative_quote FROM speeches WHERE id = %s",
                        [speech_id])
            updated = cur.fetchone()

        assert updated["summary"] == "Test summary."
        assert updated["representative_quote"] == "Test quote."
    finally:
        with pg_conn.cursor() as cur:
            cur.execute("DELETE FROM speeches WHERE id = %s", [speech_id])
        pg_conn.commit()


class TestParseResponseTolerance:
    """The model returns its JSON inside a ```json fence, so a bare json.loads
    rejected every response: the job made thousands of paid API calls, logged
    "unparseable" for each, and wrote nothing.

    The request now asks for structured output so the fence cannot appear, and
    the parser tolerates one anyway.
    """

    VALID = ('{"summary": "The MP argued rents rose sharply.", '
             '"representative_quote": "Rents have risen 40 per cent."}')

    def test_parses_fenced_json(self):
        from web.db.generate_summaries import parse_response
        result = parse_response(f"```json\n{self.VALID}\n```")
        assert result is not None
        assert result["summary"].startswith("The MP argued")

    def test_parses_unlabelled_fence(self):
        from web.db.generate_summaries import parse_response
        assert parse_response(f"```\n{self.VALID}\n```") is not None

    def test_parses_json_with_leading_prose(self):
        from web.db.generate_summaries import parse_response
        assert parse_response(f"Here is the JSON you asked for:\n{self.VALID}") is not None

    def test_still_parses_bare_json(self):
        from web.db.generate_summaries import parse_response
        assert parse_response(self.VALID) is not None

    def test_rejects_json_missing_required_keys(self):
        from web.db.generate_summaries import parse_response
        assert parse_response('{"summary": "only one key"}') is None

    def test_rejects_non_json(self):
        from web.db.generate_summaries import parse_response
        assert parse_response("I cannot summarise this speech.") is None

    def test_rejects_empty(self):
        from web.db.generate_summaries import parse_response
        assert parse_response("") is None
        assert parse_response(None) is None


def test_request_asks_for_structured_output():
    """Guarantee valid JSON at the API level instead of prompt-and-hope."""
    from web.db.generate_summaries import SUMMARY_SCHEMA
    fmt = SUMMARY_SCHEMA["format"]
    assert fmt["type"] == "json_schema"
    props = fmt["schema"]["properties"]
    assert set(props) == {"summary", "representative_quote"}
    assert fmt["schema"]["additionalProperties"] is False
    assert set(fmt["schema"]["required"]) == {"summary", "representative_quote"}
