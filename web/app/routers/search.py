from fastapi import APIRouter, Request, Form
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from ..search import hybrid_search
from ..db import get_conn
import os

router = APIRouter()
_tpl_dir = os.path.join(os.path.dirname(__file__), "..", "templates")
templates = Jinja2Templates(directory=_tpl_dir)


@router.get("/search/overlay", response_class=HTMLResponse)
def search_overlay(request: Request):
    return templates.TemplateResponse(request, "partials/search_overlay.html", context={})


@router.get("/search", response_class=HTMLResponse)
def search_page(request: Request):
    return templates.TemplateResponse(
        request, "search.html",
        context={"results": [], "query": "", "active_nav": "search", "compact_header": True}
    )


@router.post("/search", response_class=HTMLResponse)
def do_search(request: Request, q: str = Form(...), speaker: str = Form(default="")):
    with get_conn() as conn:
        results = hybrid_search(conn, q, speaker=speaker.strip() or None, limit=20)
    return templates.TemplateResponse(
        request, "partials/search_results.html",
        context={"results": results, "query": q, "active_nav": "search", "compact_header": True}
    )
