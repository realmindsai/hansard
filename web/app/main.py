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


@app.get("/health")
def health():
    return JSONResponse({"status": "ok", "db": "ok" if _db_ok else "unavailable"})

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
                sort: str = "recent", all: int = 0):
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
    if not all:
        bills = bills[:BILL_PAGE_LIMIT]

    context = {
        "bills": bills, "total_matching": total_matching, "years": years,
        "q": q, "year": year, "sort": sort,
        "active_nav": "bills", "compact_header": True,
    }
    if request.headers.get("HX-Request"):
        return templates.TemplateResponse(request, "partials/bill_rows.html", context=context)
    return templates.TemplateResponse(request, "bills.html", context=context)


@app.get("/bills/{slug}", response_class=HTMLResponse)
def bill_detail(request: Request, slug: str):
    """One bill: its recorded stages and the members who spoke."""
    from fastapi import HTTPException
    from web.app.templates_config import templates
    from web.app.db import get_conn
    from web.app.bills import fetch_bill

    with get_conn() as conn:
        bill = fetch_bill(conn, slug)
    if bill is None:
        raise HTTPException(404, "Bill not found")
    return templates.TemplateResponse(request, "bill.html", context={
        "bill": bill, "active_nav": "bills", "compact_header": True,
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


@app.get("/sittings/{sitting_date}", response_class=HTMLResponse)
def sitting_day(request: Request, sitting_date: str):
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

    official = next((d["pdf_url"] for d in debates if d.get("pdf_url")), None)
    return templates.TemplateResponse(request, "sitting_day.html", context={
        "debates": debates,
        "label": human_date(sitting_date),
        "weekday": parsed.strftime("%A"),
        "official_pdf": official,
        "active_nav": "sittings",
        "compact_header": True,
    })

