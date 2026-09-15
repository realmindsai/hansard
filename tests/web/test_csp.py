"""Content-Security-Policy: the script policy, and its fit to the real frontend.

hansard is a public, anonymous UI, so a CSP is the only thing standing between
an injected string and script execution. `frame-ancestors` alone (which is all
the Cloudflare zone Transform Rule adds) does nothing for that — the estate's
own detector says so in as many words:

    surface_monitor/checks/headers.py
    summary  = "Content-Security-Policy lacks script-src/default-src directive"

These tests are DB-free on purpose. They hit `/static/style.css`, which the
app's StaticFiles mount serves without touching Postgres, so the script policy
is verified on every run instead of skipping silently when no tunnel is up.

The template-scanning tests are the ones that matter most over time: a policy
tuned by hand against today's frontend rots the moment someone adds a CDN or an
inline <script>. Those tests make the frontend fail the suite instead of the
page failing the visitor.
"""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TEMPLATES = Path(__file__).resolve().parents[2] / "web" / "app" / "templates"
STATIC = Path(__file__).resolve().parents[2] / "web" / "app" / "static"

# DB-free: the app's own StaticFiles mount answers this, and the CSP middleware
# wraps the whole app, mounts included.
PROBE = "/static/style.css"


def parse_csp(policy: str) -> dict[str, list[str]]:
    """Split a policy string into {directive: [source-expression, ...]}."""
    out: dict[str, list[str]] = {}
    for part in policy.split(";"):
        tokens = part.split()
        if tokens:
            out[tokens[0].lower()] = tokens[1:]
    return out


def template_text() -> str:
    return "\n".join(p.read_text() for p in sorted(TEMPLATES.rglob("*.html")))


def external_hosts(pattern: str, text: str) -> set[str]:
    """Origins (scheme://host) matched by `pattern`'s first group."""
    return {
        re.match(r"https?://[^/\"')]+", url).group(0)
        for url in re.findall(pattern, text)
        if url.startswith("http")
    }


@pytest.fixture(scope="module")
def csp_client():
    """A client with no Postgres dependency — see the module docstring."""
    from web.app.main import app
    return TestClient(app)


@pytest.fixture(scope="module")
def policy(csp_client):
    """The policy the app actually sends, whichever header carries it."""
    r = csp_client.get(PROBE)
    assert r.status_code == 200
    header = (r.headers.get("content-security-policy")
              or r.headers.get("content-security-policy-report-only"))
    assert header, "no Content-Security-Policy header on the response"
    return parse_csp(header)


# --- the finding this work closes -------------------------------------------

def test_response_carries_a_content_security_policy(csp_client):
    r = csp_client.get(PROBE)
    assert ("content-security-policy" in r.headers
            or "content-security-policy-report-only" in r.headers)


def test_policy_has_a_script_src_or_default_src_directive(policy):
    """The exact predicate surface_monitor/checks/headers.py:46-60 applies."""
    assert "script-src" in policy or "default-src" in policy


# --- the script policy is worth having --------------------------------------

def test_script_src_does_not_allow_unsafe_inline(policy):
    """'unsafe-inline' in script-src would make the directive decorative."""
    assert "'unsafe-inline'" not in policy["script-src"]


def test_script_src_carries_a_per_response_nonce(csp_client):
    """A nonce, not 'unsafe-inline', is what lets our own inline scripts run."""
    nonces = []
    for _ in range(2):
        r = csp_client.get(PROBE)
        header = (r.headers.get("content-security-policy")
                  or r.headers.get("content-security-policy-report-only"))
        found = [s for s in parse_csp(header)["script-src"]
                 if s.startswith("'nonce-")]
        assert len(found) == 1, f"expected exactly one nonce, got {found}"
        nonces.append(found[0])
    assert nonces[0] != nonces[1], "nonce is reused across responses"


def test_object_src_and_base_uri_are_locked_down(policy):
    """Cheap, and both are live XSS vectors a script-src alone leaves open."""
    assert policy["object-src"] == ["'none'"]
    assert policy["base-uri"] == ["'none'"]


# --- tuned against the real frontend, and stays tuned -----------------------

def test_every_inline_script_in_the_templates_carries_the_nonce():
    """An un-nonced inline <script> is a page that breaks once we enforce."""
    offenders = []
    for path in sorted(TEMPLATES.rglob("*.html")):
        for tag in re.findall(r"<script\b[^>]*>", path.read_text()):
            if "src=" not in tag and "nonce=" not in tag:
                offenders.append(f"{path.relative_to(TEMPLATES)}: {tag}")
    assert not offenders, "inline <script> without a nonce:\n" + "\n".join(offenders)


def test_script_src_allows_every_external_script_the_templates_load():
    """htmx and Alpine come off a CDN; adding a third must fail here, not live."""
    from web.app.csp import build_policy

    allowed = parse_csp(build_policy("test-nonce"))["script-src"]
    hosts = external_hosts(r'<script\b[^>]*\bsrc="([^"]+)"', template_text())
    assert hosts, "no external <script> found — has base.html changed?"
    for host in hosts:
        assert host in allowed, f"{host} loads a script but is not in script-src"


def test_style_src_allows_every_external_stylesheet_we_pull():
    """Google Fonts is reached twice — a <link> in base.html and an @import."""
    from web.app.csp import build_policy

    allowed = parse_csp(build_policy("test-nonce"))["style-src"]
    text = template_text() + (STATIC / "style.css").read_text()
    hosts = external_hosts(r'<link\b[^>]*\bhref="([^"]+)"', text)
    hosts |= external_hosts(r"@import\s+url\(['\"]?([^'\")]+)", text)
    hosts -= {"https://fonts.gstatic.com"}  # preconnect only; it serves fonts
    assert hosts, "no external stylesheet found — has base.html changed?"
    for host in hosts:
        assert host in allowed, f"{host} serves CSS but is not in style-src"


def test_font_src_allows_the_google_fonts_file_host():
    from web.app.csp import build_policy

    allowed = parse_csp(build_policy("test-nonce"))["font-src"]
    assert "https://fonts.gstatic.com" in allowed


# --- report-only first, enforcing on a flag ---------------------------------

def test_default_rollout_is_report_only(csp_client):
    """A script-src tuned by guesswork breaks the page for every visitor.

    Report-only is the default so the policy can be observed against the real
    UI before it can break it; HANSARD_CSP_ENFORCE=true promotes it.
    """
    from web.app.config import settings

    r = csp_client.get(PROBE)
    if settings.csp_enforce:
        assert "content-security-policy" in r.headers
    else:
        assert "content-security-policy-report-only" in r.headers
        assert "content-security-policy" not in r.headers


def test_enforcing_header_is_sent_when_configured(csp_client, monkeypatch):
    from web.app.config import settings

    monkeypatch.setattr(settings, "csp_enforce", True)
    r = csp_client.get(PROBE)
    assert "content-security-policy" in r.headers
    assert "content-security-policy-report-only" not in r.headers


def test_both_header_names_carry_the_same_policy(csp_client, monkeypatch):
    """Promotion must not change the policy, only which header enforces it."""
    from web.app.config import settings

    monkeypatch.setattr(settings, "csp_enforce", False)
    report = csp_client.get(PROBE).headers["content-security-policy-report-only"]
    monkeypatch.setattr(settings, "csp_enforce", True)
    enforce = csp_client.get(PROBE).headers["content-security-policy"]

    strip = lambda p: re.sub(r"'nonce-[^']+'", "'nonce-X'", p)
    assert strip(report) == strip(enforce)


# --- the nonce actually reaches the template --------------------------------

def test_jinja_can_read_the_nonce_off_the_request(csp_client):
    """The plumbing the two inline <script nonce="..."> tags depend on.

    The middleware sets request.state on ITS Request object; the endpoint and
    Jinja see a different Request built from the same ASGI scope. That only
    works because Starlette backs request.state with scope["state"] — if that
    ever stops being true the nonce renders empty, the inline scripts are
    blocked the moment we enforce, and nothing else in this file would notice.
    """
    from starlette.requests import Request

    from web.app.csp import new_nonce
    from web.app.templates_config import templates

    nonce = new_nonce()
    scope = {"type": "http", "method": "GET", "path": "/", "headers": [],
             "query_string": b"", "app": csp_client.app}
    middleware_view = Request(scope)
    middleware_view.state.csp_nonce = nonce          # what the middleware does
    endpoint_view = Request(scope)                   # what the endpoint gets

    rendered = templates.env.from_string(
        '<script nonce="{{ request.state.csp_nonce }}">'
    ).render(request=endpoint_view)

    assert rendered == f'<script nonce="{nonce}">'


# --- the headers Cloudflare currently supplies, so the app can own them ------

def test_app_sends_x_frame_options(csp_client):
    """Prerequisite for excluding hansard from the zone Transform Rule.

    X-Frame-Options and X-Content-Type-Options reach visitors only because
    that rule adds them (security-56s). The rule is also what deletes this
    app's real CSP, so hansard has to leave it — and the way apex/www already
    left it is by carrying these headers themselves. Sending them here first
    means the exclusion drops nothing.
    """
    r = csp_client.get(PROBE)
    assert r.headers.get("x-frame-options") == "SAMEORIGIN"


def test_app_sends_x_content_type_options(csp_client):
    r = csp_client.get(PROBE)
    assert r.headers.get("x-content-type-options") == "nosniff"
