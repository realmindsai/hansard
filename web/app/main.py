from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse, HTMLResponse
from contextlib import asynccontextmanager
import os

_db_ok = False

@asynccontextmanager
async def lifespan(app: FastAPI):
    global _db_ok
    try:
        from web.app.db import get_pool
        get_pool()
        _db_ok = True
    except Exception as e:
        print(f"WARNING: DB unavailable at startup: {e}", flush=True)
    # A mounted MCP sub-app's own lifespan never runs, so the host lifespan
    # must run the session manager (see docs/superpowers/specs/2026-08-18-
    # hansard-ai-interface-design.md). The mount at the bottom of this module
    # happens at import time, which is what makes session_manager exist here.
    from web.app.mcp_server import mcp as hansard_mcp
    async with hansard_mcp.session_manager.run():
        yield

# Docs disabled: this is a public read-only site; no need to expose the route
# and parameter inventory via /docs, /redoc, or /openapi.json.
app = FastAPI(
    title="Victorian Hansard",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

_static_dir = os.path.join(os.path.dirname(__file__), "static")
app.mount("/static", StaticFiles(directory=_static_dir), name="static")

from web.app.routers import debates as debates_router
app.include_router(debates_router.router)

from web.app.routers import speakers as speakers_router
app.include_router(speakers_router.router)

from web.app.routers import search as search_router
app.include_router(search_router.router)

from web.app.routers import rag as rag_router
app.include_router(rag_router.router)

@app.get("/about-data", response_class=HTMLResponse)
def about_data(request: Request):
    """Provenance and limitations page (hansard-bzq).

    Numbers come from web/app/corpus.py so this page cannot drift from the
    masthead, and the AI-grounding section states plainly where answers fail.
    """
    from web.app.templates_config import templates
    return templates.TemplateResponse(
        request, "about_data.html",
        context={"active_nav": "about", "compact_header": True},
    )


@app.get("/llms.txt")
def llms_txt():
    """Machine-readable description of the corpus and how agents can use it.

    Spec: docs/superpowers/specs/2026-08-18-hansard-ai-interface-design.md.
    Derived from corpus_stats() so the stated window can never go stale.
    """
    from fastapi.responses import PlainTextResponse
    from web.app.corpus import corpus_stats
    from web.app.display import human_date

    from web.app.db import get_conn
    from web.app.queries import last_refresh

    stats = corpus_stats()
    start = human_date(stats.get("coverage_start")) if stats.get("coverage_start") else "unknown"
    end = human_date(stats.get("coverage_end")) if stats.get("coverage_end") else "unknown"
    n = stats.get("speech_count")
    count = f"{n:,}" if n else "an unknown number of"
    try:
        with get_conn() as conn:
            refresh = last_refresh(conn)
    except Exception:
        refresh = None
    refresh_line = (f"- Last refresh completed {refresh['finished_at']}."
                    if refresh and refresh.get("finished_at") else
                    "- No refresh recorded in the ledger yet.")
    text = f"""# Victorian Hansard (hansard.realmindsai.com.au)

A searchable corpus of Victorian Parliament Hansard speeches, built from the
canonical Parliament of Victoria Hansard search API.

## Coverage — read this before answering anything
- {count} verbatim speeches, {start} to {end}.
- NOTHING before {start} is in this index. A person or topic absent here may
  simply predate the window (the search API only covers late 2018 onward).
- These are verbatim parliamentary records. A member asserting something does
  not make it true.
- Citations: every speech carries the official Parliament PDF URL.

## Freshness — how to read the coverage-end date
- Refreshed nightly (~04:00 Melbourne) from the Parliament API. A coverage
  end weeks in the past usually means Parliament is in recess, not that the
  corpus is stale — check /health for the last refresh outcome.
- Hansard revises proofs after first publication, so speeches from roughly
  the last 3 weeks may still change.
{refresh_line}

## Machine-readable endpoints (append &format=md or &format=json)
- /search?q=<terms>&mode=semantic|keyword|exact&format=md — ranked excerpts
  with speech ids and citations
- /members?format=md — the members index: one line per member (party
  timeline, electorate, chamber, years active, rate) plus the key to follow
  up with. Filters (q, party, chamber, status, era, sort, page) all apply.
- /members/<name>?format=md — member identity, party record, roles,
  activity, interactions
- /debate/<filename>/<section>?format=md&part=N — a whole debate in order
- /sittings/<YYYY-MM-DD>?format=md — one day's business
- /bills?format=md and /bills/<slug>?format=md — bill index and recorded
  lifecycle (no claims about a bill's ultimate fate)
- Every response opens with this coverage window so it cannot be quoted
  without its scope.

## MCP server (connect your agent)
- Endpoint: https://hansard.realmindsai.com.au/mcp (Model Context Protocol,
  streamable HTTP, stateless, no auth, rate-limited).
- Retrieval-only tools: corpus_coverage, resolve_speaker, get_speaker,
  search_hansard, get_speech, get_debate, get_sitting, list_bills, get_bill,
  aggregate, list_speeches.
- Start with corpus_coverage; resolve_speaker distinguishes "not in the
  corpus window" from "no such member".

## Recipes — tool compositions that work
- Position synthesis: resolve_speaker(name) -> search_hansard(topic,
  speaker=key) -> get_speech(ids); quote only from full text, cite pdf_url.
- Person absent: resolve_speaker says "not in the corpus window" -> report
  exactly that; absence is NOT evidence they never spoke.
- Bill lifecycle: list_bills(q=...) -> get_bill(slug) -> get_debate(date,
  section) for the reading debates it points to.
- Quote verification: search_hansard(mode=exact, query="the exact words")
  -> get_speech([id]) -> quote with the official PDF citation.
- Trend over time: aggregate(group_by=month, query=term) — keyword counts
  only; semantic matches have no cutoff and cannot be counted honestly.
- Bulk member record: resolve_speaker -> list_speeches(key, date range) ->
  get_speech in batches of at most 20 ids.
- On /search (HTTP): speaker= is an exact canonical key, not a substring —
  resolve the name first (resolve_speaker, or key: from /members?format=md).

## Human site
- https://hansard.realmindsai.com.au/ (search, members, sittings, bills)
- Provenance and limitations: /about-data
"""
    return PlainTextResponse(text, media_type="text/plain; charset=utf-8")


@app.get("/health")
def health():
    """Triage-grade health: enough to answer "is the corpus current, did last
    night's refresh go green, is anything backlogged" without SSH.

    Spec: 2026-09-01-agent-native-system-design.md (D4). Read-only, cheap
    (three small queries), and it degrades rather than 500s: a pre-006 DB
    reports last_refresh null, an unreachable DB reports db "unavailable"
    with the corpus fields null.
    """
    payload = {"status": "ok", "db": "ok" if _db_ok else "unavailable",
               "corpus_current_to": None, "last_refresh": None,
               "chunk_backlog": None}
    try:
        from web.app import queries
        from web.app.db import get_conn
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT max(date) FROM speeches WHERE date <> ''")
                payload["corpus_current_to"] = cur.fetchone()[0]
            payload["chunk_backlog"] = queries.chunk_backlog(conn)
            payload["last_refresh"] = queries.last_refresh(conn)
            payload["db"] = "ok"
    except Exception:
        payload["db"] = "unavailable"
    return JSONResponse(payload)

_COMING_SOON = """<!DOCTYPE html><html><head><title>{title} — Victorian Hansard</title>
<link rel="stylesheet" href="/static/style.css?v=2"></head>
<body style="padding:60px;font-family:serif;color:#1A1612;background:#F6F1E7">
<h1 style="font-size:32px;font-weight:600">{title}</h1>
<p style="color:#86796B">Coming soon.</p>
<a href="/" style="color:#7A1F2B">&#8592; Home</a>
</body></html>"""

BILL_PAGE_LIMIT = 30

_BILL_SORTS = {
    "recent": lambda b: (b["last_seen"] or "", b["title"]),
    "contributions": lambda b: (b["contributions"], b["title"]),
    "title": lambda b: b["title"],
}


@app.get("/bills", response_class=HTMLResponse)
def bills_index(request: Request, q: str = "", year: int | None = None,
                sort: str = "recent", all: int = 0, format: str = ""):
    """Index of bills debated in the corpus (hansard-gx0).

    One URL, two representations — htmx swaps get the rows, a browser gets the
    page (the same mistake as hansard-419 is easy to repeat here).
    """
    from web.app.templates_config import templates
    from web.app.db import get_conn
    from web.app.bills import fetch_bills

    sort = sort if sort in _BILL_SORTS else "recent"
    with get_conn() as conn:
        bills = fetch_bills(conn)

    years = sorted({b["year"] for b in bills if b["year"]}, reverse=True)

    if q:
        needle = q.strip().lower()
        bills = [b for b in bills if needle in b["formal_title"].lower()]
    if year:
        bills = [b for b in bills if b["year"] == year]

    bills.sort(key=_BILL_SORTS[sort], reverse=(sort != "title"))
    total_matching = len(bills)
    if not all and format not in ("md", "json"):
        bills = bills[:BILL_PAGE_LIMIT]

    if format in ("md", "json"):
        from fastapi.responses import PlainTextResponse
        from web.app import aiformat
        from web.app.corpus import corpus_stats
        stats = corpus_stats()
        if format == "json":
            slim = [{k: b.get(k) for k in ("formal_title", "slug", "year",
                                           "last_stage", "last_stage_date",
                                           "contributions", "first_seen",
                                           "last_seen")} for b in bills]
            return JSONResponse(aiformat.json_payload(stats, "bills index", slim))
        return PlainTextResponse(
            aiformat.format_bills_index(stats, bills, total_matching),
            media_type="text/markdown; charset=utf-8")

    context = {
        "bills": bills, "total_matching": total_matching, "years": years,
        "q": q, "year": year, "sort": sort,
        "active_nav": "bills", "compact_header": True,
    }
    if request.headers.get("HX-Request"):
        return templates.TemplateResponse(request, "partials/bill_rows.html", context=context)
    return templates.TemplateResponse(request, "bills.html", context=context)


@app.get("/bills/{slug}", response_class=HTMLResponse)
def bill_detail(request: Request, slug: str, format: str = "", full: int = 0,
                chamber: str = "", member: str = ""):
    """One bill: its recorded stages and the members who spoke.

    `chamber` and `member` narrow the page (hansard-aaq, hansard-ypk). Both are
    answered here rather than by sending the reader to another page, so the
    scope stays visible and the URL stays shareable.
    """
    from fastapi import HTTPException
    from web.app.templates_config import templates
    from web.app.db import get_conn
    from web.app.bills import fetch_bill, filter_bill_by_house, filter_bill_by_speaker

    with get_conn() as conn:
        bill = fetch_bill(conn, slug)
    if bill is None:
        raise HTTPException(404, "Bill not found")
    if format in ("md", "json"):
        from fastapi.responses import PlainTextResponse
        from web.app import aiformat
        from web.app.corpus import corpus_stats
        from web.app.queries import fetch_bill_speeches
        stats = corpus_stats()
        # full=1 backs "Copy all debate for this bill" (hansard-ioc). Following
        # a bill across every sitting day it took is the reason this page
        # exists, so the copy control has to be able to hand that whole thing
        # over — no truncation, per hansard-7pk; copy.js confirms above 1MB.
        if full:
            with get_conn() as conn:
                rows = fetch_bill_speeches(conn, bill["formal_title"],
                                           speaker_key=member or None)
            # The scope has to travel with the block: an AI handed one member's
            # contributions must not read them as the whole bill's debate.
            who = f", {member}" if member else ""
            if format == "json":
                return JSONResponse(aiformat.json_payload(
                    stats, f"bill: {bill['formal_title']}{who}", rows))
            return PlainTextResponse(
                aiformat.format_speeches(
                    stats, f"bill: {bill['formal_title']}{who}",
                    f"{len(rows)} contributions, full text"
                    + (f", {member} only" if member else ""),
                    rows, full=True,
                    source_url=f"{aiformat.SITE}/bills/{slug}",
                    notes=(aiformat.BILL_STATUS_NOTE,)),
                media_type="text/markdown; charset=utf-8")
        if format == "json":
            return JSONResponse(aiformat.json_payload(
                stats, f"bill: {bill['formal_title']}", [bill]))
        return PlainTextResponse(aiformat.format_bill(stats, bill),
                                 media_type="text/markdown; charset=utf-8")

    view = filter_bill_by_house(bill, chamber or None)
    view = filter_bill_by_speaker(view, member or None)
    member_speeches = []
    if member:
        from web.app.queries import fetch_bill_speeches
        with get_conn() as conn:
            member_speeches = fetch_bill_speeches(
                conn, bill["formal_title"], speaker_key=member)
    return templates.TemplateResponse(request, "bill.html", context={
        "bill": view,
        "unfiltered": bill,
        "chamber": chamber,
        "member": member,
        "member_speeches": member_speeches,
        "active_nav": "bills", "compact_header": True,
    })

@app.get("/sittings", response_class=HTMLResponse)
def sittings_index(request: Request):
    """Browse the corpus by sitting day (hansard-cbi).

    Search answers "what was said about X"; this answers "what happened on a
    given day", which search cannot — you cannot search a date and get the
    day's business.
    """
    from web.app.templates_config import templates
    from web.app.db import get_conn
    from web.app.sittings import fetch_sitting_days, group_by_period

    with get_conn() as conn:
        days = fetch_sitting_days(conn)
    return templates.TemplateResponse(request, "sittings.html", context={
        "years": group_by_period(days),
        "active_nav": "sittings",
        "compact_header": True,
    })


SPEECH_SQL = """
SELECT s.id, s.speaker, s.text, s.date, s.section_header, s.activity_type,
       s.house, s.pdf_url, s.filename,
       coalesce(sp.display_name, s.speaker) AS display_name,
       sp.party, sp.electorate
FROM speeches s
LEFT JOIN speakers sp ON s.speaker_key = sp.name
WHERE s.id = %s
"""


@app.get("/speech/{speech_id}")
def speech_detail(speech_id: int, format: str = "md"):
    """One contribution, in full, as markdown (hansard-7pk).

    The single-passage copy target. Markdown only — nothing links here as a
    page, and the web UI already renders speeches inside their debate.
    """
    from fastapi import HTTPException
    from fastapi.responses import PlainTextResponse
    from web.app.db import get_conn
    from web.app import aiformat
    from web.app.corpus import corpus_stats
    import psycopg2.extras

    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(SPEECH_SQL, [speech_id])
            row = cur.fetchone()
    if row is None:
        raise HTTPException(404, "No such speech")

    stats = corpus_stats()
    row = dict(row)
    if format == "json":
        return JSONResponse(aiformat.json_payload(stats, "one contribution", [row]))
    return PlainTextResponse(aiformat.format_speech(stats, row),
                             media_type="text/markdown; charset=utf-8")


@app.get("/sittings/{sitting_date}", response_class=HTMLResponse)
def sitting_day(request: Request, sitting_date: str, format: str = "",
                full: int = 0):
    """One sitting day's business, busiest debate first."""
    import datetime as _dt
    from fastapi import HTTPException
    from web.app.templates_config import templates
    from web.app.db import get_conn
    from web.app.display import human_date
    from web.app.sittings import fetch_day

    try:
        parsed = _dt.date.fromisoformat(sitting_date)
    except ValueError:
        raise HTTPException(404, "Not a sitting date")

    with get_conn() as conn:
        debates = fetch_day(conn, sitting_date)
    if not debates:
        raise HTTPException(404, f"No sitting recorded for {sitting_date}")

    if format in ("md", "json"):
        from fastapi.responses import PlainTextResponse
        from web.app import aiformat
        from web.app.corpus import corpus_stats
        from web.app.queries import fetch_sitting_speeches
        stats = corpus_stats()
        # full=1 is what the "Copy this sitting" control asks for: the day's
        # speeches, not its table of contents (hansard-8no). The index variant
        # stays the default — it is genuinely useful for orientation, and it
        # says plainly that it carries no speech text.
        if full:
            with get_conn() as conn:
                rows = fetch_sitting_speeches(conn, sitting_date)
            if format == "json":
                return JSONResponse(aiformat.json_payload(
                    stats, f"sitting day: {sitting_date}", rows))
            return PlainTextResponse(
                aiformat.format_speeches(
                    stats, f"sitting day: {human_date(sitting_date)}",
                    f"{len(rows)} contributions, full text",
                    rows, full=True,
                    source_url=f"{aiformat.SITE}/sittings/{sitting_date}"),
                media_type="text/markdown; charset=utf-8")
        if format == "json":
            return JSONResponse(aiformat.json_payload(
                stats, f"sitting day: {sitting_date}", debates))
        return PlainTextResponse(
            aiformat.format_sitting(stats, sitting_date, debates),
            media_type="text/markdown; charset=utf-8")

    official = next((d["pdf_url"] for d in debates if d.get("pdf_url")), None)
    return templates.TemplateResponse(request, "sitting_day.html", context={
        "debates": debates,
        "label": human_date(sitting_date),
        # ISO form for machine URLs (the copy-for-AI target); the prose label
        # above is what the page renders.
        "date_iso": sitting_date,
        "weekday": parsed.strftime("%A"),
        "official_pdf": official,
        "active_nav": "sittings",
        "compact_header": True,
    })



# --- MCP server (AI-native interface, bead hansard-a7e) ----------------------
# Mounted last so every route above wins first; the sub-app answers /mcp.
# Stateless streamable HTTP, retrieval-only tools — see web/app/mcp_server.py.
from web.app import csp as _csp
from web.app import rate_limit as _rate_limit
from web.app.config import settings as _settings
from web.app.mcp_server import mcp as _hansard_mcp


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    """Send the script policy and its two companions on every response.

    Bead security-89v for the CSP; X-Frame-Options and X-Content-Type-Options
    are here for a specific reason. They reach visitors today only because the
    Cloudflare zone Transform Rule adds them (security-56s). That same rule
    REPLACES this app's Content-Security-Policy with `frame-ancestors 'self'`
    — measured, see web/app/csp.py — so hansard has to be excluded from it,
    exactly as the apex and www hosts already are. Those two were excluded
    because they carry their own headers; sending ours here is what earns
    hansard the same exclusion without losing XFO/XCTO in the process.

    In the app rather than in nginx on purpose. nginx's `add_header` does not
    inherit into sibling location blocks, so a CSP added next to the /static/
    alias would cover stylesheets and cover no HTML document at all — the exact
    shape of a policy that looks present and protects nothing. Here it wraps
    every route including the mounted /mcp sub-app, and it travels with the app
    whether or not nginx is the thing in front of it.

    The nonce is minted per response and published on request.state so Jinja can
    reach it as request.state.csp_nonce — Starlette's request.state is backed by
    the ASGI scope, so the Request the endpoint builds sees the same value.
    """
    request.state.csp_nonce = _csp.new_nonce()
    response = await call_next(request)
    response.headers[_csp.header_name(_settings.csp_enforce)] = (
        _csp.build_policy(request.state.csp_nonce))
    # Same values the zone rule sets, so the swap is a no-op for visitors.
    # While hansard is still in the rule these are simply set twice.
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.middleware("http")
async def _mcp_rate_limit(request: Request, call_next):
    """Open endpoint, but not a free-for-all: token bucket per real client.

    Burst of 10 then 2 req/s sustained — an MCP handshake (initialize,
    notifications/initialized, tools/list) is a millisecond burst, and a
    min-interval limiter 429'd every legitimate client's second request.
    The key comes from CF-Connecting-IP / X-Forwarded-For because the app
    sits behind cloudflared: the socket peer is always localhost, which
    would give every visitor one shared bucket."""
    if request.url.path.startswith("/mcp"):
        peer = request.client.host if request.client else "unknown"
        key = _rate_limit.client_key(request.headers, peer)
        if not _rate_limit.allow_burst(f"mcp:{key}"):
            return JSONResponse(
                {"error": "rate_limited",
                 "detail": "Rate limited — retry shortly."},
                status_code=429)
    return await call_next(request)


# streamable_http_app() must be called at import time: it lazily creates the
# session manager that the lifespan above runs.
app.mount("/", _hansard_mcp.streamable_http_app())
