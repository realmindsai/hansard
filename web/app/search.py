"""
Hybrid vector + FTS search using Reciprocal Rank Fusion (RRF).

Uses pgvector cosine similarity and PostgreSQL full-text search, merged via RRF.
"""

import httpx

from .config import settings

EMBED_URL = settings.embed_url
EMBED_MODEL = settings.embed_model

# RRF constant — standard value from the original paper
_RRF_K = 60


def embed_query(text: str) -> list[float]:
    """Call the BGE embedding endpoint and return 1024 floats for *text*."""
    response = httpx.post(
        EMBED_URL,
        json={"model": EMBED_MODEL, "input": [text]},
        timeout=30.0,
    )
    response.raise_for_status()
    data = response.json()
    # OpenAI-compatible: data["data"][0]["embedding"]
    return data["data"][0]["embedding"]


def hybrid_search(
    conn,
    query: str,
    speaker: str | None = None,
    limit: int = 10,
) -> list[dict]:
    """
    Hybrid vector + FTS search with RRF merge.

    Parameters
    ----------
    conn:
        A psycopg2 connection to the Hansard Postgres database.
    query:
        Natural-language search string.
    speaker:
        Optional speaker name substring filter (case-insensitive ILIKE).
    limit:
        Maximum number of results to return.

    Returns
    -------
    list[dict] with keys: speech_id, chunk_text, metadata, speaker, rrf_score
    """
    vector = embed_query(query)
    # pgvector needs the vector as a literal string — psycopg2 can't adapt it natively
    vector_literal = "[" + ",".join(str(v) for v in vector) + "]"

    candidates = limit * 4

    # Build optional speaker filter clause; appended to both CTEs
    if speaker:
        speaker_filter = "AND metadata->>'speaker' ILIKE %(speaker_pattern)s"
    else:
        speaker_filter = ""

    sql = f"""
        WITH vec AS (
            SELECT id, speech_id, chunk_text, metadata,
                   row_number() OVER (ORDER BY embedding <=> %(vector)s::vector) AS rank
            FROM chunks
            WHERE embedding IS NOT NULL {speaker_filter}
            LIMIT %(candidates)s
        ),
        fts AS (
            SELECT id, speech_id, chunk_text, metadata,
                   row_number() OVER (
                       ORDER BY ts_rank(tsv, plainto_tsquery('english', %(query)s)) DESC
                   ) AS rank
            FROM chunks
            WHERE tsv @@ plainto_tsquery('english', %(query)s) {speaker_filter}
            LIMIT %(candidates)s
        ),
        rrf AS (
            SELECT
                coalesce(v.speech_id, f.speech_id)   AS speech_id,
                coalesce(v.chunk_text, f.chunk_text)  AS chunk_text,
                coalesce(v.metadata, f.metadata)      AS metadata,
                (
                    CASE WHEN v.rank IS NOT NULL THEN 1.0 / ({_RRF_K} + v.rank) ELSE 0 END +
                    CASE WHEN f.rank IS NOT NULL THEN 1.0 / ({_RRF_K} + f.rank) ELSE 0 END
                ) AS rrf_score
            FROM vec v
            FULL OUTER JOIN fts f ON v.id = f.id
        )
        SELECT
            rrf.speech_id,
            rrf.chunk_text,
            rrf.metadata,
            rrf.metadata->>'speaker' AS speaker,
            rrf.rrf_score,
            s.speaker_party,
            s.debate_title,
            s.house,
            s.filename AS speech_filename,
            s.section_header AS speech_section_header,
            s.external_url,
            s.pdf_url
        FROM rrf
        LEFT JOIN speeches s ON s.id = rrf.speech_id
        ORDER BY rrf_score DESC
        LIMIT %(limit)s
    """

    params: dict = {
        "vector": vector_literal,
        "query": query,
        "candidates": candidates,
        "limit": limit,
    }
    if speaker:
        params["speaker_pattern"] = f"%{speaker}%"

    with conn.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()
        columns = [desc[0] for desc in cur.description]

    return [dict(zip(columns, row)) for row in rows]


ERAS: dict = {
    "kennett":  ("1992-10-03", "1999-10-18"),
    "bracks":   ("1999-10-20", "2007-07-30"),
    "brumby":   ("2007-07-30", "2010-11-30"),
    "baillieu": ("2010-12-02", "2013-03-06"),
    "napthine": ("2013-03-06", "2014-11-29"),
    "andrews":  ("2014-12-04", "2022-09-26"),
    "allan":    ("2022-11-26", None),
}


def get_era_dates(era_key):
    """Return (start_date, end_date) ISO strings for an era key, or (None, None)."""
    return ERAS.get(era_key, (None, None))
