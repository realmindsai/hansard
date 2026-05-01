from typing import List
from fastapi import APIRouter, Request, Form
from fastapi.responses import HTMLResponse
from ..search import hybrid_search
from ..db import get_conn
from ..templates_config import templates

router = APIRouter()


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
def search_page(request: Request):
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
