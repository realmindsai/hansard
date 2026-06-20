import os
import re
from fastapi.templating import Jinja2Templates
from markupsafe import Markup, escape

_tpl_dir = os.path.join(os.path.dirname(__file__), "templates")
templates = Jinja2Templates(directory=_tpl_dir)


def _mark_terms(text: str, query: str) -> Markup:
    """HTML-escape text then wrap each query term in <mark>."""
    escaped = str(escape(text))
    for term in query.split():
        pattern = re.compile(re.escape(term), re.IGNORECASE)
        escaped = pattern.sub(lambda m: f"<mark>{m.group()}</mark>", escaped)
    return Markup(escaped)


def _safe_snippet(snippet: str) -> Markup:
    """Render a ts_headline snippet safely.

    Postgres ts_headline wraps matches in <b>...</b> but does NOT HTML-escape
    the surrounding source text, so emitting it with `| safe` would render any
    HTML present in chunk_text (stored XSS). Escape the whole snippet, then
    restore only the <b> highlight markers.
    """
    escaped = str(escape(snippet))
    escaped = escaped.replace("&lt;b&gt;", "<b>").replace("&lt;/b&gt;", "</b>")
    return Markup(escaped)


templates.env.filters["mark_terms"] = _mark_terms
templates.env.filters["safe_snippet"] = _safe_snippet
