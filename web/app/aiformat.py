"""Shared machine-readable formatter for AI consumers.

Spec: docs/superpowers/specs/2026-08-18-hansard-ai-interface-design.md.

One formatter serves three consumers — ?format=md on the browse routes, the
MCP tools at /mcp, and the copy-for-AI blocks (hansard-7pk) — so the coverage
envelope and scope reporting can never diverge between them.

Rules this module enforces:
  * every output opens with the coverage window and counts, states its own
    scope ("This block: …"), and carries the verbatim-not-fact caveat;
  * full text is never truncated mid-speech — any cut is at a passage/turn
    boundary and stated in the header;
  * bill output never claims a passage outcome (see web/app/bills.py).
"""
from __future__ import annotations

import datetime as _dt
import decimal as _decimal
from urllib.parse import quote

from .display import human_date, strip_speech_preamble

SITE = "https://hansard.realmindsai.com.au"

VERBATIM_CAVEAT = ("These are verbatim parliamentary records. "
                   "A member asserting something does not make it true.")

DEBATE_TURNS_PER_PART = 40

# Every bill output carries this, whether it is the lifecycle summary or the
# full debate. Royal assent is recorded for 157 of 568 bills while 392 reached
# third reading, so a missing stage says nothing about what happened.
BILL_STATUS_NOTE = ("This is the recorded debate trail only. It makes no claim "
                    "about the bill's ultimate fate; absence of a later stage "
                    "is not evidence of anything.")


def chamber_name(house: str | None) -> str:
    text = (house or "").lower()
    if "council" in text:
        return "Legislative Council"
    if "assembly" in text:
        return "Legislative Assembly"
    return ""


def envelope(stats: dict, title: str, scope: str,
             source_url: str | None = None, notes: tuple[str, ...] = ()) -> str:
    """The header every machine-readable block starts with."""
    start, end = stats.get("coverage_start"), stats.get("coverage_end")
    n = stats.get("speech_count")
    if start and end:
        if n:
            cov = f"Corpus: {n:,} speeches, {human_date(start)} – {human_date(end)}."
        else:
            cov = f"Corpus coverage: {human_date(start)} – {human_date(end)}."
        cov += " Nothing before that window is in this index."
    else:
        cov = "Corpus coverage window unavailable."
    lines = [f"# Victorian Hansard — {title}", "", cov]
    if stats.get("last_updated"):
        lines.append(f"Record last updated: {str(stats['last_updated'])[:10]}.")
    lines.append(f"This block: {scope}.")
    lines.append(VERBATIM_CAVEAT)
    lines.extend(notes)
    if source_url:
        lines.append(f"Source: {source_url}")
    return "\n".join(lines)


def out_of_coverage_note(stats: dict, query: str) -> str:
    """First-class 'outside the corpus window' answer — never an empty list."""
    start = stats.get("coverage_start")
    end = stats.get("coverage_end")
    window = (f"{human_date(start)} – {human_date(end)}"
              if start and end else "the corpus window")
    start_label = human_date(start) if start else "the window start"
    return (f"No member matching '{query}' has spoken in the corpus window "
            f"({window}). A member who left Parliament before {start_label} "
            "will not appear here; this is not evidence they never spoke.")


def speech_block(row: dict, *, full: bool = True) -> str:
    """One contribution: attribution header, metadata line, body, citation."""
    name = row.get("display_name") or row.get("speaker") or "Unknown speaker"
    attrs = ", ".join(x for x in (row.get("party"), row.get("electorate")) if x)
    head = f"## {name}" + (f" ({attrs})" if attrs else "")
    meta = " · ".join(x for x in (
        human_date(row["date"]) if row.get("date") else None,
        chamber_name(row.get("house")) or None,
        row.get("section_header"),
        row.get("activity_type"),
    ) if x)
    if full:
        # full_text first: a search row carries the matched chunk in
        # chunk_text and the whole speech in full_text, so "full" must mean
        # the speech and not the passage that matched.
        body = (row.get("full_text") or row.get("text")
                or row.get("chunk_text") or "").strip()
    else:
        body = (row.get("chunk_text") or row.get("snippet")
                or row.get("summary") or "").strip()
    # Hansard writes the attribution into the text itself, so without this every
    # block repeats the member's name and full ministerial title directly under
    # a heading that already names them.
    body = strip_speech_preamble(body)
    speech_id = row.get("id") if row.get("id") is not None else row.get("speech_id")
    cite = " · ".join(x for x in (
        f"speech_id: {speech_id}" if speech_id is not None else None,
        f"[Official PDF]({row['pdf_url']})" if row.get("pdf_url") else None,
    ) if x)
    parts = [head]
    if meta:
        parts.append(meta)
    parts += ["", body]
    if cite:
        parts += ["", cite]
    return "\n".join(parts)


def format_speech(stats: dict, row: dict) -> str:
    """One contribution in full — the single-passage copy target."""
    head = envelope(stats, "one contribution", "one contribution, full text")
    return head + "\n\n" + speech_block(row, full=True)


def format_speeches(stats: dict, title: str, scope: str, rows: list[dict], *,
                    full: bool = True, source_url: str | None = None,
                    notes: tuple[str, ...] = ()) -> str:
    head = envelope(stats, title, scope, source_url=source_url, notes=notes)
    blocks = [speech_block(r, full=full) for r in rows]
    return head + "\n\n" + "\n\n---\n\n".join(blocks) if blocks else head


def json_payload(stats: dict, title: str, rows: list[dict]) -> dict:
    """The ?format=json shape: coverage always travels with the rows."""
    def _clean(value):
        if isinstance(value, (_dt.datetime, _dt.date)):
            return value.isoformat()
        if isinstance(value, _decimal.Decimal):
            return float(value)
        return value
    return {
        "what": title,
        "coverage": {k: _clean(v) for k, v in stats.items()},
        "results": [{k: _clean(v) for k, v in r.items()} for r in rows],
    }


def format_search_results(stats: dict, query: str, mode: str,
                          rows: list[dict], scope: str,
                          notes: tuple[str, ...] = (),
                          full: bool = False) -> str:
    title = f"search: {query}"
    src = f"{SITE}/search"
    head = envelope(stats, title, f"{scope} ({mode} mode, ranked)",
                    source_url=src, notes=notes)
    if not rows:
        return head + "\n\nNo matching passages. An empty result means the " \
                      "term was not found in the corpus window — check " \
                      "corpus_coverage before concluding anything further."
    blocks = [speech_block(r, full=full) for r in rows]
    return head + "\n\n" + "\n\n---\n\n".join(blocks)


def format_debate(stats: dict, section: str, date: str, turns: list[dict],
                  part: int = 1, per_part: int = DEBATE_TURNS_PER_PART) -> str:
    """A whole debate in order. Big debates paginate by WHOLE turns only."""
    total = len(turns)
    parts = max(1, -(-total // per_part))
    part = min(max(1, part), parts)
    lo, hi = (part - 1) * per_part, min(part * per_part, total)
    if parts > 1:
        scope = (f"debate part {part} of {parts} — turns {lo + 1}–{hi} of "
                 f"{total}, full text (use part= to fetch the rest)")
    else:
        scope = f"entire debate, {total} contributions, full text"
    head = envelope(stats, f"debate: {section} — {human_date(date)}", scope)
    blocks = [speech_block(t, full=True) for t in turns[lo:hi]]
    return head + "\n\n" + "\n\n---\n\n".join(blocks) if blocks else head


def format_sitting(stats: dict, date: str, debates: list[dict]) -> str:
    """One sitting day's business — pointers, not full text."""
    scope = f"sitting-day overview, {len(debates)} debates (no speech text)"
    note = ("Use get_debate(date, section) — or /debate/… on the website — "
            "for any debate's full text.",)
    head = envelope(stats, f"sitting day: {human_date(date)}", scope,
                    source_url=f"{SITE}/sittings/{date}", notes=note)
    lines = []
    for d in debates:
        bits = " · ".join(x for x in (
            d.get("section_header"),
            chamber_name(d.get("house")) or None,
            f"{d.get('contributions')} contributions" if d.get("contributions") else None,
            f"{d.get('speakers')} speakers" if d.get("speakers") else None,
        ) if x)
        lines.append(f"- {bits}")
    return head + "\n\n" + "\n".join(lines)


def format_bill(stats: dict, bill: dict) -> str:
    """A bill's recorded lifecycle. Deliberately NEVER claims an outcome —
    royal assent is recorded for only a minority of bills, so absence of a
    stage is not evidence of failure (see web/app/bills.py docstring)."""
    title = bill.get("formal_title") or bill.get("title") or "bill"
    scope = (f"recorded lifecycle, {bill.get('contributions', 0)} contributions "
             f"across {human_date(bill.get('first_seen'))} – "
             f"{human_date(bill.get('last_seen'))}")
    head = envelope(stats, f"bill: {title}", scope,
                    source_url=f"{SITE}/bills/{bill.get('slug', '')}",
                    notes=(BILL_STATUS_NOTE,))
    lines = ["", "## Passage stages recorded"]
    for s in bill.get("stages", []):
        lines.append(f"- {s['stage']}: {s.get('label', '')} — "
                     f"{s.get('contributions', 0)} contributions")
        for day in s.get("days", []):
            lines.append(f"    - {day.get('label')}: {day.get('contributions')} "
                         f"contributions, {day.get('speakers')} speakers")
    if bill.get("last_stage"):
        lines.append(f"\nLast recorded stage: {bill['last_stage']} "
                     f"({human_date(bill.get('last_stage_date'))}).")
    other = bill.get("other_business") or []
    if other:
        lines.append("\n## Also raised in")
        for s in other:
            lines.append(f"- {s['stage']}: {s.get('label', '')} — "
                         f"{s.get('contributions', 0)} contributions")
    speakers = bill.get("speakers") or []
    if speakers:
        lines.append("\n## Members who spoke")
        for sp in speakers[:25]:
            party = f" ({sp['party']})" if sp.get("party") else ""
            lines.append(f"- {sp['name']}{party}: {sp.get('contributions')} "
                         "contributions")
    return head + "\n".join(lines)


def format_bills_index(stats: dict, bills: list[dict], total: int) -> str:
    scope = f"{len(bills)} of {total} bills in the corpus"
    head = envelope(stats, "bills index", scope, source_url=f"{SITE}/bills")
    lines = []
    for b in bills:
        lines.append(f"- {b.get('formal_title')} — slug: {b.get('slug')} — "
                     f"last recorded stage: {b.get('last_stage') or 'n/a'} "
                     f"({human_date(b.get('last_seen'))}), "
                     f"{b.get('contributions')} contributions")
    return head + "\n\n" + "\n".join(lines)


def format_speaker(stats: dict, profile: dict) -> str:
    """A member's identity, party timeline, and activity profile."""
    name = profile.get("display_name") or profile.get("name") or "member"
    scope = (f"member profile, {profile.get('speech_count', 0)} speeches "
             f"{human_date(profile.get('first_seen'))} – "
             f"{human_date(profile.get('last_seen'))}")
    # The key is percent-encoded: canonical keys contain spaces ("bev mcarthur"),
    # and an unencoded space makes the Source line an unfollowable URL for the
    # agents this envelope exists for.
    head = envelope(stats, f"member: {name}", scope,
                    source_url=f"{SITE}/members/{quote(profile.get('name') or '')}")
    lines = [""]
    rate = profile.get("speeches_per_sitting_day")
    ident = " · ".join(x for x in (
        profile.get("party"), profile.get("electorate"),
        ", ".join(profile.get("houses") or []) or None,
        f"{rate:.2f} speeches per sitting day of their house" if rate is not None else None,
    ) if x)
    if ident:
        lines.append(ident)
    parties = profile.get("parties") or []
    if parties:
        lines.append("\n## Party record")
        for p in parties:
            lines.append(f"- {p['party']}: {human_date(p.get('first_seen'))} – "
                         f"{human_date(p.get('last_seen'))} "
                         f"({p.get('speech_count')} speeches)")
    roles = profile.get("roles") or []
    if roles:
        lines.append("\n## Roles")
        for r in roles:
            lines.append(f"- {r['role']}: {human_date(r.get('first_seen'))} – "
                         f"{human_date(r.get('last_seen'))} "
                         f"({r.get('speech_count')} speeches)")
    activity = profile.get("activity") or []
    if activity:
        lines.append("\n## Activity by type")
        for a in activity:
            lines.append(f"- {a['activity_type'] or 'Unclassified'}: {a['n']}")
    tops = profile.get("top_sections") or []
    if tops:
        lines.append("\n## Most-active debates/sections")
        for t in tops:
            lines.append(f"- {t['section_header']}: {t['n']} contributions")
    interactions = profile.get("interactions") or {}
    gives, receives = interactions.get("gives") or [], interactions.get("receives") or []
    if gives or receives:
        # Lower bounds, not counts: Hansard records an interjection's author
        # only when the Chair or the speaker names them, so anonymous
        # interjections are unattributable and absent from these totals.
        lines.append("\n## Interactions")
        lines.append("Named interjections recorded in Hansard — anonymous "
                     "interjections aren't attributable, so these are lower "
                     "bounds.")
        for heading, rows in (("Interjects on", gives),
                              ("Interjected by", receives)):
            if not rows:
                continue
            lines.append(f"\n{heading}:")
            for row in rows:
                who = row.get("display_name") or row.get("other_key")
                party = f" ({row['party']})" if row.get("party") else ""
                lines.append(f"- {who}{party}: {row.get('n')}")
    recent = profile.get("recent") or []
    if recent:
        lines.append("\n## Recent speeches")
        for r in recent:
            summary = f" — {r['summary']}" if r.get("summary") else ""
            lines.append(f"- {human_date(r.get('date'))}: {r.get('section_header')}"
                         f"{summary} (speech_id: {r['id']})")
    return head + "\n".join(lines)


def format_members_index(stats: dict, rows: list[dict], total: int,
                         page: int, pages: int,
                         filters: dict | None = None) -> str:
    """The members index as one line per member.

    Deliberately a pointer format, not a profile format: the line carries the
    canonical key so an agent can follow up with /members/<key>?format=md for
    the full record, rather than this endpoint trying to be that record for
    every member on the page at once.

    The rate is labelled "per sitting day of their house" for the same reason
    the profile is — it is speech_count / days THEIR house sat, so a value
    below 1.0 is a real, honest number and not a rounding artefact.
    """
    active = " · ".join(f"{k}={v}" for k, v in sorted((filters or {}).items())
                        if v)
    scope = f"page {page} of {pages} ({total:,} members total)"
    if active:
        scope += f", filtered: {active}"
    note = ("Follow up on any member with /members/<key>?format=md — the key "
            "is the last field on each line.",)
    head = envelope(stats, "members index", scope,
                    source_url=f"{SITE}/members", notes=note)
    lines = []
    for r in rows:
        name = r.get("display_name") or r.get("name")
        parties = " → ".join(r.get("parties") or
                             ([r["party"]] if r.get("party") else []))
        houses = ", ".join(r.get("houses") or [])
        first, last = r.get("first_seen"), r.get("last_seen")
        years = ""
        if first:
            years = str(first)[:4] + "–" + ("now" if r.get("is_current")
                                            else (str(last)[:4] if last else "?"))
        rate = r.get("speeches_per_sitting_day")
        bits = [x for x in (
            name,
            parties or None,
            r.get("electorate"),
            houses or None,
            years or None,
            f"{r.get('speech_count', 0)} speeches",
            (f"{float(rate):.2f} per sitting day of their house"
             if rate is not None else None),
            f"key: {r.get('name')}",
        ) if x]
        lines.append("- " + " — ".join(bits))
    if not lines:
        return head + "\n\nNo members match these filters."
    return head + "\n\n" + "\n".join(lines)
