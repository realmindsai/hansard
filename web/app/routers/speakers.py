import time
from datetime import date, timedelta
from typing import List
from urllib.parse import quote, urlencode
from fastapi import APIRouter, Request, Query
from fastapi.responses import HTMLResponse, RedirectResponse
from ..db import get_conn
from ..templates_config import templates
from ..constants import ERAS
from ..feed import build_debate_cards
import psycopg2.extras

router = APIRouter()


# Members index is paginated rather than bounded-with-a-show-all-escape-hatch
# (hansard-ws5 -> 2026-08-18 members-pages redesign).
PAGE_SIZE = 25

# Whitelisted sort expressions. Never interpolate a user-supplied sort key.
_SORTS = {
    "rate": "speeches_per_sitting_day DESC NULLS LAST, speech_count DESC",
    "total": "speech_count DESC",
    "name": "coalesce(display_name, name) ASC",
    "recent": "last_seen DESC NULLS LAST",
    "first": "first_seen ASC NULLS LAST",
}
DEFAULT_SORT = "rate"

# chamber= query values map to the houses[] values speakers.houses carries.
_CHAMBER_HOUSES = {
    "assembly": "Legislative Assembly",
    "council": "Legislative Council",
}

# Whole-fetch cache, keyed on the full param tuple — same shape as
# web/app/bills.py's fetch_bills() cache, generalised to a dict because this
# fetch is parameterised (bills.py's isn't).
_MEMBERS_CACHE_TTL = 300
# Hard ceiling on entries. The key is the full param tuple, so a crawler
# walking ?q=/?page= combinations mints a fresh entry per request and the TTL
# alone never reclaims them — an expired entry is only noticed if something
# asks for that exact key again, which for a crawler is never. Sweeping and
# capping happen on insert, the one moment we are already touching the dict.
_MEMBERS_CACHE_MAX = 500
_members_cache: dict[tuple, tuple[float, tuple]] = {}


def _cache_put(key: tuple, now: float, result: tuple) -> None:
    """Store one fetch, dropping anything expired and then anything oldest."""
    for k, (ts, _) in list(_members_cache.items()):
        if now - ts >= _MEMBERS_CACHE_TTL:
            del _members_cache[k]
    _members_cache[key] = (now, result)
    while len(_members_cache) > _MEMBERS_CACHE_MAX:
        oldest = min(_members_cache, key=lambda k: _members_cache[k][0])
        del _members_cache[oldest]


def _clear_members_cache() -> None:
    """Test-only hook. The cache is process-global and shared by every request
    through the app, so a test that commits fixture rows, asserts against them,
    then deletes them again must clear this or a later test with the same
    param tuple can be served the first test's stale, now-deleted rows."""
    _members_cache.clear()


def _fetch_speakers(q: str = "", era: list[str] | None = None,
                    party: list[str] | None = None,
                    chamber: list[str] | None = None,
                    status: str = "",
                    sort: str = DEFAULT_SORT,
                    page: int = 1,
                    page_size: int = PAGE_SIZE,
                    ) -> tuple[list[dict], int, str, int, int]:
    """Return (rows, total_matching, sort_key, page, pages).

    total_matching is the count BEFORE the LIMIT/OFFSET, so the UI can say
    "page 2 of 8 - 193 members". Every param defaults so home() can keep
    calling this bare.
    """
    era = era or []
    party = party or []
    chamber = chamber or []
    sort = sort if sort in _SORTS else DEFAULT_SORT
    page = page if page and page > 0 else 1

    cache_key = (q, tuple(era), tuple(party), tuple(chamber), status, sort,
                page, page_size)
    now = time.monotonic()
    cached = _members_cache.get(cache_key)
    if cached and (now - cached[0]) < _MEMBERS_CACHE_TTL:
        return cached[1]

    where_parts = []
    params: list = []

    if q:
        # Match the canonical key, the display spelling, or the electorate —
        # the curly-apostrophe spelling of "O’Keeffe" still finds the member,
        # and so does the district most people actually know them by. Same
        # three columns queries.resolve_speaker searches for MCP.
        where_parts.append(
            "(name ILIKE %s OR display_name ILIKE %s OR electorate ILIKE %s)")
        params.extend([f"%{q}%", f"%{q}%", f"%{q}%"])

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
        # Matched against speaker_parties, NOT speakers.party, so the filter
        # agrees with the chips: _fetch_party_options counts members-ever-in-a-
        # party, so a chip for a party somebody has since LEFT would otherwise
        # show a count and then filter to zero members. A floor-crosser is
        # findable under every party they sat for.
        where_parts.append("""EXISTS (SELECT 1 FROM speaker_parties sp
                                      WHERE sp.name = speakers.name
                                        AND sp.party = ANY(%s))""")
        params.append(party)

    # houses is a TEXT[]; && is the array-overlap operator. Chamber values not
    # in the map are ignored rather than raising, same as an unknown sort key.
    houses = [_CHAMBER_HOUSES[c] for c in chamber if c in _CHAMBER_HOUSES]
    if houses:
        where_parts.append("houses && %s::text[]")
        params.append(houses)

    if status == "current":
        where_parts.append("is_current IS TRUE")
    elif status == "former":
        where_parts.append("(is_current IS FALSE OR is_current IS NULL)")

    where = "WHERE " + " AND ".join(where_parts) if where_parts else ""
    count_params = list(params)

    offset = (page - 1) * page_size
    page_params = list(params) + [page_size, offset]

    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(f"SELECT count(*) AS n FROM speakers {where}", count_params)
            total_matching = cur.fetchone()["n"]

            cur.execute(f"""
                SELECT name, display_name, first_seen, last_seen, speech_count, party,
                       electorate, houses,
                       sitting_days, speeches_per_sitting_day, is_current,
                       house_sitting_days, portrait, pov_url
                FROM speakers {where}
                ORDER BY {_SORTS[sort]}
                LIMIT %s OFFSET %s
            """, page_params)
            speakers = [dict(r) for r in cur.fetchall()]

            names = [s["name"] for s in speakers]

            # Sparklines: precomputed per-year counts, keyed directly on the
            # canonical name speaker_year_counts already carries — no Python
            # canonical_key folding needed now that rebuild_speakers writes
            # this table (replaces the old per-request speeches GROUP BY).
            sparklines: dict[str, dict[int, int]] = {}
            if names:
                cur.execute("""
                    SELECT speaker_key, year, n FROM speaker_year_counts
                    WHERE speaker_key = ANY(%s)
                """, [names])
                for row in cur.fetchall():
                    by_year = sparklines.setdefault(row["speaker_key"], {})
                    by_year[row["year"]] = by_year.get(row["year"], 0) + row["n"]

            # Party timeline, scoped to the visible page's keys only.
            party_timelines: dict[str, list[str]] = {}
            if names:
                cur.execute("""
                    SELECT name, party, first_seen FROM speaker_parties
                    WHERE name = ANY(%s) ORDER BY name, first_seen
                """, [names])
                for row in cur.fetchall():
                    if not row["party"]:
                        continue
                    party_timelines.setdefault(row["name"], []).append(row["party"])

    for s in speakers:
        by_year = sparklines.get(s["name"], {})
        s["sparkline"] = sorted(by_year.items())
        s["parties"] = party_timelines.get(s["name"],
                                           [s["party"]] if s["party"] else [])

    pages = -(-total_matching // page_size) if total_matching else 1
    result = (speakers, total_matching, sort, page, pages)
    _cache_put(cache_key, now, result)
    return result


def _fetch_party_options(limit_chips: int = 8) -> tuple[list[dict], list[dict]]:
    """(top chips, the rest) — parties by member count, most common first.

    Independent of any current filter selection: the control bar should always
    offer every party that appears anywhere in the record, not just the ones in
    the current result page.

    Sourced from speaker_parties, not speakers.party: the latter is one
    snapshot per member, so a party somebody has since LEFT survives only in
    speaker_parties and would otherwise be missing from the filter bar
    entirely (spec: "chips generated from distinct speaker_parties.party
    values with counts, not the hardcoded 4"). The count is members-ever-in-
    that-party — count(DISTINCT name), since speaker_parties is one row per
    (member, party).
    """
    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT party, count(DISTINCT name) AS n FROM speaker_parties
                WHERE party IS NOT NULL AND party <> ''
                GROUP BY 1 ORDER BY 2 DESC, 1
            """)
            rows = [dict(r) for r in cur.fetchall()]
    return rows[:limit_chips], rows[limit_chips:]


def _controls_context(q, era, party, chamber, status, sort):
    party_options, other_party_options = _fetch_party_options()
    return {
        "q": q, "era": era, "party": party, "chamber": chamber,
        "status": status, "sort": sort,
        "party_options": party_options, "other_party_options": other_party_options,
    }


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
    speakers, total_matching, sort, page, pages = _fetch_speakers()
    featured = _fetch_featured(since=since)
    context = {
        "speakers": speakers,
        "total_matching": total_matching,
        "sort": sort, "page": page, "pages": pages, "page_size": PAGE_SIZE,
        "featured": featured,
        "since": since,
        "current_year": date.today().year,
        "active_nav": "home",
        "compact_header": False,
        "base_qs": "",
    }
    context.update(_controls_context("", [], [], [], "", sort))
    return templates.TemplateResponse(request, "home.html", context=context)


@router.get("/members", response_class=HTMLResponse)
def members_index(
    request: Request,
    q: str = Query(default=""),
    era: List[str] = Query(default=[]),
    party: List[str] = Query(default=[]),
    chamber: List[str] = Query(default=[]),
    status: str = Query(default=""),
    sort: str = Query(default=DEFAULT_SORT),
    page: int = Query(default=1, ge=1),
    format: str = Query(default=""),
):
    speakers, total_matching, sort, page, pages = _fetch_speakers(
        q, era=era, party=party, chamber=chamber, status=status,
        sort=sort, page=page)

    # Machine-readable representations go through aiformat, exactly like
    # /members/<key> and /bills — one formatter, so the coverage envelope can
    # never diverge between the index and the profiles it points at.
    if format in ("md", "json"):
        from fastapi.responses import JSONResponse, PlainTextResponse
        from .. import aiformat
        from ..corpus import corpus_stats
        stats = corpus_stats()
        filters = {"q": q, "era": ",".join(era), "party": ",".join(party),
                   "chamber": ",".join(chamber), "status": status, "sort": sort}
        if format == "json":
            return JSONResponse(
                aiformat.json_payload(stats, "members index", speakers)
                | {"total": total_matching, "page": page, "pages": pages,
                   "page_size": PAGE_SIZE,
                   "filters": {k: v for k, v in filters.items() if v}})
        return PlainTextResponse(
            aiformat.format_members_index(stats, speakers, total_matching,
                                          page, pages, filters),
            media_type="text/markdown; charset=utf-8")

    # Query string for the current filters MINUS page, so pagination's plain
    # <a href> fallback (no htmx, no hx-include) still carries every filter.
    qs_pairs: list[tuple[str, str]] = []
    if q:
        qs_pairs.append(("q", q))
    qs_pairs.extend(("era", e) for e in era)
    qs_pairs.extend(("party", p) for p in party)
    qs_pairs.extend(("chamber", c) for c in chamber)
    if status:
        qs_pairs.append(("status", status))
    if sort != DEFAULT_SORT:
        qs_pairs.append(("sort", sort))
    base_qs = urlencode(qs_pairs)

    context = {
        "speakers": speakers, "total_matching": total_matching,
        "sort": sort, "page": page, "pages": pages, "page_size": PAGE_SIZE,
        "base_qs": base_qs,
        "compact_header": True, "active_nav": "members",
    }
    context.update(_controls_context(q, era, party, chamber, status, sort))

    # One URL, two representations. htmx swaps want just the table; a browser
    # following the nav link needs a whole page. Returning the fragment to
    # everyone meant "Members" landed on an unstyled table with no way back
    # (hansard-419).
    if request.headers.get("HX-Request"):
        return templates.TemplateResponse(
            request, "partials/speaker_cards.html", context=context)
    return templates.TemplateResponse(request, "speakers.html", context=context)


@router.get("/speakers")
def speakers_redirect(request: Request):
    """Task 10's members-index redesign renamed /speakers to /members.

    301, not 302: this is a permanent rename, not a temporary detour, and a
    permanent redirect lets browsers/crawlers update bookmarks and search
    indexes rather than re-checking the old URL forever.
    """
    qs = request.url.query
    return RedirectResponse(f"/members{'?' + qs if qs else ''}", status_code=301)


# The profile speech list pages 50 at a time; the header above it is rendered
# once and left alone by the htmx filter swaps (partials/member_speeches.html).
PROFILE_PAGE_SIZE = 50


@router.get("/members/{name}", response_class=HTMLResponse)
def member_profile(request: Request, name: str,
                   page: int = Query(default=1, ge=1),
                   activity_type: str = Query(default=""),
                   section: str = Query(default=""),
                   date_from: str = Query(default=""),
                   date_to: str = Query(default=""),
                   format: str = Query(default="")):
    """One member: identity, roles, activity, topics, notable, interactions.

    Everything on this page comes from queries.speaker_profile() and
    queries.list_speeches(). The route it replaced ran its own SQL, including a
    "most common page_header" query used to label the chamber — page_header is
    the running head of the printed PAGE, so a Council member whose contribution
    was printed under an Assembly head was labelled Assembly. The chamber now
    comes from speakers.houses, which the extraction pipeline derives from
    speeches.house.
    """
    from .. import queries

    if format in ("md", "json"):
        from fastapi.responses import JSONResponse, PlainTextResponse
        from .. import aiformat
        from ..corpus import corpus_stats
        with get_conn() as conn:
            profile = queries.speaker_profile(conn, name)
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

    from ..bills import bill_slug, is_bill_title
    from ..corpus import corpus_stats

    with get_conn() as conn:
        profile = queries.speaker_profile(conn, name)
        if profile is None:
            # Not a bare 404: resolve_speaker knows which members the typed
            # name could have meant, and "not in the corpus window" is a
            # first-class answer rather than an empty page.
            suggestions = queries.resolve_speaker(conn, name)["candidates"]
            return templates.TemplateResponse(
                request, "member_not_found.html",
                context={"name": name, "suggestions": suggestions,
                         "compact_header": True, "active_nav": "members"},
                status_code=404)
        speeches, total = queries.list_speeches(
            conn, name,
            date_from=date_from or None, date_to=date_to or None,
            activity_type=activity_type or None, section=section or None,
            newest_first=True,
            limit=PROFILE_PAGE_SIZE, offset=(page - 1) * PROFILE_PAGE_SIZE)

    pages = -(-total // PROFILE_PAGE_SIZE) if total else 1

    # Filters minus page, so the pagination links' plain-href fallback (no
    # htmx, no hx-include) still carries every filter — same contract as the
    # /members index.
    qs_pairs = [(k, v) for k, v in (("activity_type", activity_type),
                                    ("section", section),
                                    ("date_from", date_from),
                                    ("date_to", date_to)) if v]
    base_qs = urlencode(qs_pairs)

    # A member whose first recorded speech IS the first day of the corpus
    # window may well have served earlier — the record starts where the index
    # starts, which is not a fact about their career.
    window_start = corpus_stats().get("coverage_start")
    record_begins_at_window = bool(
        profile.get("first_seen") and profile["first_seen"] == window_start)

    context = {
        "profile": profile,
        "speeches": speeches, "total": total,
        "page": page, "pages": pages, "page_size": PROFILE_PAGE_SIZE,
        "activity_type": activity_type, "section": section,
        "date_from": date_from, "date_to": date_to,
        "base_qs": base_qs,
        "member_key": profile["name"],
        "record_begins_at_window": record_begins_at_window,
        # The bill test and the slug both come from web/app/bills.py — the
        # regex is defined once, there.
        "is_bill_title": is_bill_title, "bill_slug": bill_slug,
        "compact_header": True, "active_nav": "members",
    }

    # One URL, two representations — same pattern as /members: an htmx filter
    # swap wants only the speech list, a browser needs the whole page.
    if request.headers.get("HX-Request"):
        return templates.TemplateResponse(
            request, "partials/member_speeches.html", context=context)
    return templates.TemplateResponse(request, "speaker.html", context=context)


@router.get("/speaker/{name}")
def speaker_profile_redirect(request: Request, name: str):
    """/speaker/<name> was the profile URL until the 2026-08-18 members-pages
    work made /members/<name> canonical. 301 for the same reason /speakers ->
    /members is: a permanent rename. The query string is preserved so
    ?format=md|json keeps working on the old URL for anything already pointing
    at it (llms.txt, external agents).
    """
    qs = request.url.query
    return RedirectResponse(f"/members/{quote(name)}{'?' + qs if qs else ''}",
                            status_code=301)
