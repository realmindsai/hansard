from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import HTMLResponse
from ..db import get_conn
from ..templates_config import templates
import psycopg2.extras
from urllib.parse import unquote
from ..display import date_from_filename
from ..queries import fetch_debate

router = APIRouter()


@router.get("/debate/{filename}/{section:path}", response_class=HTMLResponse)
def debate_view(request: Request, filename: str, section: str,
                format: str = "", part: int = 1):
    filename = unquote(filename)
    section = unquote(section).replace('|', '/')

    # A debate is (date, section_header). filename is per-speech, so matching on
    # it returned exactly one contribution and the page claimed to be the debate.
    # The date is recovered from the filename so existing links keep working.
    sitting_date = date_from_filename(filename)

    with get_conn() as conn:
        if sitting_date:
            speeches = fetch_debate(conn, sitting_date, section)
        else:
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                cur.execute("""
                    SELECT s.id, s.speaker, s.text, s.date, s.page_no, s.sequence_id,
                           s.page_header, s.house, s.pdf_url, sp.party, sp.electorate,
                           coalesce(sp.display_name, s.speaker) AS display_name
                    FROM speeches s
                    LEFT JOIN speakers sp ON s.speaker_key = sp.name
                    WHERE s.filename = %s AND s.section_header = %s
                    ORDER BY s.sequence_id
                """, [filename, section])
                speeches = [dict(r) for r in cur.fetchall()]

    if not speeches:
        raise HTTPException(404, f"No speeches found for section '{section}' in {filename}")

    if format in ("md", "json"):
        from fastapi.responses import JSONResponse, PlainTextResponse
        from .. import aiformat
        from ..corpus import corpus_stats
        stats = corpus_stats()
        date = speeches[0].get("date") or sitting_date or ""
        if format == "json":
            return JSONResponse(aiformat.json_payload(
                stats, f"debate: {section} — {date}", speeches))
        return PlainTextResponse(
            aiformat.format_debate(stats, section, date, speeches, part=part),
            media_type="text/markdown; charset=utf-8")

    # house is the populated column; page_header is NULL corpus-wide.
    ph = speeches[0].get("house") or ""
    chamber = "council" if "council" in ph.lower() else ("assembly" if "assembly" in ph.lower() else None)

    return templates.TemplateResponse(request, "debate.html", context={
        "section": section,
        "filename": filename,
        "date": speeches[0]["date"] if speeches else "",
        "speeches": speeches,
        "chamber": chamber,
        "compact_header": True,
        "active_nav": "",
    })
