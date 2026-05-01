from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import HTMLResponse
from ..db import get_conn
from ..templates_config import templates
import psycopg2.extras
from urllib.parse import unquote

router = APIRouter()


@router.get("/debate/{filename}/{section:path}", response_class=HTMLResponse)
def debate_view(request: Request, filename: str, section: str):
    filename = unquote(filename)
    section = unquote(section).replace('|', '/')
    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT s.speaker, s.text, s.date, s.page_no, s.sequence_id,
                       s.page_header, sp.party, sp.electorate
                FROM speeches s
                LEFT JOIN speakers sp ON lower(s.speaker) = sp.name
                WHERE s.filename = %s AND s.section_header = %s
                ORDER BY s.sequence_id
            """, [filename, section])
            speeches = [dict(r) for r in cur.fetchall()]

    if not speeches:
        raise HTTPException(404, f"No speeches found for section '{section}' in {filename}")

    ph = (speeches[0].get("page_header") or "")
    chamber = "council" if "council" in ph.lower() else "assembly"

    return templates.TemplateResponse(request, "debate.html", context={
        "section": section,
        "filename": filename,
        "date": speeches[0]["date"] if speeches else "",
        "speeches": speeches,
        "chamber": chamber,
        "compact_header": True,
        "active_nav": "",
    })
