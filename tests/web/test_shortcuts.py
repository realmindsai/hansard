"""The search keyboard shortcut (hansard-rff).

The masthead advertised `Ctrl K` / `⌘K` with a platform-aware label swap, and
there was no key handler anywhere in the codebase — `rg "keydown|metaKey|ctrlKey"`
over the templates and static JS returned nothing. The site promised a shortcut
it had never implemented, and the platform-correct glyph made it look more real.

Note on coverage: the masthead control is an <a href="/search"> pill, not an
input, so on most pages there is no field to focus and the binding must
navigate. Actually pressing the key needs a browser — tests/e2e needs playwright,
which is not installed — so these assert the wiring and the honesty of the hint,
and the behaviour itself is verified in a browser. That gap is real and is
better stated than papered over.
"""
import re
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[2] / "web" / "app" / "static"


@pytest.fixture(scope="module")
def shortcuts_js():
    path = STATIC / "shortcuts.js"
    if not path.exists():
        pytest.fail("web/app/static/shortcuts.js is missing")
    return path.read_text("utf-8")


class TestHandlerExists:
    def test_a_keydown_handler_is_registered(self, shortcuts_js):
        assert "keydown" in shortcuts_js

    def test_it_binds_the_advertised_key(self, shortcuts_js):
        assert "metaKey" in shortcuts_js and "ctrlKey" in shortcuts_js
        assert re.search(r"""['"]k['"]""", shortcuts_js, re.IGNORECASE)

    def test_it_prevents_the_browser_default(self, shortcuts_js):
        """Without this the browser's own Ctrl-K wins and ours never runs."""
        assert "preventDefault" in shortcuts_js

    def test_it_does_not_hijack_typing_in_other_fields(self, shortcuts_js):
        """A global key handler that fires mid-sentence is a worse bug."""
        assert "INPUT" in shortcuts_js or "TEXTAREA" in shortcuts_js

    def test_it_focuses_a_field_when_one_is_present(self, shortcuts_js):
        assert "focus" in shortcuts_js

    def test_it_navigates_when_no_field_is_present(self, shortcuts_js):
        """The masthead control is a link on every page but /search."""
        assert "/search" in shortcuts_js


class TestPageWiring:
    def test_every_page_loads_the_shortcut_script(self, client):
        html = client.get("/").text
        assert "/static/shortcuts.js" in html

    def test_the_script_is_content_hash_versioned(self, client):
        """Stale-cache bugs already cost this site one unstyled release."""
        html = client.get("/").text
        match = re.search(r"/static/shortcuts\.js\?v=([0-9a-f]+)", html)
        assert match, "shortcuts.js is not cache-busted"
        assert match.group(1) != "0"

    def test_the_hint_is_still_shown(self, client):
        assert "data-shortcut-hint" in client.get("/").text

    def test_the_search_page_has_a_field_to_focus(self, client):
        """The behaviour on /search depends on this input existing."""
        assert 'name="q"' in client.get("/search").text
