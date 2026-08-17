from datetime import date, timedelta
from typing import List
from fastapi import APIRouter, Request, Query
from fastapi.responses import HTMLResponse
from ..db import get_conn
from ..templates_config import templates
from ..constants import ERAS
from hansard.names import canonical_key
import psycopg2.extras

router = APIRouter()


def _fetch_speakers(q: str = "", era: list[str] | None = None,
                    party: list[str] | None = None, limit: int = 200) -> list[dict]:
    era = era or []
    party = party or []
    where_parts = []
    params: list = []

    if q:
        # Match either the canonical key or the display spelling, so searching
        # "O’Keeffe" with a curly apostrophe still finds the member.
        where_parts.append("(name ILIKE %s OR display_name ILIKE %s)")
        params.extend([f"%{q}%", f"%{q}%"])

    # Era filter: speakers whose activity overlaps the era date range
    if era:
        era_clauses = []
        for era_key in era:
            start, end = ERAS.get(era_key, (None, None))
            if start is None:
                continue
            if end is None:
                era_clauses.append(f"last_seen >= '{start}'")
            else:
                era_clauses.append(f"first_seen <= '{end}' AND last_seen >= '{start}'")
        if era_clauses:
            where_parts.append(f"({' OR '.join(era_clauses)})")

    if party:
        where_parts.append("party = ANY(%s)")
        params.append(party)

    where = "WHERE " + " AND ".join(where_parts) if where_parts else ""
    params.append(limit)

    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(f"""
                SELECT name, display_name, first_seen, last_seen, speech_count, party,
                       sitting_days, speeches_per_sitting_day
                FROM speakers {where}
                ORDER BY speeches_per_sitting_day DESC NULLS LAST, speech_count DESC
                LIMIT %s
            """, params)
            speakers = [dict(r) for r in cur.fetchall()]

            # Sparklines — always all-time, independent of era/party filter
            cur.execute("""
                SELECT speaker AS spk,
                       EXTRACT(year FROM date::date)::int AS yr,
                       COUNT(*) AS n
                FROM speeches
                WHERE date IS NOT NULL AND date <> ''
                GROUP BY speaker, yr
                ORDER BY speaker, yr
            """)
            sparkline_rows = cur.fetchall()

    # Key sparklines on the SAME canonical key the speakers table uses. Keying on
    # raw lower(speaker) silently produced empty activity columns for every
    # member whose name has a spelling variant, because the keys never matched.
    sparklines: dict[str, dict[int, int]] = {}
    for row in sparkline_rows:
        key = canonical_key(row["spk"])
        if not key:
            continue
        by_year = sparklines.setdefault(key, {})
        by_year[row["yr"]] = by_year.get(row["yr"], 0) + row["n"]

    for s in speakers:
        by_year = sparklines.get(s["name"], {})
        s["sparkline"] = sorted(by_year.items())

    return speakers


def _fetch_featured(limit: int = 3, since: str = "all") -> list[dict]:
    """Top N speeches from the most-recent date in the window, ordered by text length DESC."""
    VALID_SINCE = {"all", "week", "last_week", "year"}
    if since not in VALID_SINCE:
        since = "all"
    today = date.today()
    # since_clause_sub: used inside the MAX(date) subquery (no table alias)
    # since_clause_outer: used in the outer WHERE (alias "s")
    since_clause_sub = ""
    since_clause_outer = ""
    if since == "week":
        cutoff = today - timedelta(days=7)
        since_clause_sub = f"AND date >= '{cutoff}'"
        since_clause_outer = f"AND s.date >= '{cutoff}'"
    elif since == "last_week":
        start_d = today - timedelta(days=14)
        end_d = today - timedelta(days=7)
        since_clause_sub = f"AND date BETWEEN '{start_d}' AND '{end_d}'"
        since_clause_outer = f"AND s.date BETWEEN '{start_d}' AND '{end_d}'"
    elif since == "year":
        since_clause_sub = f"AND EXTRACT(year FROM date::date) = {today.year}"
        since_clause_outer = f"AND EXTRACT(year FROM s.date::date) = {today.year}"

    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(f"""
                SELECT s.id, s.speaker, s.text, s.date, s.section_header,
                       s.page_header, s.filename, s.page_no, s.label,
                       sp.party, sp.electorate, s.summary, s.representative_quote
                FROM speeches s
                LEFT JOIN speakers sp ON s.speaker_key = sp.name
                WHERE s.date = (
                    SELECT MAX(date) FROM speeches
                    WHERE speaker IS NOT NULL AND LENGTH(text) > 200
                    {since_clause_sub}
                )
                  AND s.speaker IS NOT NULL
                  AND LENGTH(s.text) > 200
                  {since_clause_outer}
                ORDER BY LENGTH(s.text) DESC
                LIMIT %s
            """, [limit])
            return [dict(r) for r in cur.fetchall()]


@router.get("/", response_class=HTMLResponse)
def home(request: Request, since: str = Query(default="all")):
    speakers = _fetch_speakers()
    featured = _fetch_featured(since=since)
    return templates.TemplateResponse(request, "home.html", context={
        "speakers": speakers,
        "featured": featured,
        "since": since,
        "current_year": date.today().year,
        "active_nav": "home",
        "compact_header": False,
    })


@router.get("/speakers", response_class=HTMLResponse)
def speakers_partial(
    request: Request,
    q: str = Query(default=""),
    era: List[str] = Query(default=[]),
    party: List[str] = Query(default=[]),
):
    speakers = _fetch_speakers(q, era=era, party=party)
    return templates.TemplateResponse(
        request, "partials/speaker_cards.html",
        context={"speakers": speakers, "compact_header": True, "active_nav": "members"}
    )


@router.get("/speaker/{name}", response_class=HTMLResponse)
def speaker_profile(request: Request, name: str, page: int = Query(default=1)):
    page_size = 50
    offset = (page - 1) * page_size
    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            key = canonical_key(name)
            cur.execute("SELECT * FROM speakers WHERE name = %s", [key])
            speaker = cur.fetchone()
            if not speaker:
                from fastapi import HTTPException
                raise HTTPException(404, "Speaker not found")
            cur.execute("""
                SELECT id, text, date, section_header, filename, page_no
                FROM speeches WHERE speaker_key = %s
                ORDER BY date DESC NULLS LAST, sequence_id
                LIMIT %s OFFSET %s
            """, [key, page_size, offset])
            speeches = [dict(r) for r in cur.fetchall()]

            # Chamber — most common page_header for this speaker
            cur.execute("""
                SELECT page_header FROM speeches
                WHERE speaker_key = %s AND page_header IS NOT NULL
                GROUP BY page_header ORDER BY COUNT(*) DESC LIMIT 1
            """, [key])
            ph_row = cur.fetchone()
            ph = (ph_row["page_header"] if ph_row else "") or ""
            chamber = "council" if "council" in ph.lower() else "assembly"

            # Debate count — unique (filename, section_header) pairs
            cur.execute("""
                SELECT COUNT(DISTINCT (filename, section_header)) AS debate_count
                FROM speeches WHERE speaker_key = %s
            """, [key])
            debate_count_row = cur.fetchone()
            debate_count = debate_count_row["debate_count"] if debate_count_row else 0

    return templates.TemplateResponse(request, "speaker.html", context={
        "speaker": dict(speaker),
        "speeches": speeches, "page": page, "page_size": page_size,
        "chamber": chamber,
        "debate_count": debate_count,
        "compact_header": True,
    })
