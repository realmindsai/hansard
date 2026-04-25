from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from ..db import get_conn
import psycopg2.extras
from urllib.parse import unquote
import os

router = APIRouter()
_tpl_dir = os.path.join(os.path.dirname(__file__), "..", "templates")
templates = Jinja2Templates(directory=_tpl_dir)


@router.get("/debate/{filename}/{section:path}", response_class=HTMLResponse)
def debate_view(request: Request, filename: str, section: str):
    filename = unquote(filename)
    section = unquote(section).replace('|', '/')
    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT speaker, text, date, page_no, sequence_id
                FROM speeches
                WHERE filename = %s AND section_header = %s
                ORDER BY sequence_id
            """, [filename, section])
            speeches = [dict(r) for r in cur.fetchall()]

    if not speeches:
        raise HTTPException(404, f"No speeches found for section '{section}' in {filename}")

    return templates.TemplateResponse(request, "debate.html", context={
        "section": section,
        "filename": filename,
        "date": speeches[0]["date"] if speeches else "",
        "speeches": speeches,
        "compact_header": True,
        "active_nav": "",
    })
