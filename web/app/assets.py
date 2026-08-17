"""Cache-busting for static assets.

base.html requested style.css?v=2 while the stylesheet was appended to many
times, so browsers kept serving a cached copy and new rules silently never
applied — a homepage section rendered completely unstyled that way. The version
now follows the file's contents, so it changes exactly when the file does and
never needs remembering.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

_STATIC = Path(__file__).parent / "static"


def asset_version(path: Path) -> str:
    """Short content hash for a static file; stable input, stable output."""
    try:
        digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        # A missing asset should not take down every page that links it.
        return "0"
    return digest[:8]


def css_version() -> str:
    return asset_version(_STATIC / "style.css")


def js_version(name: str) -> str:
    return asset_version(_STATIC / name)
