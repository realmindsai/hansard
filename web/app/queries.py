"""Shared SQL layer for the AI-native interface (and the web routes it mirrors).

Spec: docs/superpowers/specs/2026-08-18-hansard-ai-interface-design.md.

Everything here takes an open connection so the web app (pooled via db.get_conn)
and the MCP tools use identical queries. Joins follow the CLAUDE.md rules:
speeches join speakers on speeches.speaker_key = speakers.name (never on a
lowercased display spelling), and a debate is (date, section_header).
"""
from __future__ import annotations

import psycopg2.extras

from hansard.names import canonical_key


def _dict_rows(cur) -> list[dict]:
    columns = [c[0] for c in cur.description]
    return [dict(zip(columns, r)) for r in cur.fetchall()]


# --- debates & speeches ----------------------------------------------------

DEBATE_SQL = """
    SELECT s.id, s.speaker, s.text, s.date, s.page_no, s.sequence_id,
           s.section_header, s.activity_type, s.page_header, s.house,
           s.pdf_url, sp.party, sp.electorate,
           coalesce(sp.display_name, s.speaker) AS display_name
    FROM speeches s
    LEFT JOIN speakers sp ON s.speaker_key = sp.name
    WHERE s.date = %s AND s.section_header = %s
    ORDER BY s.sequence_id
"""


def fetch_debate(conn, sitting_date: str, section: str) -> list[dict]:
    """All contributions to one debate, in spoken order."""
    with conn.cursor() as cur:
        cur.execute(DEBATE_SQL, [sitting_date, section])
        return _dict_rows(cur)


def fetch_speeches_by_ids(conn, ids: list[int]) -> list[dict]:
    """Full verbatim speeches with metadata, in the order requested."""
    if not ids:
        return []
    with conn.cursor() as cur:
        cur.execute("""
            SELECT s.id, s.speaker, s.text, s.date, s.section_header,
                   s.activity_type, s.house, s.pdf_url, s.filename,
                   s.summary, s.representative_quote,
                   sp.party, sp.electorate,
                   coalesce(sp.display_name, s.speaker) AS display_name
            FROM speeches s
            LEFT JOIN speakers sp ON s.speaker_key = sp.name
            WHERE s.id = ANY(%s)
        """, [list(ids)])
        rows = _dict_rows(cur)
    by_id = {r["id"]: r for r in rows}
    return [by_id[i] for i in ids if i in by_id]


# --- speaker identity ------------------------------------------------------

_SPEAKER_COLS = """name, display_name, formal_name, party, electorate, houses,
                   first_seen, last_seen, speech_count, sitting_days"""


def resolve_speaker(conn, query: str) -> dict:
    """Resolve a name or electorate to canonical member identities.

    Returns {"verdict": "matched" | "ambiguous" | "not_in_corpus",
             "candidates": [speaker rows, best first]}.
    A "not_in_corpus" verdict means no member in the corpus WINDOW matches —
    it is not a claim about the member's existence (Steve Bracks rule).
    """
    query = (query or "").strip()
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        key = canonical_key(query)
        if key:
            cur.execute(f"SELECT {_SPEAKER_COLS} FROM speakers WHERE name = %s",
                        [key])
            row = cur.fetchone()
            if row:
                return {"verdict": "matched", "candidates": [dict(row)]}
        pattern = f"%{query}%"
        cur.execute(f"""
            SELECT {_SPEAKER_COLS} FROM speakers
            WHERE name ILIKE %s OR display_name ILIKE %s OR electorate ILIKE %s
            ORDER BY speech_count DESC NULLS LAST
            LIMIT 8
        """, [pattern, pattern, pattern])
        rows = [dict(r) for r in cur.fetchall()]
    if not rows:
        return {"verdict": "not_in_corpus", "candidates": []}
    if len(rows) == 1:
        return {"verdict": "matched", "candidates": rows}
    return {"verdict": "ambiguous", "candidates": rows}


def speaker_profile(conn, key: str, year: int | None = None) -> dict | None:
    """Identity + party timeline + activity breakdown for one member.

    ``year`` scopes the activity/top-section/recent lists (not the identity).
    """
    key = canonical_key(key) or key
    year_clause = "AND left(date, 4) = %(year)s" if year else ""
    params = {"key": key, "year": str(year) if year else None}
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(f"SELECT {_SPEAKER_COLS} FROM speakers WHERE name = %(key)s",
                    params)
        base = cur.fetchone()
        if not base:
            return None
        profile = dict(base)

        cur.execute("""
            SELECT party, first_seen, last_seen, speech_count
            FROM speaker_parties WHERE name = %(key)s
            ORDER BY first_seen
        """, params)
        profile["parties"] = [dict(r) for r in cur.fetchall()]

        cur.execute(f"""
            SELECT activity_type, count(*) AS n FROM speeches
            WHERE speaker_key = %(key)s {year_clause}
            GROUP BY 1 ORDER BY n DESC LIMIT 12
        """, params)
        profile["activity"] = [dict(r) for r in cur.fetchall()]

        cur.execute(f"""
            SELECT section_header, count(*) AS n FROM speeches
            WHERE speaker_key = %(key)s {year_clause}
            GROUP BY 1 ORDER BY n DESC LIMIT 10
        """, params)
        profile["top_sections"] = [dict(r) for r in cur.fetchall()]

        cur.execute(f"""
            SELECT id, date, section_header, activity_type, summary
            FROM speeches
            WHERE speaker_key = %(key)s {year_clause}
            ORDER BY date DESC NULLS LAST, sequence_id DESC LIMIT 10
        """, params)
        profile["recent"] = [dict(r) for r in cur.fetchall()]
    return profile


def list_speeches(conn, key: str, date_from: str | None = None,
                  date_to: str | None = None, activity_type: str | None = None,
                  limit: int = 50, offset: int = 0) -> tuple[list[dict], int]:
    """Chronological speech index for one member (ids + summaries), with total."""
    key = canonical_key(key) or key
    where = ["speaker_key = %(key)s"]
    params: dict = {"key": key, "limit": limit, "offset": offset}
    if date_from:
        where.append("date >= %(date_from)s")
        params["date_from"] = date_from
    if date_to:
        where.append("date <= %(date_to)s")
        params["date_to"] = date_to
    if activity_type:
        where.append("activity_type = %(activity_type)s")
        params["activity_type"] = activity_type
    clause = " AND ".join(where)
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(f"SELECT count(*) AS n FROM speeches WHERE {clause}", params)
        total = cur.fetchone()["n"]
        cur.execute(f"""
            SELECT id, date, section_header, activity_type, summary
            FROM speeches WHERE {clause}
            ORDER BY date, sequence_id
            LIMIT %(limit)s OFFSET %(offset)s
        """, params)
        rows = [dict(r) for r in cur.fetchall()]
    return rows, total


# --- aggregation ------------------------------------------------------------

# Whitelisted grouping expressions. speeches.date is TEXT (ISO), so slicing it
# gives lexicographically-correct year/month buckets. Never interpolate a
# user-supplied group key.
_GROUPS = {
    "month": "left(s.date, 7)",
    "year": "left(s.date, 4)",
    "party": "coalesce(sp.party, 'Unknown')",
    "speaker": "coalesce(sp.display_name, s.speaker, 'Unknown')",
    "activity_type": "coalesce(s.activity_type, 'Unclassified')",
    "house": ("CASE WHEN s.house ILIKE '%%council%%' THEN 'Legislative Council' "
              "WHEN s.house ILIKE '%%assembly%%' THEN 'Legislative Assembly' "
              "ELSE 'Unknown' END"),
}


def aggregate(conn, group_by: str, query: str | None = None,
              speaker_key: str | None = None, party: str | None = None,
              house: str | None = None, activity_type: str | None = None,
              date_from: str | None = None, date_to: str | None = None,
              limit: int = 200) -> list[dict]:
    """Count speeches per bucket, optionally restricted to keyword matches.

    Matching uses the chunks tsvector (keyword/exact semantics). Semantic
    similarity is deliberately NOT offered here: a similarity ranking has no
    natural match cutoff, so counting it would fabricate a number.
    """
    if group_by not in _GROUPS:
        raise ValueError(f"group_by must be one of {sorted(_GROUPS)}")
    expr = _GROUPS[group_by]
    where: list[str] = []
    params: dict = {"limit": limit}
    join = "LEFT JOIN speakers sp ON s.speaker_key = sp.name"
    count = "count(*)"
    if query:
        join += " JOIN chunks c ON c.speech_id = s.id"
        where.append("c.tsv @@ plainto_tsquery('english', %(q)s)")
        params["q"] = query
        count = "count(DISTINCT s.id)"
    if speaker_key:
        where.append("s.speaker_key = %(sk)s")
        params["sk"] = canonical_key(speaker_key) or speaker_key
    if party:
        where.append("sp.party = %(party)s")
        params["party"] = party
    if house:
        where.append("s.house ILIKE %(house)s")
        params["house"] = f"%{house}%"
    if activity_type:
        where.append("s.activity_type = %(at)s")
        params["at"] = activity_type
    if date_from:
        where.append("s.date >= %(df)s")
        params["df"] = date_from
    if date_to:
        where.append("s.date <= %(dt)s")
        params["dt"] = date_to
    where.append("s.date IS NOT NULL AND s.date <> ''")
    order = "1" if group_by in ("month", "year") else "n DESC"
    sql = f"""
        SELECT {expr} AS bucket, {count} AS n
        FROM speeches s
        {join}
        WHERE {' AND '.join(where)}
        GROUP BY 1 ORDER BY {order} LIMIT %(limit)s
    """
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql, params)
        return [dict(r) for r in cur.fetchall()]


def nearest_sitting_days(conn, date: str) -> tuple[str | None, str | None]:
    """The sitting days either side of *date* — for friendly bad-date errors."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT
              (SELECT max(date) FROM speeches WHERE date <> '' AND date < %s),
              (SELECT min(date) FROM speeches WHERE date <> '' AND date > %s)
        """, [date, date])
        before, after = cur.fetchone()
    return before, after
