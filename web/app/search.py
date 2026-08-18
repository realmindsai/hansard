"""
Hybrid vector + FTS search using Reciprocal Rank Fusion (RRF).
"""
import httpx
from .config import settings
from .constants import ERAS

EMBED_URL = settings.embed_url
EMBED_MODEL = settings.embed_model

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
    *,
    speaker_key: str | None = None,
    chamber: list[str] | None = None,
    era: list[str] | None = None,
    party: list[str] | None = None,
    mode: str = "semantic",
    limit: int = 10,
    date_from: str | None = None,
    date_to: str | None = None,
    activity_type: str | None = None,
) -> list[dict]:
    """Hybrid vector + FTS search with RRF merge."""
    chamber = chamber or []
    era = era or []
    party = party or []

    candidates = limit * 4

    params: dict = {
        "query": query,
        "candidates": candidates,
        "limit": limit,
    }

    # Scope the candidate pool to one member's speeches. speaker_key must be
    # the canonical join key (hansard.names.canonical_key), not a raw display
    # spelling — a raw spelling with an apostrophe/party-suffix variant would
    # silently match zero speeches via the old ILIKE-on-metadata mechanism
    # this replaces. Canonicalise defensively here so a caller that forgot to
    # canonicalise still gets a match rather than a silent empty result.
    speaker_filter = (
        "AND speech_id IN (SELECT id FROM speeches WHERE speaker_key = %(speaker_key)s)"
        if speaker_key else ""
    )
    if speaker_key:
        from hansard.names import canonical_key
        params["speaker_key"] = canonical_key(speaker_key) or speaker_key

    # ---- speech-level filters (applied after speeches JOIN) ----
    speech_where_parts: list[str] = []

    # chamber — filter on speeches.house. page_header is NULL on every row in
    # the corpus, so filtering on it silently matched nothing and the
    # Assembly/Council chips returned zero results.
    if chamber:
        ch_clauses = []
        for ch in chamber:
            if ch == "assembly":
                ch_clauses.append("s.house ILIKE '%%assembly%%'")
            elif ch == "council":
                ch_clauses.append("s.house ILIKE '%%council%%'")
        if ch_clauses:
            speech_where_parts.append(f"({' OR '.join(ch_clauses)})")

    # era — OR across date ranges; values from internal ERAS dict, safe to interpolate
    if era:
        era_clauses: list[str] = []
        for era_key in era:
            start, end = ERAS.get(era_key, (None, None))
            if start is None:
                continue
            if end is None:
                era_clauses.append(f"s.date >= '{start}'")
            else:
                era_clauses.append(f"s.date BETWEEN '{start}' AND '{end}'")
        if era_clauses:
            speech_where_parts.append(f"({' OR '.join(era_clauses)})")

    # explicit date range / activity type — added for the AI interface (MCP
    # search tools); speeches.date is TEXT ISO so string comparison is correct
    if date_from:
        speech_where_parts.append("s.date >= %(date_from)s")
        params["date_from"] = date_from
    if date_to:
        speech_where_parts.append("s.date <= %(date_to)s")
        params["date_to"] = date_to
    if activity_type:
        speech_where_parts.append("s.activity_type = %(activity_type)s")
        params["activity_type"] = activity_type

    # party — dedicated JOIN alias "spf" to avoid collision with sp2
    party_join = ""
    if party:
        party_join = "LEFT JOIN speakers spf ON s.speaker_key = spf.name"
        speech_where_parts.append("spf.party = ANY(%(party_filter)s)")
        params["party_filter"] = party

    speech_where = (
        "WHERE " + " AND ".join(speech_where_parts) if speech_where_parts else ""
    )

    if mode == "exact":
        sql = f"""
            WITH fts AS (
                SELECT id, speech_id, chunk_text, metadata,
                       row_number() OVER (
                           ORDER BY ts_rank(tsv, plainto_tsquery('english', %(query)s)) DESC
                       ) AS rank
                FROM chunks
                WHERE tsv @@ plainto_tsquery('english', %(query)s) {speaker_filter}
                LIMIT %(candidates)s
            )
            SELECT
                fts.speech_id,
                fts.chunk_text,
                fts.metadata,
                fts.metadata->>'speaker' AS speaker,
                1.0 / ({_RRF_K} + fts.rank) AS rrf_score,
                sp2.party,
                sp2.electorate,
                s.page_header,
                s.house,
                s.pdf_url,
                -- Whole speech alongside the matched chunk, so a copy/export
                -- can offer full text without a second round trip. The HTML
                -- results page keeps rendering chunk_text (hansard-7pk).
                s.text AS full_text,
                ts_headline(
                    fts.chunk_text,
                    plainto_tsquery('english', %(query)s),
                    'MaxFragments=1,MaxWords=30,MinWords=15'
                ) AS snippet
            FROM fts
            LEFT JOIN speeches s ON s.id = fts.speech_id
            LEFT JOIN speakers sp2 ON s.speaker_key = sp2.name
            {party_join}
            {speech_where}
            ORDER BY rrf_score DESC
            LIMIT %(limit)s
        """
    else:
        vector = embed_query(query)
        vector_literal = "[" + ",".join(str(v) for v in vector) + "]"
        params["vector"] = vector_literal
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
                    coalesce(v.speech_id, f.speech_id) AS speech_id,
                    coalesce(v.chunk_text, f.chunk_text) AS chunk_text,
                    coalesce(v.metadata, f.metadata) AS metadata,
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
                sp2.party,
                sp2.electorate,
                s.page_header,
                s.house,
                s.pdf_url,
                -- Whole speech alongside the matched chunk, so a copy/export
                -- can offer full text without a second round trip. The HTML
                -- results page keeps rendering chunk_text (hansard-7pk).
                s.text AS full_text,
                NULL AS snippet
            FROM rrf
            LEFT JOIN speeches s ON s.id = rrf.speech_id
            LEFT JOIN speakers sp2 ON s.speaker_key = sp2.name
            {party_join}
            {speech_where}
            ORDER BY rrf_score DESC
            LIMIT %(limit)s
        """

    with conn.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()
        columns = [desc[0] for desc in cur.description]

    return [dict(zip(columns, row)) for row in rows]


def get_era_dates(era_key: str) -> tuple[str, str | None] | tuple[None, None]:
    """Kept for backwards compatibility — Task 3 will remove the caller."""
    return ERAS.get(era_key, (None, None))
