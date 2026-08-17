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

@app.get("/bills", response_class=HTMLResponse)
def bills():
    return _COMING_SOON.format(title="Topics &amp; Bills")

@app.get("/sittings", response_class=HTMLResponse)
def sittings():
    return _COMING_SOON.format(title="Sittings")

@app.get("/reading-room", response_class=HTMLResponse)
def reading_room():
    return _COMING_SOON.format(title="Reading Room")
