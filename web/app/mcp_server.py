"""MCP server: the corpus as a resource an AI agent can query directly.

Spec: docs/superpowers/specs/2026-08-18-hansard-ai-interface-design.md
(bead hansard-a7e). Mounted into the FastAPI app in main.py; served at /mcp
over stateless streamable HTTP (no sessions, no auth, per-IP rate limit in
main.py's middleware).

Design rules:
  * retrieval-only — the verbatim record plus citations; the calling AI does
    its own reasoning (no /ask synthesis here);
  * every tool result opens with the coverage envelope, so nothing can be
    quoted without its scope;
  * out-of-coverage is a first-class answer (the Steve Bracks rule);
  * tools never leak a traceback — errors come back as guidance text.

Tool docstrings are the tool descriptions the calling model sees. They are
deliberately prescriptive ("Call this when …"): trigger conditions in
descriptions measurably improve tool selection.
"""
from __future__ import annotations

import functools
import logging

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from hansard.names import canonical_key

from . import aiformat
from . import queries
from .bills import fetch_bills, fetch_bill
from .corpus import corpus_stats
from .db import get_conn
from .display import human_date
from .search import hybrid_search
from .sittings import fetch_day

logger = logging.getLogger("hansard.mcp")

mcp = FastMCP(
    "victorian-hansard",
    instructions=(
        "Victorian Parliament Hansard, verbatim speeches from late 2018 "
        "onward. Call corpus_coverage first to learn the window. Nothing "
        "before the window is in this corpus — absence is not evidence. "
        "All tools are read-only and return markdown with citations."
    ),
    stateless_http=True,
    json_response=True,
    # DNS-rebinding protection whitelists Host headers — right for a
    # localhost-bound dev server, wrong for a public endpoint behind nginx
    # (it 421s every request whose Host it hasn't been told about). The
    # public hostname is enforced by the reverse proxy instead.
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=False),
)

GET_SPEECH_CAP = 20
SEARCH_LIMIT_MAX = 50


def _safe(fn):
    """Register *fn* as an MCP tool and guarantee it never leaks a traceback."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001 — the whole point
            logger.exception("MCP tool %s failed", fn.__name__)
            return (f"Tool error in {fn.__name__}: {type(exc).__name__}: {exc}. "
                    "Check the arguments against the tool description and try "
                    "again; call corpus_coverage for the corpus window.")
    mcp.tool()(wrapper)
    return wrapper


@_safe
def corpus_coverage() -> str:
    """Call this FIRST, before answering any question from this corpus.

    Returns the coverage window, speech/member/sitting-day counts, when the
    record was last updated, and the known limitations. Any answer you give
    must respect this window: a person or topic absent from the corpus may
    simply predate it.
    """
    stats = corpus_stats()
    head = aiformat.envelope(
        stats, "corpus coverage",
        f"{stats.get('member_count') or '?'} members across "
        f"{stats.get('sitting_days') or '?'} sitting days",
        source_url=f"{aiformat.SITE}/about-data")
    with get_conn() as conn:
        refresh = queries.last_refresh(conn)
    if refresh and refresh.get("finished_at"):
        failed = refresh.get("failed_stages") or []
        outcome = ("all stages green" if not failed
                   else "failed stages: " + ", ".join(failed))
        refresh_line = f"- Last refresh completed {refresh['finished_at']} ({outcome}).\n"
    else:
        refresh_line = "- No refresh recorded in the ledger yet.\n"
    freshness = (
        "\n\n## Freshness\n"
        "- Refreshed nightly (~04:00 Melbourne) from the Parliament API. A "
        "coverage end weeks in the past usually means Parliament is in "
        "recess, not a stale corpus.\n"
        "- Hansard revises proofs, so speeches from roughly the last 3 weeks "
        "may still change.\n"
        + refresh_line
    )
    limits = (
        "\n\n## Known limitations\n"
        "- The Parliament search API this corpus is built from only covers "
        "late 2018 onward. Earlier Hansard exists on paper/PDF but is NOT "
        "searchable here.\n"
        "- Speeches are verbatim transcripts; assertions within them are the "
        "member's claims, not established facts.\n"
        "- Hansard corrects proofs after first publication; recent days may "
        "be revised.\n"
        "- Citations: use each speech's official Parliament PDF link.\n"
        "\n## Tool guide\n"
        "- resolve_speaker / get_speaker — who someone is (name OR electorate)\n"
        "- search_hansard → get_speech — find passages, then read full text\n"
        "- get_debate / get_sitting — reconstruct a debate or a day\n"
        "- list_bills / get_bill — legislation lifecycles\n"
        "- aggregate — counts over time/party/speaker (keyword matching)\n"
        "- list_speeches — walk one member's record chronologically"
    )
    return head + freshness + limits


@_safe
def resolve_speaker(query: str) -> str:
    """Call this to identify a member of Parliament before any speaker-scoped
    question — it accepts a name (any spelling) OR an electorate.

    Distinguishes three outcomes: a canonical match, several candidates, or
    'not in the corpus window' — which is NOT the same as 'no such person':
    a member who left before the window will not appear here.
    """
    stats = corpus_stats()
    with get_conn() as conn:
        out = queries.resolve_speaker(conn, query)
    if out["verdict"] == "not_in_corpus":
        return aiformat.envelope(
            stats, f"resolve speaker: {query}", "no matching member",
            notes=(aiformat.out_of_coverage_note(stats, query),))
    lines = []
    for c in out["candidates"]:
        lines.append(
            f"- {c.get('display_name') or c['name']} — key: `{c['name']}` — "
            + " · ".join(x for x in (
                c.get("party"), c.get("electorate"),
                f"{c.get('speech_count')} speeches",
                f"{human_date(c.get('first_seen'))} – {human_date(c.get('last_seen'))}",
            ) if x))
    scope = ("matched member" if out["verdict"] == "matched"
             else f"{len(out['candidates'])} candidate members — disambiguate "
                  "before proceeding")
    head = aiformat.envelope(stats, f"resolve speaker: {query}", scope,
                             notes=("Use the `key` value with get_speaker / "
                                    "list_speeches / search_hansard.",))
    return head + "\n\n" + "\n".join(lines)


@_safe
def get_speaker(key: str, year: int | None = None) -> str:
    """Call this for a member's profile: identity, party record over time,
    activity breakdown by type, most-active debates, and recent speeches.

    `key` is the canonical key from resolve_speaker (a plain name usually
    works too). Pass `year` to scope the activity lists to one year.
    """
    stats = corpus_stats()
    with get_conn() as conn:
        profile = queries.speaker_profile(conn, key, year=year)
    if profile is None:
        return aiformat.envelope(
            stats, f"member: {key}", "no matching member",
            notes=(aiformat.out_of_coverage_note(stats, key),
                   "Try resolve_speaker to search by partial name or electorate."))
    return aiformat.format_speaker(stats, profile)


@_safe
def search_hansard(query: str, mode: str = "semantic",
                   speaker: str | None = None, party: str | None = None,
                   house: str | None = None, activity_type: str | None = None,
                   date_from: str | None = None, date_to: str | None = None,
                   limit: int = 20, offset: int = 0) -> str:
    """Call this to find passages about a topic. Returns ranked excerpts with
    speech_ids and citations — follow up with get_speech for full text.

    mode: 'semantic' (meaning), 'keyword' (hybrid), or 'exact' (verbatim
    phrase — use this to verify quotes). Filters: speaker (a member's name —
    any spelling; names are canonicalised before matching, so apostrophe
    variants and party-suffixed spellings all resolve to the same member —
    use resolve_speaker first if unsure), party (e.g. 'ALP'), house
    ('assembly'/'council'), activity_type (e.g. 'Questions without notice'),
    date_from/date_to (YYYY-MM-DD).
    """
    limit = max(1, min(int(limit), SEARCH_LIMIT_MAX))
    offset = max(0, int(offset))
    chamber = [house.lower()] if house else []
    speaker_key = canonical_key((speaker or "").strip()) or None if speaker else None
    with get_conn() as conn:
        rows = hybrid_search(
            conn, query,
            speaker_key=speaker_key,
            chamber=chamber,
            party=[party] if party else [],
            mode=mode if mode in ("semantic", "keyword", "exact") else "semantic",
            limit=limit + offset,
            date_from=date_from or None,
            date_to=date_to or None,
            activity_type=activity_type or None,
        )
    rows = rows[offset:offset + limit]
    stats = corpus_stats()
    scope = f"top {len(rows)} matching excerpts" + (f", offset {offset}" if offset else "")
    return aiformat.format_search_results(
        stats, query, mode, rows, scope,
        notes=("Excerpts only — call get_speech([ids]) for complete verbatim "
               "text before quoting at length.",))


@_safe
def get_speech(ids: list[int]) -> str:
    """Call this to read complete verbatim speeches by speech_id (from
    search_hansard, list_speeches, or a member profile).

    Accepts up to 20 ids per call; each result is the FULL text with speaker,
    party, date, debate, per-speech summary, and the official PDF citation.
    """
    requested = len(ids)
    ids = list(ids)[:GET_SPEECH_CAP]
    with get_conn() as conn:
        rows = queries.fetch_speeches_by_ids(conn, ids)
    stats = corpus_stats()
    notes = ()
    if requested > GET_SPEECH_CAP:
        notes = (f"You asked for {requested} speeches; this call returns the "
                 f"first {GET_SPEECH_CAP} (the batch cap). Call again with "
                 "the remaining ids.",)
    missing = set(ids) - {r["id"] for r in rows}
    if missing:
        notes = notes + (f"No speech exists with id(s): {sorted(missing)}.",)
    return aiformat.format_speeches(
        stats, "speeches by id",
        f"{len(rows)} of {requested} requested speeches, full text",
        rows, full=True, notes=notes)


@_safe
def get_debate(date: str, section: str, part: int = 1) -> str:
    """Call this to read a whole debate in spoken order — every contribution,
    full text. A debate is identified by sitting date (YYYY-MM-DD) plus its
    section header exactly as returned by get_sitting or search results.

    Long debates are split into parts of 40 whole turns; pass part=2, 3, …
    for the rest (the header states how many parts exist).
    """
    with get_conn() as conn:
        turns = queries.fetch_debate(conn, date, section)
        if not turns:
            before, after = queries.nearest_sitting_days(conn, date)
            sections = fetch_day(conn, date)
    stats = corpus_stats()
    if not turns:
        if sections:
            listing = "\n".join(f"- {d['section_header']}" for d in sections[:30])
            return aiformat.envelope(
                stats, f"debate: {section} — {date}",
                "no debate with that section header on that day",
                notes=("Section headers must match exactly. That day's "
                       "sections are:",)) + "\n\n" + listing
        neighbours = " / ".join(x for x in (before, after) if x)
        return aiformat.envelope(
            stats, f"debate: {section} — {date}",
            "no sitting recorded on that date",
            notes=(f"Nearest sitting days: {neighbours or 'none found'}. "
                   "Use get_sitting on one of those.",))
    return aiformat.format_debate(stats, section, date, turns, part=part)


@_safe
def get_sitting(date: str) -> str:
    """Call this for 'what happened in Parliament on <date>' — an overview of
    every debate that day (sections, chambers, contribution counts), with no
    speech text. Drill into any item with get_debate(date, section).
    """
    with get_conn() as conn:
        debates = fetch_day(conn, date)
        if not debates:
            before, after = queries.nearest_sitting_days(conn, date)
    stats = corpus_stats()
    if not debates:
        neighbours = " / ".join(x for x in (before, after) if x)
        return aiformat.envelope(
            stats, f"sitting day: {date}", "no sitting recorded on this date",
            notes=(f"Parliament did not sit that day (or the date is outside "
                   f"the corpus window). Nearest sitting days: "
                   f"{neighbours or 'none found'}.",))
    return aiformat.format_sitting(stats, date, debates)


@_safe
def list_bills(year: int | None = None, q: str = "") -> str:
    """Call this to find legislation. Lists bills debated in the corpus with
    their slug (for get_bill) and last recorded stage. Filter by year and/or
    a title substring q.
    """
    with get_conn() as conn:
        bills = fetch_bills(conn)
    total = len(bills)
    if q:
        needle = q.strip().lower()
        bills = [b for b in bills if needle in b["formal_title"].lower()]
    if year:
        bills = [b for b in bills if b["year"] == year]
    stats = corpus_stats()
    return aiformat.format_bills_index(stats, bills[:100], total)


@_safe
def get_bill(slug: str) -> str:
    """Call this for one bill's recorded lifecycle: passage stages in order
    with dates and chambers, other business that mentioned it, and the
    members who spoke. Slugs come from list_bills.

    This tool never states whether a bill passed — royal assent is recorded
    for only a minority of bills, so absence of a stage proves nothing.
    """
    with get_conn() as conn:
        bill = fetch_bill(conn, slug)
    stats = corpus_stats()
    if bill is None:
        return aiformat.envelope(
            stats, f"bill: {slug}", "no bill with that slug",
            notes=("Use list_bills(q=...) to find the right slug — bill "
                   "identity is the FULL title including any parenthetical.",))
    return aiformat.format_bill(stats, bill)


@_safe
def aggregate(group_by: str, query: str = "", speaker: str = "",
              party: str = "", house: str = "", activity_type: str = "",
              date_from: str = "", date_to: str = "") -> str:
    """Call this for counts and trends — 'how often', 'when did X first
    appear', 'who talks most about Y'. Returns speech counts per bucket.

    group_by: month | year | party | speaker | activity_type | house.
    query uses KEYWORD matching only (semantic similarity has no match
    cutoff, so it cannot be counted honestly). All other filters are exact.
    """
    stats = corpus_stats()
    with get_conn() as conn:
        try:
            rows = queries.aggregate(
                conn, group_by, query=query or None,
                speaker_key=speaker or None, party=party or None,
                house=house or None, activity_type=activity_type or None,
                date_from=date_from or None, date_to=date_to or None)
        except ValueError as exc:
            return aiformat.envelope(
                stats, "aggregate", "invalid request",
                notes=(str(exc),))
    desc = f"speech counts by {group_by}" + (f" matching '{query}' (keyword)"
                                             if query else "")
    head = aiformat.envelope(
        stats, f"aggregate: {desc}", f"{len(rows)} buckets",
        notes=("Counts are whole speeches containing a keyword match — not "
               "mention frequency within a speech.",))
    lines = [f"- {r['bucket']}: {r['n']}" for r in rows]
    return head + "\n\n" + ("\n".join(lines) if lines else "No matches.")


@_safe
def list_speeches(speaker: str, date_from: str = "", date_to: str = "",
                  activity_type: str = "", limit: int = 50,
                  offset: int = 0) -> str:
    """Call this to walk one member's record chronologically (for bulk
    research or 'first/last speech' questions). Returns speech_ids with dates,
    debates, and per-speech summaries — fetch full text with get_speech.
    """
    limit = max(1, min(int(limit), 200))
    with get_conn() as conn:
        rows, total = queries.list_speeches(
            conn, speaker, date_from=date_from or None,
            date_to=date_to or None, activity_type=activity_type or None,
            limit=limit, offset=offset)
    stats = corpus_stats()
    if total == 0:
        return aiformat.envelope(
            stats, f"speeches by {speaker}", "no speeches",
            notes=(aiformat.out_of_coverage_note(stats, speaker),
                   "Try resolve_speaker first — the key may be misspelled.",))
    head = aiformat.envelope(
        stats, f"speeches by {speaker}",
        f"{len(rows)} of {total} speeches, chronological, offset {offset}",
        notes=("Full text: get_speech([ids]).",))
    lines = []
    for r in rows:
        summary = f" — {r['summary']}" if r.get("summary") else ""
        lines.append(f"- {r['date']}: {r['section_header']} "
                     f"({r.get('activity_type') or 'unclassified'})"
                     f"{summary} — speech_id: {r['id']}")
    return head + "\n\n" + "\n".join(lines)
