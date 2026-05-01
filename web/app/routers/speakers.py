from datetime import date, timedelta
from fastapi import APIRouter, Request, Query
from fastapi.responses import HTMLResponse
from ..db import get_conn
from ..templates_config import templates
import psycopg2.extras

router = APIRouter()


def _fetch_speakers(q: str = "", limit: int = 200) -> list[dict]:
    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            if q:
                cur.execute("""
                    SELECT name, first_seen, last_seen, speech_count, party
                    FROM speakers WHERE name ILIKE %s
                    ORDER BY speech_count DESC LIMIT %s
                """, [f"%{q}%", limit])
            else:
                cur.execute("""
                    SELECT name, first_seen, last_seen, speech_count, party
                    FROM speakers ORDER BY speech_count DESC LIMIT %s
                """, [limit])
            return [dict(r) for r in cur.fetchall()]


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
        since_clause_sub = f"AND EXTRACT(year FROM date) = {today.year}"
        since_clause_outer = f"AND EXTRACT(year FROM s.date) = {today.year}"

    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(f"""
                SELECT s.id, s.speaker, s.text, s.date, s.section_header,
                       s.page_header, s.filename, s.page_no, s.label,
                       sp.party
                FROM speeches s
                LEFT JOIN speakers sp ON lower(s.speaker) = sp.name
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
def speakers_partial(request: Request, q: str = Query(default="")):
    speakers = _fetch_speakers(q)
    return templates.TemplateResponse(
        request, "partials/speaker_cards.html", context={
            "speakers": speakers,
            "compact_header": True,
            "active_nav": "members",
        }
    )


@router.get("/speaker/{name}", response_class=HTMLResponse)
def speaker_profile(request: Request, name: str, page: int = Query(default=1)):
    page_size = 50
    offset = (page - 1) * page_size
    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("SELECT * FROM speakers WHERE name = %s", [name.lower()])
            speaker = cur.fetchone()
            if not speaker:
                from fastapi import HTTPException
                raise HTTPException(404, "Speaker not found")
            cur.execute("""
                SELECT id, text, date, section_header, filename, page_no
                FROM speeches WHERE lower(speaker) = %s
                ORDER BY date DESC NULLS LAST, sequence_id
                LIMIT %s OFFSET %s
            """, [name.lower(), page_size, offset])
            speeches = [dict(r) for r in cur.fetchall()]
    return templates.TemplateResponse(request, "speaker.html", context={
        "speaker": dict(speaker),
        "speeches": speeches, "page": page, "page_size": page_size,
        "compact_header": True,
    })
