from typing import List
from fastapi import APIRouter, Request, Form, Query
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from ..search import hybrid_search
from ..db import get_conn
from ..templates_config import templates
from .. import aiformat
from ..corpus import corpus_stats

router = APIRouter()

MD_MEDIA_TYPE = "text/markdown; charset=utf-8"


def _fetch_year_counts() -> list[dict]:
    """Returns list of {"yr": int, "n": int} ordered by year asc."""
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT EXTRACT(year FROM date::date)::int AS yr, COUNT(*) AS n
                FROM speeches GROUP BY yr ORDER BY yr
            """)
            return [{"yr": row[0], "n": row[1]} for row in cur.fetchall()]


@router.get("/search", response_class=HTMLResponse)
def search_page(
    request: Request,
    q: str = Query(default=""),
    mode: str = Query(default="semantic"),
    speaker: str = Query(default=""),
    party: List[str] = Query(default=[]),
    chamber: List[str] = Query(default=[]),
    format: str = Query(default=""),
):
    # Machine-readable arm of the AI interface (spec: 2026-08-18 AI interface).
    # The HTML page below is untouched when format is omitted.
    if format in ("md", "json") and q:
        with get_conn() as conn:
            results = hybrid_search(
                conn, q,
                speaker=speaker.strip() or None,
                chamber=chamber, party=party, mode=mode, limit=20,
            )
        stats = corpus_stats()
        if format == "json":
            return JSONResponse(aiformat.json_payload(stats, f"search: {q}", results))
        md = aiformat.format_search_results(
            stats, q, mode, results,
            f"top {len(results)} matching excerpts",
            notes=("Full text of any result: fetch "
                   f"{aiformat.SITE}/debate/... from the web UI, or the MCP "
                   "get_speech tool with the speech_id.",))
        return PlainTextResponse(md, media_type=MD_MEDIA_TYPE)

    year_counts = _fetch_year_counts()
    return templates.TemplateResponse(
        request, "search.html",
        context={"results": [], "query": "", "year_counts": year_counts,
                 "active_nav": "search", "compact_header": True}
    )


@router.post("/search", response_class=HTMLResponse)
def do_search(
    request: Request,
    q: str = Form(...),
    speaker: str = Form(default=""),
    era: List[str] = Form(default=[]),
    party: List[str] = Form(default=[]),
    chamber: List[str] = Form(default=[]),
    mode: str = Form(default="semantic"),
):
    with get_conn() as conn:
        results = hybrid_search(
            conn, q,
            speaker=speaker.strip() or None,
            chamber=chamber,
            era=era,
            party=party,
            mode=mode,
            limit=20,
        )
    return templates.TemplateResponse(
        request, "partials/search_results.html",
        context={"results": results, "query": q, "mode": mode,
                 "active_nav": "search", "compact_header": True}
    )
