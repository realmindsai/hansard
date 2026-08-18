from datetime import date, timedelta
from typing import List
from fastapi import APIRouter, Request, Query
from fastapi.responses import HTMLResponse
from ..db import get_conn
from ..templates_config import templates
from ..constants import ERAS
from hansard.names import canonical_key
from ..feed import build_debate_cards
import psycopg2.extras

router = APIRouter()


# Default view is bounded — the page previously rendered every member as one
# ~200-row wall (hansard-ws5).
DEFAULT_MEMBER_LIMIT = 20

# Whitelisted sort expressions. Never interpolate a user-supplied sort key.
_SORTS = {
    "rate": "speeches_per_sitting_day DESC NULLS LAST, speech_count DESC",
    "total": "speech_count DESC",
    "name": "coalesce(display_name, name) ASC",
    "recent": "last_seen DESC NULLS LAST",
}
DEFAULT_SORT = "rate"


def _fetch_speakers(q: str = "", era: list[str] | None = None,
                    party: list[str] | None = None,
                    limit: int = DEFAULT_MEMBER_LIMIT,
                    sort: str = DEFAULT_SORT) -> tuple[list[dict], int, str]:
    """Return (rows, total_matching, sort_key).

    total_matching is the count BEFORE the limit, so the UI can say "showing 20
    of 193" and offer to show the rest.
    """
    era = era or []
    party = party or []
    sort = sort if sort in _SORTS else DEFAULT_SORT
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
    count_params = list(params)
    params.append(limit)

    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(f"SELECT count(*) AS n FROM speakers {where}", count_params)
            total_matching = cur.fetchone()["n"]

            cur.execute(f"""
                SELECT name, display_name, first_seen, last_seen, speech_count, party,
                       sitting_days, speeches_per_sitting_day
                FROM speakers {where}
                ORDER BY {_SORTS[sort]}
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

    return speakers, total_matching, sort


def _fetch_featured(limit: int = 6, since: str = "all") -> list[dict]:
    """Debate cards for the most-recent sitting day in the window.

    Returns one card per debate, busiest first — not one per speech.
    """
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
            # Fetch the whole latest sitting day, then group into one card per
            # debate in Python (see web/app/feed.py). Selecting the top-N
            # speeches directly is what produced duplicate cards for the same
            # speaker + bill + date.
            cur.execute(f"""
                SELECT s.id, s.speaker, s.speaker_key, s.text, s.date,
                       s.section_header, s.debate_title, s.page_header, s.house,
                       s.filename, s.page_no, s.label, s.pdf_url,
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
                -- Spoken order, explicitly. build_debate_cards takes the first
                -- non-null summary and the first quote it sees, so without this
                -- the homepage hero depended on Postgres' heap order: the
                -- paragraph backfill rewrote 50,488 rows, moved them, and
                -- changed which speech led the card without the corpus
                -- changing at all. Ordering also makes the card meaningful —
                -- the summary and quote come from the start of the debate.
                ORDER BY s.sequence_id
            """)
            rows = [dict(r) for r in cur.fetchall()]

    return build_debate_cards(rows, limit=limit)


@router.get("/", response_class=HTMLResponse)
def home(request: Request, since: str = Query(default="all")):
    speakers, total_matching, sort = _fetch_speakers()
    featured = _fetch_featured(since=since)
    return templates.TemplateResponse(request, "home.html", context={
        "speakers": speakers,
        "total_matching": total_matching,
        "sort": sort,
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
    sort: str = Query(default=DEFAULT_SORT),
    all: int = Query(default=0),
):
    # `all=1` is the "show all" affordance; otherwise stay bounded.
    limit = 1000 if all else DEFAULT_MEMBER_LIMIT
    speakers, total_matching, sort = _fetch_speakers(q, era=era, party=party,
                                                    limit=limit, sort=sort)
    context = {"speakers": speakers, "total_matching": total_matching, "sort": sort,
               "compact_header": True, "active_nav": "members"}

    # One URL, two representations. htmx swaps want just the table; a browser
    # following the nav link needs a whole page. Returning the fragment to
    # everyone meant "Members" landed on an unstyled table with no way back
    # (hansard-419).
    if request.headers.get("HX-Request"):
        return templates.TemplateResponse(
            request, "partials/speaker_cards.html", context=context)
    return templates.TemplateResponse(request, "speakers.html", context=context)


@router.get("/speaker/{name}", response_class=HTMLResponse)
def speaker_profile(request: Request, name: str, page: int = Query(default=1),
                    format: str = Query(default="")):
    if format in ("md", "json"):
        from fastapi.responses import JSONResponse, PlainTextResponse
        from .. import aiformat
        from ..corpus import corpus_stats
        from ..queries import speaker_profile as fetch_profile
        with get_conn() as conn:
            profile = fetch_profile(conn, name)
        stats = corpus_stats()
        if profile is None:
            note = aiformat.out_of_coverage_note(stats, name)
            if format == "json":
                return JSONResponse(aiformat.json_payload(
                    stats, f"member: {name} (not in corpus)", []) | {"note": note},
                    status_code=404)
            return PlainTextResponse(
                aiformat.envelope(stats, f"member: {name}", "no matching member",
                                  notes=(note,)),
                media_type="text/markdown; charset=utf-8", status_code=404)
        if format == "json":
            return JSONResponse(aiformat.json_payload(
                stats, f"member: {profile.get('display_name') or name}",
                [profile]))
        return PlainTextResponse(aiformat.format_speaker(stats, profile),
                                 media_type="text/markdown; charset=utf-8")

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
