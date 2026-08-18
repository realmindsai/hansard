from typing import List
from fastapi import APIRouter, Request, Form, Query
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from hansard.names import canonical_key

from ..search import hybrid_search
from ..db import get_conn
from ..templates_config import templates
from .. import aiformat
from ..corpus import corpus_stats

router = APIRouter()

MD_MEDIA_TYPE = "text/markdown; charset=utf-8"


def _fetch_year_counts(query: str = "") -> list[dict]:
    """Speeches per year — for `query` when given, else the whole corpus.

    hansard-4ra. This chart sits in the results sidebar directly under Filters,
    where every reasonable reader takes it as the shape of THEIR results. It was
    a bare `GROUP BY year FROM speeches` with no predicate, so it was identical
    for every search, and it silently implied a distribution it did not have.

    Counts keyword matches only, never semantic ones. Semantic similarity has no
    match cutoff, so "how many speeches match" is not a question it can answer —
    counting it would fabricate a number. Same rule the MCP aggregate tool
    follows.
    """
    if not query.strip():
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT EXTRACT(year FROM date::date)::int AS yr, COUNT(*) AS n
                    FROM speeches GROUP BY yr ORDER BY yr
                """)
                return [{"yr": row[0], "n": row[1]} for row in cur.fetchall()]
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT EXTRACT(year FROM s.date::date)::int AS yr,
                       COUNT(DISTINCT s.id) AS n
                FROM speeches s
                JOIN chunks c ON c.speech_id = s.id
                WHERE c.tsv @@ websearch_to_tsquery('english', %s)
                GROUP BY yr ORDER BY yr
            """, [query])
            return [{"yr": row[0], "n": row[1]} for row in cur.fetchall()]


def search_scope(n: int, limit: int, full: bool) -> str:
    """Describe exactly what a machine-readable search block contains.

    Only claims "all N" when the matches were exhausted. Hitting the limit means
    there may be more, and saying "all" there would tell a reader — or an AI —
    that it has the complete set when it does not.
    """
    kind = "matching speeches, full text" if full else "matching excerpts"
    prefix = "top" if n >= limit else "all"
    return f"{prefix} {n} {kind}"


@router.get("/search", response_class=HTMLResponse)
def search_page(
    request: Request,
    q: str = Query(default=""),
    mode: str = Query(default="semantic"),
    speaker: str = Query(default=""),
    party: List[str] = Query(default=[]),
    chamber: List[str] = Query(default=[]),
    format: str = Query(default=""),
    full: int = Query(default=0),
    all: int = Query(default=0),
):
    # Machine-readable arm of the AI interface (spec: 2026-08-18 AI interface).
    # The HTML page below is untouched when format is omitted.
    if format in ("md", "json") and q:
        # all=1 lifts the page limit so a copy can take every match rather than
        # the first screen; full=1 emits whole speeches instead of the matched
        # chunk (hansard-7pk).
        limit = 500 if all else 20
        with get_conn() as conn:
            results = hybrid_search(
                conn, q,
                speaker_key=canonical_key(speaker.strip()) or None if speaker.strip() else None,
                chamber=chamber, party=party, mode=mode, limit=limit,
            )
        stats = corpus_stats()
        if format == "json":
            return JSONResponse(aiformat.json_payload(stats, f"search: {q}", results))
        scope = search_scope(len(results), limit, bool(full))
        notes = () if full else (
            "Full text of any result: add &full=1 to this URL, or use "
            "the MCP get_speech tool with the speech_id.",)
        md = aiformat.format_search_results(
            stats, q, mode, results, scope, notes=notes, full=bool(full))
        return PlainTextResponse(md, media_type=MD_MEDIA_TYPE)

    year_counts = _fetch_year_counts(q)
    return templates.TemplateResponse(
        request, "search.html",
        context={"results": [], "query": q, "mode": mode,
                 "year_counts": year_counts, "chart_query": q.strip(),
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
            speaker_key=canonical_key(speaker.strip()) or None if speaker.strip() else None,
            chamber=chamber,
            era=era,
            party=party,
            mode=mode,
            limit=20,
        )
    # The chart is swapped out-of-band alongside the results (hansard-4ra).
    # Without this it would keep showing the previous query's distribution while
    # new results sat next to it — a quieter version of the bug being fixed.
    return templates.TemplateResponse(
        request, "partials/search_results.html",
        context={"results": results, "query": q, "mode": mode,
                 "year_counts": _fetch_year_counts(q), "chart_query": q.strip(),
                 "active_nav": "search", "compact_header": True}
    )
