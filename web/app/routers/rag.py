from fastapi import APIRouter, Request, Form
from fastapi.responses import HTMLResponse, StreamingResponse
from urllib.parse import quote
from html import escape
from ..search import hybrid_search
from ..db import get_conn
from ..config import settings
from ..rate_limit import allow
from ..templates_config import templates
from .. import ask_cache
from .. import queries
from hansard.names import canonical_key
from markupsafe import Markup
import httpx
import llm
import json
import logging

router = APIRouter()

logger = logging.getLogger("hansard.rag")

# Shown to the user in place of provider internals. Must contain no markup —
# it is JSON-encoded and inserted via the same path as normal answer tokens.
FRIENDLY_ERROR = (
    "The answer service is temporarily unavailable — search still works. "
    "We've been notified and are looking into it."
)


def _notify_slack(exc: Exception, q: str) -> None:
    """Best-effort ops alert. Never raises; skipped when no webhook is set."""
    url = settings.slack_webhook_url
    if not url:
        return
    try:
        httpx.post(
            url,
            json={
                "text": (
                    f":rotating_light: hansard /ask failed\n"
                    f"query: {q!r}\n```{type(exc).__name__}: {exc}```"
                )
            },
            timeout=5.0,
        )
    except Exception:
        logger.exception("Slack notification failed")


def _friendly_error_stream():
    yield f"data: {json.dumps(FRIENDLY_ERROR)}\n\n"
    yield "data: [DONE]\n\n"



def _resolve_speaker_display(conn, speaker_key: str) -> str:
    """Display name for a "scoped to {display_name}" chip; falls back to the
    raw key if the key doesn't resolve (e.g. a stale/mistyped link)."""
    try:
        out = queries.resolve_speaker(conn, speaker_key)
    except Exception:
        logger.exception("speaker resolution failed for %r", speaker_key)
        return speaker_key
    if out["verdict"] == "matched":
        c = out["candidates"][0]
        return c.get("display_name") or c["name"]
    return speaker_key


@router.get("/ask", response_class=HTMLResponse)
def ask_page(request: Request, q: str = "", refresh: int = 0, speaker: str = ""):
    """Render the Ask page.

    Serves a stored answer when one exists for this question at the current
    corpus, so a back-navigation or a shared link does not silently re-run the
    pipeline and buy another answer (hansard-rv9). `?refresh=1` forces a fresh
    generation — that is the only thing that should.

    `?speaker=<canonical key>` scopes the question to one member (the key
    comes from a link on that member's profile page); the page renders a
    "scoped to {display_name}" chip with an × to drop back to the unscoped
    question.
    """
    speaker_key = canonical_key(speaker.strip()) or None if speaker.strip() else None
    speaker_display = None
    cached = None
    if q and not refresh:
        try:
            with get_conn() as conn:
                cached = ask_cache.lookup(conn, q, speaker_key=speaker_key)
                if speaker_key:
                    speaker_display = _resolve_speaker_display(conn, speaker_key)
        except Exception:
            # A cache miss and a broken cache should look the same to the user.
            logger.exception("ask cache lookup failed for %r", q)
    elif speaker_key:
        try:
            with get_conn() as conn:
                speaker_display = _resolve_speaker_display(conn, speaker_key)
        except Exception:
            logger.exception("speaker resolution failed for %r", speaker_key)

    context = {
        "q": q,
        "active_nav": "ask",
        "compact_header": True,
        "speaker_key": speaker_key or "",
        "speaker_display": speaker_display,
        "cached_answer": ask_cache.render_answer_html(cached["answer"]) if cached else None,
        "cached_citations": Markup(cached["citations_html"] or "") if cached else None,
        "cached_at": cached["created_at"] if cached else None,
    }
    return templates.TemplateResponse(request, "ask.html", context=context)


@router.post("/ask")
def ask(request: Request, q: str = Form(...), speaker: str = Form(default="")):
    ip = request.client.host if request.client else "unknown"
    if not allow(ip, settings.rag_rate_limit_seconds):
        return HTMLResponse("<p>Rate limited — please wait a few seconds.</p>", status_code=429)

    # The `speaker` form field carries a canonical key from the profile-page
    # link (see ask.html); canonicalise defensively so a raw display spelling
    # still scopes correctly instead of silently matching nothing.
    speaker_key = canonical_key(speaker.strip()) or None if speaker.strip() else None

    try:
        with get_conn() as conn:
            chunks = hybrid_search(conn, q, speaker_key=speaker_key, limit=10)
    except Exception as e:
        # Embed endpoint or DB failure — without this, the user gets a raw 500
        # and nobody is told.
        logger.exception("search failed during /ask for query %r", q)
        _notify_slack(e, q)
        return StreamingResponse(_friendly_error_stream(), media_type="text/event-stream")

    if not chunks:
        def no_results():
            yield "data: <p>No relevant speeches found for that query.</p>\n\n"
            yield "data: [DONE]\n\n"
        return StreamingResponse(no_results(), media_type="text/event-stream")

    shown = chunks[:6]

    context_text = "\n\n".join(
        f"[{i+1}] [{c.get('speaker') or 'Unknown'}, {c['metadata'].get('date', '')}]: {c['chunk_text']}"
        for i, c in enumerate(shown)
    )
    prompt = (
        "You are analysing Victorian parliamentary Hansard records.\n"
        "Answer the following question using ONLY the excerpts below.\n"
        "Reference sources by number using [1], [2] etc. — numbers correspond "
        "to the excerpts listed above in order. For each claim, cite the source "
        "number inline, e.g. 'Housing costs rose [1].'\n"
        "If the excerpts don't contain the answer, say so.\n\n"
        f"Question: {q}\n\n"
        f"Excerpts:\n{context_text}\n\nAnswer:"
    )

    def _citation(idx: int, c: dict) -> str:
        meta = c["metadata"] or {}
        # Prefer the canonical speeches.* values from the JOIN; fall back to chunk metadata.
        fname = c.get("speech_filename") or meta.get("filename", "")
        section = c.get("speech_section_header") or meta.get("section_header", "")
        speaker = c.get("speaker") or meta.get("speaker") or "Unknown"
        date = meta.get("date", "") or ""
        party = (c.get("speaker_party") or "").strip()
        debate_title = c.get("debate_title") or section or ""
        house = c.get("house") or ""
        pdf_url = c.get("pdf_url") or ""

        chunk_text = (c.get("chunk_text") or "").strip()
        if len(chunk_text) > 240:
            quote_text = chunk_text[:240].rsplit(" ", 1)[0] + "…"
        else:
            quote_text = chunk_text

        debate_url = f"/debate/{quote(fname, safe='')}/{quote(section, safe='')}"

        # Party tag — only render the coloured pill for parties we have a class for.
        party_known = {"ALP", "LIB", "NAT", "GRN", "IND"}
        if party.upper() in party_known:
            party_html = (
                f"<span class='vh-party vh-party--{escape(party.upper())}'>"
                f"{escape(party.upper())}</span>"
            )
        elif party:
            party_html = f"<span class='vh-party vh-party--IND'>{escape(party)}</span>"
        else:
            party_html = ""

        meta_bits = []
        if speaker:
            meta_bits.append(f"<strong>{escape(speaker)}</strong>")
        if party_html:
            meta_bits.append(party_html)
        if house:
            meta_bits.append(escape(house))
        if date:
            meta_bits.append(escape(date))
        if debate_title:
            meta_bits.append(f"<em>{escape(debate_title)}</em>")
        meta_row = " · ".join(meta_bits)

        actions = [
            f"<a class='vh-link' href='{debate_url}'>Full speech →</a>"
        ]
        if pdf_url:
            actions.append(
                f"<a class='vh-link' href='{escape(pdf_url)}' target='_blank' rel='noopener'>"
                f"Original PDF ↗</a>"
            )
        actions_row = " · ".join(actions)

        return (
            f"<div class='vh-source' id='src-{idx}'>"
            f"<div class='vh-source__num'>[{idx}]</div>"
            "<div>"
            f"<blockquote class='vh-source__quote'>“{escape(quote_text)}”</blockquote>"
            f"<div class='vh-source__meta'>{meta_row}</div>"
            f"<div class='vh-source__meta' style='margin-top:6px'>{actions_row}</div>"
            "</div>"
            "</div>"
        )

    citations_html = (
        "<div class='vh-eyebrow' style='margin-bottom:10px'>"
        f"Sources · {len(shown)} of {len(chunks)} shown"
        "</div>"
        + "".join(_citation(i + 1, c) for i, c in enumerate(shown))
    )

    def stream():
        parts: list[str] = []
        try:
            model = llm.get_model(settings.llm_model)
            response = model.prompt(prompt)
            # Open the answer wrapper, stream tokens, then signal a clean section
            # break before sending the citations block. The JS routes on the
            # SECTION_BREAK marker rather than trying to parse raw </div> text
            # (which previously leaked into the answer body — see Bug 1).
            yield "data: <div class='rag-answer'>\n\n"
            for token in response:
                parts.append(token)
                yield f"data: {json.dumps(token)}\n\n"
            yield "data: __SECTION_BREAK__\n\n"
            yield f"data: {json.dumps(citations_html)}\n\n"

            # Persist only a complete answer, so an interrupted stream is not
            # cached and replayed as if it were the whole thing (hansard-rv9).
            answer = "".join(parts).strip()
            if answer:
                try:
                    with get_conn() as conn:
                        ask_cache.store(conn, q, answer, citations_html, speaker_key=speaker_key)
                except Exception:
                    # Caching is an optimisation; never let it break a response
                    # the user has already received.
                    logger.exception("ask cache store failed for %r", q)
        except Exception as e:
            # Provider internals must not reach the page (they used to be
            # dumped raw here, double-escaped by the client). Log + alert,
            # then emit a JSON-encoded message so the client renders it
            # through the normal token path.
            logger.exception("LLM stream failed during /ask for query %r", q)
            _notify_slack(e, q)
            yield f"data: {json.dumps(FRIENDLY_ERROR)}\n\n"
        finally:
            yield "data: [DONE]\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")
