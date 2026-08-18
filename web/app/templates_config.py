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


def _thousands(value) -> str:
    """Group a count with thousands separators; em dash when unknown."""
    if value is None:
        return "—"
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return str(value)


templates.env.filters["mark_terms"] = _mark_terms
templates.env.filters["safe_snippet"] = _safe_snippet

# Display helpers (see web/app/display.py for why these are render-time only).
from .display import (human_date, sentence_case_title, is_procedural,  # noqa: E402
                      paragraphs, pick_quote)

templates.env.filters["human_date"] = human_date
templates.env.filters["bill_title"] = sentence_case_title
templates.env.filters["thousands"] = _thousands
templates.env.filters["paragraphs"] = paragraphs
templates.env.tests["procedural"] = is_procedural
templates.env.globals["pick_quote"] = pick_quote

# Corpus-wide numbers are exposed as globals so the masthead in base.html does
# not depend on every route remembering to pass them. Imported lazily inside the
# callables to avoid a circular import via db -> config.
def _corpus_stats():
    from .corpus import corpus_stats
    return corpus_stats()


def _coverage_sentence():
    from .corpus import coverage_sentence
    return coverage_sentence()


templates.env.globals["corpus"] = _corpus_stats
templates.env.globals["coverage_sentence"] = _coverage_sentence

def _mcp_endpoint():
    """Public MCP URL. Taken from aiformat.SITE so the connect instructions and
    the machine-readable citations can never name different hosts."""
    from .aiformat import SITE
    return f"{SITE}/mcp"


templates.env.globals["mcp_endpoint"] = _mcp_endpoint()


# Cache-busting: version follows file contents, so an edited stylesheet is
# always fetched fresh and nobody has to remember to bump a number.
from .assets import css_version, js_version  # noqa: E402

templates.env.globals["css_v"] = css_version()
templates.env.globals["copy_js_v"] = js_version("copy.js")
templates.env.globals["shortcuts_js_v"] = js_version("shortcuts.js")
