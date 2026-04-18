"""
Root conftest.py — runs before any test collection.

The `site/` package conflicts with the stdlib `site` module.  We register
our local package into sys.modules here so that `from site.app.search import …`
works in tests.
"""

import importlib.util
import pathlib
import sys

_SITE_DIR = pathlib.Path(__file__).parent / "site"


def _register_site_package() -> None:
    """Load site/__init__.py as the 'site' package in sys.modules."""
    if not _SITE_DIR.is_dir():
        return

    spec = importlib.util.spec_from_file_location(
        "site",
        str(_SITE_DIR / "__init__.py"),
        submodule_search_locations=[str(_SITE_DIR)],
    )
    if spec is None or spec.loader is None:
        return

    our_site = importlib.util.module_from_spec(spec)
    sys.modules["site"] = our_site
    spec.loader.exec_module(our_site)  # type: ignore[union-attr]


_register_site_package()
