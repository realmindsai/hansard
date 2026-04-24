"""FastAPI application factory for the Hansard web browser."""
import math
import os
from pathlib import Path
from urllib.parse import quote, unquote

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from . import queries

_TEMPLATES_DIR = Path(__file__).parent / "templates"


def _short_name(filename: str) -> str:
    """Return a readable label from a raw filename path."""
    return Path(filename).stem if filename else "—"


def create_app(db_path: str) -> FastAPI:
    app = FastAPI(title="Hansard Browser", docs_url=None, redoc_url=None)
    templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))

    templates.env.globals["url_encode"] = lambda s: quote(str(s), safe="")
    templates.env.globals["short_name"] = _short_name

    # ------------------------------------------------------------------ home
    @app.get("/", response_class=HTMLResponse)
    async def home(request: Request):
        stats = queries.get_stats(db_path)
        recent = queries.get_recent_debates(db_path)
        return templates.TemplateResponse(
            request, "home.html", {"stats": stats, "recent": recent}
        )

    # --------------------------------------------------------------- debates
    @app.get("/debates", response_class=HTMLResponse)
    async def debates(request: Request, page: int = 1):
        per_page = 25
        debate_list, total = queries.get_debates(db_path, page, per_page)
        return templates.TemplateResponse(
            request,
            "debates.html",
            {
                "debates": debate_list,
                "page": page,
                "total_pages": queries.total_pages(total, per_page),
                "total": total,
            },
        )

    # ---------------------------------------------------------------- debate
    @app.get("/debate/{filename:path}", response_class=HTMLResponse)
    async def debate(request: Request, filename: str):
        filename = unquote(filename)
        speeches = queries.get_debate(db_path, filename)
        return templates.TemplateResponse(
            request,
            "debate.html",
            {
                "filename": filename,
                "speeches": speeches,
                "date": speeches[0]["date"] if speeches else None,
            },
        )

    # --------------------------------------------------------------- speakers
    @app.get("/speakers", response_class=HTMLResponse)
    async def speakers(request: Request):
        return templates.TemplateResponse(
            request, "speakers.html", {"speakers": queries.get_speakers(db_path)}
        )

    # ---------------------------------------------------------------- speaker
    @app.get("/speaker/{name:path}", response_class=HTMLResponse)
    async def speaker(request: Request, name: str):
        name = unquote(name)
        speeches = queries.get_speaker_speeches(db_path, name)
        return templates.TemplateResponse(
            request, "speaker.html", {"name": name, "speeches": speeches}
        )

    # ---------------------------------------------------------------- search
    @app.get("/search", response_class=HTMLResponse)
    async def search(request: Request, q: str = "", page: int = 1):
        per_page = 20
        results, total = ([], 0)
        if q.strip():
            results, total = queries.search_texts(db_path, q.strip(), page, per_page)
        return templates.TemplateResponse(
            request,
            "search.html",
            {
                "q": q,
                "results": results,
                "total": total,
                "page": page,
                "total_pages": queries.total_pages(total, per_page),
            },
        )

    return app


def get_app() -> FastAPI:
    """No-arg factory for uvicorn --factory. Reads HANSARD_DB env var."""
    db_path = os.environ.get("HANSARD_DB", "parliament_hansard.db")
    return create_app(db_path)
