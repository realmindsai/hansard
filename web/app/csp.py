"""The Content-Security-Policy this app sends, and why each directive is what it is.

Bead security-89v. hansard is a PUBLIC, anonymous search UI and the 2026-06
audit flagged XSS on it. All the Cloudflare zone Transform Rule ever gave it
was `frame-ancestors self`, which is clickjacking cover and does nothing for
script injection — so the script policy has to come from the app. hansard is
now excluded from that rule entirely; see header_name() for why it had to be.

The policy lives here rather than inline in main.py so the tests can assert it
against the real frontend (tests/web/test_csp.py scans the templates and fails
if a script or stylesheet host appears that this policy does not allow). A
hand-tuned CSP that nothing checks goes stale the first time someone adds a CDN.

Every allowance below is a fact about the current frontend, not a default:

  script-src   'self'            /static/copy.js, /static/shortcuts.js
               'nonce-…'         the two inline <script> blocks (base.html,
                                 ask.html). A nonce, never 'unsafe-inline' —
                                 the whole point of the directive is that an
                                 injected <script> has no nonce to present.
               'unsafe-eval'     Alpine.js evaluates x-data/x-show/x-text
                                 expressions with new Function(). See the
                                 caveat below; this is the weak link.
               unpkg.com         htmx 1.9.12 and Alpine 3 are loaded from it.

  style-src    'unsafe-inline'   ~280 inline style="" attributes across the
                                 templates. Style ATTRIBUTES cannot carry a
                                 nonce (only <style> elements can), so the only
                                 alternatives are hashing every attribute or
                                 moving all of them into style.css. Scoped to
                                 style-src alone and never to script-src: an
                                 injected style attribute can restyle a page,
                                 it cannot execute.
               fonts.googleapis  the Google Fonts <link> in base.html and the
                                 @import at the top of static/style.css.

  font-src     fonts.gstatic     where fonts.googleapis.com's CSS points.
  img-src      'self'            portraits are served from /static/portraits/.
  connect-src  'self'            the /ask SSE fetch is same-origin.
  form-action  'self'            all three <form action="/ask"> are local.
  base-uri     'none'            an injected <base> otherwise reroutes every
                                 relative script URL above.
  object-src   'none'            no <object>/<embed> anywhere; plugins are a
                                 classic script-src bypass.
  frame-ancestors 'self'         parity with the zone Transform Rule, so the
                                 app is not weaker than the edge when a request
                                 arrives without the edge in front of it.

CAVEAT — 'unsafe-eval' is a real hole, and it is Alpine's. With Alpine loaded,
an attacker who can inject an ATTRIBUTE (not a whole script tag) can execute
via x-init even though script-src blocks their <script>. Removing it needs
Alpine's CSP build, which requires rewriting the x-data expressions in
debate.html as Alpine.data() components — the only page that uses Alpine, for a
collapse toggle and a scroll-to. That is a frontend change, deliberately not
done here. Until it is, this policy raises the cost of XSS rather than closing
it, and that is the honest claim to make about it.
"""
from __future__ import annotations

import secrets

# Ordered so the script policy reads first; browsers do not care about order.
_DIRECTIVES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("default-src", ("'self'",)),
    ("script-src", ("'self'", "'unsafe-eval'", "https://unpkg.com")),
    ("style-src", ("'self'", "'unsafe-inline'", "https://fonts.googleapis.com")),
    ("font-src", ("'self'", "https://fonts.gstatic.com")),
    ("img-src", ("'self'",)),
    ("connect-src", ("'self'",)),
    ("form-action", ("'self'",)),
    ("frame-ancestors", ("'self'",)),
    ("base-uri", ("'none'",)),
    ("object-src", ("'none'",)),
)

# The nonce goes in script-src only. Style attributes cannot use one.
_NONCED = "script-src"


def new_nonce() -> str:
    """A fresh nonce for one response.

    Per-response is not decoration: a nonce reused across responses is a nonce
    an attacker can read from one page and replay into an injection on another.
    """
    return secrets.token_urlsafe(16)


def build_policy(nonce: str) -> str:
    """Render the policy string carrying `nonce`."""
    parts = []
    for name, sources in _DIRECTIVES:
        if name == _NONCED:
            sources = (f"'nonce-{nonce}'",) + sources
        parts.append(" ".join((name,) + tuple(sources)))
    return "; ".join(parts)


def header_name(enforce: bool) -> str:
    """Report-only until the policy has been watched against the real UI.

    A script-src tuned by reading the templates is a hypothesis. Shipping it
    enforcing makes every visitor the experiment; report-only makes the browser
    console the experiment instead. HANSARD_CSP_ENFORCE=true promotes it, and
    unsetting it is an instant rollback that needs no deploy.

    ENFORCING, AND ONLY BECAUSE THE CLOUDFLARE RULE WAS FIXED FIRST. Enabling
    HANSARD_CSP_ENFORCE before that would have been worse than report-only,
    which was measured rather than predicted — tried 2026-09-16 and rolled
    back in ~90s:

        # app origin, totoro:8200 — the full policy, correct
        content-security-policy: default-src 'self'; script-src 'nonce-...' ...
        # same response through Cloudflare — everything gone
        content-security-policy: frame-ancestors 'self'

    The zone Transform Rule from security-56s SETS these headers, and Set means
    replace. Enforcing therefore lost twice: the browser never saw the real
    policy, AND the report-only header stopped being sent, so the violation
    reports stopped with it. Report-only had survived only by having a header
    name the rule does not match.

    That is security-89v's trap arriving from the direction nobody watched —
    not "a weak CSP satisfies the checker" but "the change that cleared 29
    header findings estate-wide silently deletes any real CSP an app ships".

    Resolved 2026-09-16 by excluding this host from the rule, the same way
    business-analyser, the apex and www already were, and for the same reason:
    they carry their own headers. The rule's expression is raw syntax, chained
    with and — not the dashboard's set-builder:

        http.host ne "business-analyser.realmindsai.com.au" and http.host ne
        "realmindsai.com.au" and http.host ne "www.realmindsai.com.au" and
        http.host ne "hansard.realmindsai.com.au"

    Excluding a host also drops the rule's X-Frame-Options and
    X-Content-Type-Options, which is why main.py's middleware sends both
    itself. Ship those app-side BEFORE editing the rule, never after.

    security-sdr's bike-rail and coach-talk sit behind the same zone and will
    hit this wall too; excluding each host as it grows a real policy is the
    established pattern, switching the rule's action from set to add the
    alternative nobody has taken yet. Re-check with:

        # must show the full policy, not just frame-ancestors
        curl -sI https://hansard.realmindsai.com.au/ | rg -i content-security

    The edge's own injected inline <script> is NOT a blocker, though it looked
    like one before this deployed. Cloudflare's bot-detection challenge
    platform injects a script that builds /cdn-cgi/challenge-platform/scripts/
    jsd/main.js, and on the pre-deploy page it carried no nonce — because the
    page had no nonce for the edge rewriter to copy. With the policy live the
    rewriter copies ours onto it: measured 2026-09-15 across /, /sittings,
    /about-data, /search and /members, every one of them zero un-nonced inline
    scripts with the edge script present. Worth re-checking if Cloudflare
    changes that rewriter, since an enforcing policy would then block their
    bot signal.
    """
    return "Content-Security-Policy" if enforce else "Content-Security-Policy-Report-Only"
