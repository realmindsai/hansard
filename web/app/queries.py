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


_FULL_COLS = """
    s.id, s.speaker, s.text, s.date, s.sequence_id, s.section_header,
    s.activity_type, s.house, s.pdf_url, s.filename,
    sp.party, sp.electorate,
    coalesce(sp.display_name, s.speaker) AS display_name
"""


def fetch_sitting_speeches(conn, sitting_date: str) -> list[dict]:
    """Every contribution made on one sitting day, in spoken order per chamber.

    The copy-for-AI target for a sitting day (hansard-8no). Distinct from
    sittings.fetch_day, which returns one summary row per debate: that is the
    index, and a control labelled "copy this sitting" that returns the index
    hands an AI a table of contents it cannot tell is incomplete.

    Grouping by house before sequence keeps each chamber's day contiguous —
    the two chambers sit simultaneously, so a pure sequence_id sort interleaves
    them into a transcript that never happened.
    """
    with conn.cursor() as cur:
        cur.execute(f"""
            SELECT {_FULL_COLS}
            FROM speeches s
            LEFT JOIN speakers sp ON s.speaker_key = sp.name
            WHERE s.date = %s AND s.text <> ''
            ORDER BY coalesce(nullif(s.house, ''), 'zzz'), s.sequence_id
        """, [sitting_date])
        return _dict_rows(cur)


def fetch_bill_speeches(conn, title: str,
                        speaker_key: str | None = None) -> list[dict]:
    """Every contribution to one bill, ordered to match the bill page.

    Ordered by the legislative stage rank the page renders, then chronologically
    within a stage. Rows whose activity_type is outside STAGE_ORDER sort last
    rather than being dropped — the bill page renders them under "Also raised
    in", and a copy that omitted them would be a quieter version of the same
    bug this endpoint exists to fix.
    """
    from web.app.bills import STAGE_ORDER

    # speaker_key scopes the result to one member's contributions to this bill
    # (hansard-ypk) — the question a reader is actually asking when they click a
    # name under "Members who spoke".
    clause = " AND s.speaker_key = %s" if speaker_key else ""
    params = [title] + ([speaker_key] if speaker_key else []) \
        + [list(STAGE_ORDER), list(STAGE_ORDER)]
    with conn.cursor() as cur:
        cur.execute(f"""
            SELECT {_FULL_COLS}
            FROM speeches s
            LEFT JOIN speakers sp ON s.speaker_key = sp.name
            WHERE s.section_header = %s AND s.text <> ''{clause}
            ORDER BY coalesce(
                         array_position(%s, s.activity_type),
                         array_length(%s, 1) + 1),
                     s.date, s.sequence_id
        """, params)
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

_SPEAKER_COLS = """name, display_name, party, electorate, houses,
                   first_seen, last_seen, speech_count, sitting_days,
                   speeches_per_sitting_day, house_sitting_days,
                   is_current, portrait, pov_url"""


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

        cur.execute("""
            SELECT COUNT(DISTINCT (date, section_header)) AS n
            FROM speeches WHERE speaker_key = %(key)s
        """, params)
        profile["debate_count"] = cur.fetchone()["n"]

        cur.execute("""
            SELECT role, first_seen, last_seen, speech_count
            FROM speaker_roles WHERE speaker_key = %(key)s
            ORDER BY first_seen
        """, params)
        profile["roles"] = [dict(r) for r in cur.fetchall()]

        cur.execute("""
            SELECT i.target_key AS other_key,
                   coalesce(sp.display_name, i.target_key) AS display_name,
                   sp.party, count(*) AS n
            FROM interjections i
            LEFT JOIN speakers sp ON sp.name = i.target_key
            WHERE i.interjector_key = %(key)s
            GROUP BY 1, 2, 3 ORDER BY n DESC LIMIT 8
        """, params)
        gives = [dict(r) for r in cur.fetchall()]
        cur.execute("""
            SELECT i.interjector_key AS other_key,
                   coalesce(sp.display_name, i.interjector_key) AS display_name,
                   sp.party, count(*) AS n
            FROM interjections i
            LEFT JOIN speakers sp ON sp.name = i.interjector_key
            WHERE i.target_key = %(key)s AND i.interjector_key IS NOT NULL
            GROUP BY 1, 2, 3 ORDER BY n DESC LIMIT 8
        """, params)
        profile["interactions"] = {"gives": gives,
                                   "receives": [dict(r) for r in cur.fetchall()]}

        cur.execute("""
            SELECT left(date, 7) AS bucket, count(*) AS n FROM speeches
            WHERE speaker_key = %(key)s AND date IS NOT NULL AND date <> ''
            GROUP BY 1 ORDER BY 1
        """, params)
        profile["monthly"] = [dict(r) for r in cur.fetchall()]

        notable_base = ("SELECT id, date, section_header, activity_type "
                        "FROM speeches WHERE speaker_key = %(key)s "
                        "AND date IS NOT NULL AND date <> ''")
        notable = {}
        for label, order in (("first", "date, sequence_id"),
                             ("last", "date DESC, sequence_id DESC"),
                             ("longest", "length(text) DESC")):
            cur.execute(f"{notable_base} ORDER BY {order} LIMIT 1", params)
            row = cur.fetchone()
            notable[label] = dict(row) if row else None
        cur.execute("""
            SELECT s.id, s.date, s.section_header, s.activity_type,
                   count(*) AS n_interjections
            FROM interjections i JOIN speeches s ON s.id = i.speech_id
            WHERE i.target_key = %(key)s
            GROUP BY 1, 2, 3, 4 ORDER BY n_interjections DESC LIMIT 1
        """, params)
        row = cur.fetchone()
        notable["most_interjected"] = dict(row) if row else None
        profile["notable"] = notable
    return profile


def list_speeches(conn, key: str, date_from: str | None = None,
                  date_to: str | None = None, activity_type: str | None = None,
                  section: str | None = None, newest_first: bool = False,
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
    if section:
        where.append("section_header = %(section)s")
        params["section"] = section
    clause = " AND ".join(where)
    order = "date DESC, sequence_id DESC" if newest_first else "date, sequence_id"
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(f"SELECT count(*) AS n FROM speeches WHERE {clause}", params)
        total = cur.fetchone()["n"]
        cur.execute(f"""
            SELECT id, date, section_header, activity_type, summary
            FROM speeches WHERE {clause}
            ORDER BY {order}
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


def last_refresh(conn) -> dict | None:
    """The newest refresh run, folded to {run_id, finished_at, failed_stages}.

    Spec: 2026-09-01-agent-native-system-design.md (D4/D5). Returns None on
    an empty ledger AND on a pre-006 database with no refresh_runs table at
    all — /health and corpus_coverage must degrade, never 500. The rollback
    matters: an UndefinedTable error poisons the transaction otherwise.
    """
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT run_id FROM refresh_runs ORDER BY started_at DESC LIMIT 1")
            row = cur.fetchone()
            if not row:
                return None
            run_id = row[0]
            cur.execute("""
                SELECT max(finished_at),
                       array_remove(array_agg(stage ORDER BY started_at)
                           FILTER (WHERE exit_code IS NOT NULL AND exit_code <> 0), NULL)
                FROM refresh_runs WHERE run_id = %s
            """, (run_id,))
            finished_at, failed = cur.fetchone()
        return {"run_id": run_id,
                "finished_at": str(finished_at) if finished_at else None,
                "failed_stages": list(failed or [])}
    except Exception:
        conn.rollback()
        return None


def chunk_backlog(conn) -> int:
    """Speeches not yet embedded — the refresh script's own embed predicate."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT count(*) FROM speeches s
            WHERE NOT EXISTS (SELECT 1 FROM chunks c WHERE c.speech_id = s.id)
        """)
        return cur.fetchone()[0]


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
