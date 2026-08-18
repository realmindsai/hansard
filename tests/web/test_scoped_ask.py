"""Tests for Task 9: speaker-scoped /ask.

Covers:
- ask_cache.normalise_question(question, speaker_key=None) — pure, no DB.
- hybrid_search(..., speaker_key=...) scopes the candidate pool to one
  member's speeches, even when the row's raw `speeches.speaker` spelling
  differs from the canonical key by an apostrophe variant or a trailing
  party suffix (the exact bug the old `metadata->>'speaker' ILIKE` mechanism
  had no defence against — it matched on the raw spelling, not identity).

DB-gated test uses real Postgres (skips without HANSARD_PG_DSN reachability,
per tests/web/conftest.py's pg_conn) and exercises `mode="exact"` only —
`mode="semantic"` needs the embedding encoder, which is a separate
reachability concern (`encoder_available`) not needed to prove the
speaker_key scoping itself. Fixture speeches use date >= '2099-01-01' so
they can never collide with the real corpus, mirroring
tests/web/test_queries_members.py's `member_fixture` convention: setup
rolls back and re-raises on failure so a broken migration doesn't leave the
shared session-scoped `pg_conn` in an aborted-transaction state for whatever
test runs next, and a defensive DELETE sweep runs in `finally` in case
anything slipped through a stray commit.
"""
from hansard.names import canonical_key
from web.app.ask_cache import normalise_question
from web.app.search import hybrid_search

import pytest


def test_scoped_cache_key_isolated():
    plain = normalise_question("What about housing?")
    scoped = normalise_question("What about housing?", speaker_key="kim o'keeffe")
    assert plain != scoped and scoped.startswith("SPEAKER::kim o'keeffe|")


def test_unscoped_key_unchanged():
    assert normalise_question("  What   ABOUT housing? ") == "what about housing?"


def test_scoped_prefix_is_unforgeable_by_an_unscoped_question():
    # An unscoped question cannot forge a scoped key: normalise_question
    # casefolds unscoped input, so no user-typed text can ever produce the
    # uppercase "SPEAKER::" prefix that marks a genuinely scoped key.
    forged_as_unscoped = normalise_question("SPEAKER::kim o'keeffe|what about housing")
    genuinely_scoped = normalise_question("what about housing", speaker_key="kim o'keeffe")
    assert forged_as_unscoped != genuinely_scoped
    assert forged_as_unscoped == "speaker::kim o'keeffe|what about housing"


# --- DB-gated: hybrid_search scoping -------------------------------------

# A nonsense token that cannot appear in the real corpus, so plainto_tsquery
# matches only the two fixture rows below (exact mode does not need the
# embedding encoder).
_TOKEN = "zzzqorkwidgetscope"

_SPEAKER_A_RAW = "Michael O’Brien (Liberal)"  # curly apostrophe + party suffix
_SPEAKER_A_KEY = "michael o'brien"
_SPEAKER_B_RAW = "Danny Pearson (Labor)"  # party suffix only
_SPEAKER_B_KEY = "danny pearson"


@pytest.fixture
def scoped_speeches_fixture(pg_conn):
    """Insert two fixture speeches (+ one chunk each) for speakers whose raw
    `speeches.speaker` spelling differs from their canonical key, and yield
    their (speech_id, chunk match token) so tests can assert scoping.
    """
    conn = pg_conn
    assert canonical_key(_SPEAKER_A_RAW) == _SPEAKER_A_KEY
    assert canonical_key(_SPEAKER_B_RAW) == _SPEAKER_B_KEY

    ids = {}
    try:
        with conn.cursor() as cur:
            for label, raw, key in (
                ("a", _SPEAKER_A_RAW, _SPEAKER_A_KEY),
                ("b", _SPEAKER_B_RAW, _SPEAKER_B_KEY),
            ):
                cur.execute(
                    """
                    INSERT INTO speeches (speaker, speaker_key, text, date,
                                          section_header, filename, house)
                    VALUES (%(speaker)s, %(speaker_key)s, %(text)s, %(date)s,
                            %(section_header)s, %(filename)s, %(house)s)
                    RETURNING id
                    """,
                    {
                        "speaker": raw,
                        "speaker_key": key,
                        "text": f"A speech about the {_TOKEN} policy.",
                        "date": "2099-01-01",
                        "section_header": f"{label.upper()} DEBATE",
                        "filename": f"2099-01-01_{label}",
                        "house": "Legislative Assembly",
                    },
                )
                ids[label] = cur.fetchone()[0]

                cur.execute(
                    """
                    INSERT INTO chunks (speech_id, chunk_index, chunk_text, embedding, metadata)
                    VALUES (%(speech_id)s, 0, %(chunk_text)s, NULL, %(metadata)s)
                    """,
                    {
                        "speech_id": ids[label],
                        "chunk_text": f"A speech about the {_TOKEN} policy.",
                        "metadata": "{}",
                    },
                )
    except Exception:
        conn.rollback()
        raise

    try:
        yield ids
    finally:
        conn.rollback()
        with conn.cursor() as cur:
            cur.execute("DELETE FROM speeches WHERE date >= '2099-01-01'")
        conn.commit()


class TestHybridSearchSpeakerKeyScope:
    def test_scoped_search_returns_only_that_members_chunks(
        self, pg_conn, scoped_speeches_fixture
    ):
        ids = scoped_speeches_fixture

        # Sanity: unscoped search finds both fixture speeches.
        unscoped = hybrid_search(pg_conn, _TOKEN, mode="exact", limit=20)
        unscoped_speech_ids = {r["speech_id"] for r in unscoped}
        assert ids["a"] in unscoped_speech_ids
        assert ids["b"] in unscoped_speech_ids

        # Scoped to speaker A via the CANONICAL key: only speaker A's chunks.
        scoped = hybrid_search(
            pg_conn, _TOKEN, mode="exact", speaker_key=_SPEAKER_A_KEY, limit=20
        )
        assert scoped, "expected at least one match for the scoped speaker"
        assert {r["speech_id"] for r in scoped} == {ids["a"]}

    def test_scoped_search_canonicalises_a_raw_spelling(
        self, pg_conn, scoped_speeches_fixture
    ):
        ids = scoped_speeches_fixture

        # Passing the RAW spelling (apostrophe + party suffix) must still
        # resolve to the same scope as the canonical key — this is the
        # defensive canonicalisation inside hybrid_search itself.
        scoped = hybrid_search(
            pg_conn, _TOKEN, mode="exact", speaker_key=_SPEAKER_B_RAW, limit=20
        )
        assert scoped, "expected at least one match for the scoped speaker"
        assert {r["speech_id"] for r in scoped} == {ids["b"]}
