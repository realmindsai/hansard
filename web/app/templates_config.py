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


templates.env.filters["mark_terms"] = _mark_terms
