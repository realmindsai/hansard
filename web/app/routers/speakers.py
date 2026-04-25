from fastapi import APIRouter, Request, Query
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from ..db import get_conn
import psycopg2.extras
import os

router = APIRouter()
_tpl_dir = os.path.join(os.path.dirname(__file__), "..", "templates")
templates = Jinja2Templates(directory=_tpl_dir)


def _fetch_speakers(q: str = "", limit: int = 200) -> list[dict]:
    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            if q:
                cur.execute("""
                    SELECT name, first_seen, last_seen, speech_count
                    FROM speakers WHERE name ILIKE %s
                    ORDER BY speech_count DESC LIMIT %s
                """, [f"%{q}%", limit])
            else:
                cur.execute("""
                    SELECT name, first_seen, last_seen, speech_count
                    FROM speakers ORDER BY speech_count DESC LIMIT %s
                """, [limit])
            return [dict(r) for r in cur.fetchall()]


def _fetch_featured(limit: int = 3) -> list[dict]:
    """Top N speeches from the most-recent date, ordered by text length DESC."""
    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT s.id, s.speaker, s.text, s.date, s.section_header,
                       s.page_header, s.filename, s.page_no, s.label,
                       sp.party
                FROM speeches s
                LEFT JOIN speakers sp ON lower(s.speaker) = sp.name
                WHERE s.date = (SELECT MAX(date) FROM speeches)
                  AND s.speaker IS NOT NULL
                  AND LENGTH(s.text) > 200
                ORDER BY LENGTH(s.text) DESC
                LIMIT %s
            """, [limit])
            return [dict(r) for r in cur.fetchall()]


@router.get("/", response_class=HTMLResponse)
def home(request: Request):
    speakers = _fetch_speakers()
    featured = _fetch_featured()
    return templates.TemplateResponse(request, "home.html", context={
        "speakers": speakers,
        "featured": featured,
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
