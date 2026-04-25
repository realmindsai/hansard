from fastapi import APIRouter, Request, Form
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from ..search import hybrid_search
from ..db import get_conn
from ..config import settings
from ..rate_limit import allow
import llm
import json
import os

router = APIRouter()
_tpl_dir = os.path.join(os.path.dirname(__file__), "..", "templates")
templates = Jinja2Templates(directory=_tpl_dir)



@router.get("/ask", response_class=HTMLResponse)
def ask_page(request: Request, q: str = ""):
    return templates.TemplateResponse(
        request, "ask.html",
        context={"q": q, "active_nav": "ask", "compact_header": True}
    )


@router.post("/ask")
def ask(request: Request, q: str = Form(...), speaker: str = Form(default="")):
    ip = request.client.host if request.client else "unknown"
    if not allow(ip, settings.rag_rate_limit_seconds):
        return HTMLResponse("<p>Rate limited — please wait a few seconds.</p>", status_code=429)

    with get_conn() as conn:
        chunks = hybrid_search(conn, q, speaker=speaker.strip() or None, limit=10)

    if not chunks:
        def no_results():
            yield "data: <p>No relevant speeches found for that query.</p>\n\n"
            yield "data: [DONE]\n\n"
        return StreamingResponse(no_results(), media_type="text/event-stream")

    context_text = "\n\n".join(
        f"[{c.get('speaker') or 'Unknown'}, {c['metadata'].get('date', '')}]: {c['chunk_text']}"
        for c in chunks
    )
    prompt = (
        "You are analysing Victorian parliamentary Hansard records.\n"
        "Answer the following question using ONLY the excerpts below.\n"
        "For each claim, cite the speaker and date in brackets.\n"
        "If the excerpts don't contain the answer, say so.\n\n"
        f"Question: {q}\n\n"
        f"Excerpts:\n{context_text}\n\nAnswer:"
    )

    def _citation(c: dict) -> str:
        meta = c["metadata"]
        fname = meta.get("filename", "")
        section = meta.get("section_header", "")
        speaker = c.get("speaker") or "Unknown"
        date = meta.get("date", "")
        return f"<a href='/debate/{fname}/{section}'>{speaker} — {date}</a>\n"

    citations_html = "".join(_citation(c) for c in chunks[:5])

    def stream():
        try:
            model = llm.get_model(settings.llm_model)
            response = model.prompt(prompt)
            yield "data: <div class='rag-answer'>\n\n"
            for token in response:
                yield f"data: {json.dumps(token)}\n\n"
            yield "data: </div>\n\n"
            yield f"data: <div class='citations'>{citations_html}</div>\n\n"
        except Exception as e:
            yield f"data: <p>Error: {e}</p>\n\n"
        finally:
            yield "data: [DONE]\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")
