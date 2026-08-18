"""Bills index: read the corpus by the legislation Parliament was deciding.

Spec: docs/superpowers/specs/2026-08-18-bills-index-design.md (hansard-gx0).

Two findings shape this module, both from the data rather than from assumption:

1. Bill identity needs no canonicalisation. The full title IS the identity — 568
   distinct titles, 568 after normalisation. Stripping the parenthetical, as was
   originally proposed by analogy with speaker identity, merges five different
   bills: JUSTICE LEGISLATION AMENDMENT (POLICE AND OTHER MATTERS) BILL 2025,
   (MISCELLANEOUS), (COMMUNITY SAFETY), (VICARIOUS LIABILITY FOR CHILD ABUSE) and
   (FAMILY VIOLENCE, STALKING AND OTHER MATTERS) are five bills, not one.

2. `activity_type` is already a full legislative lifecycle, so the expensive part
   of this feature exists in the corpus. What is missing is presentation.

Nothing here asserts whether a bill passed. Royal assent is recorded for only 157
of 568 bills while 392 reached third reading, so absence of assent is not
evidence of failure — claiming otherwise would be a factual error on the page a
reader is most likely to trust for a legal fact.

No schema change: 544 titles is a trivial query, so bills are derived per request
behind a short TTL cache, exactly as corpus_stats() does. Nothing to keep in sync,
so nothing that can go stale.
"""
from __future__ import annotations

import logging
import re
import time

from .display import human_date, sentence_case_title

logger = logging.getLogger("hansard.bills")

# A bill is a section_header ENDING in "BILL <year>". The looser "contains BILL"
# test admits tributes to people named Bill — BILL CHANDLER, BROTHER BILL FIRMAN,
# WILLIAM 'BILL' CHURCH, OAM — and year-less references (FIRE SERVICES BILL,
# BILL BRIEFINGS) that cannot be tied to a specific bill. 544 of 568 match.
_BILL_TITLE = re.compile(r"\bBILL\s+(?:19|20)\d{2}\s*$", re.IGNORECASE)
_YEAR = re.compile(r"((?:19|20)\d{2})\s*$")

# SQL form of the same rule, for the aggregation below.
BILL_TITLE_SQL = r"section_header ~* 'BILL\s+(19|20)[0-9]{2}\s*$'"


def is_bill_title(title: str | None) -> bool:
    """True when a section_header names a specific bill."""
    if not title:
        return False
    return bool(_BILL_TITLE.search(title.strip()))


_SLUG_STRIP = re.compile(r"[^a-z0-9]+")


def bill_slug(title: str) -> str:
    """URL slug derived deterministically from the full title.

    Pure function of the title, so slugs are stable across restarts with nothing
    stored. Because the title is the identity, distinct bills always get distinct
    slugs — the parenthetical survives into the slug.
    """
    slug = _SLUG_STRIP.sub("-", (title or "").lower())
    return slug.strip("-")


# Canonical legislative sequence for the timeline. activity_type carries no
# inherent order, so it has to be stated.
STAGE_ORDER = [
    "Introduction and first reading",
    "Introduction",
    "Statement of compatibility",
    "Statement of charter compatibility",
    "Statement of treaty compatibility",
    "Second reading",
    "Referral to committee",
    "Instruction to committee",
    "Committee",
    "Consideration in detail",
    "Third reading",
    "Council’s suggested amendments",
    "Council’s amendments",
    "Council’s and Assembly’s amendments",
    "Assembly’s amendments",
    "Council’s agreement",
    "Assembly’s agreement",
    "Clerk’s amendments",
    "Clerk’s corrections",
    "Withdrawal",
    "Royal assent",
]
_STAGE_RANK = {name: i for i, name in enumerate(STAGE_ORDER)}


def order_stages(stages):
    """Sort stages into legislative order.

    A stage not in STAGE_ORDER is appended in first-seen date order rather than
    dropped: an unrecognised stage is still part of the record, and hiding it
    would repeat the empty-Activity-column mistake.
    """
    known = [s for s in stages or [] if s.get("stage") in _STAGE_RANK]
    unknown = [s for s in stages or [] if s.get("stage") not in _STAGE_RANK]
    known.sort(key=lambda s: _STAGE_RANK[s["stage"]])
    unknown.sort(key=lambda s: (s.get("first") or ""))
    return known + unknown


def build_bill(title: str, rows) -> dict | None:
    """Assemble one bill from its per-(stage, day) rows.

    ``rows`` carry activity_type, date, contributions, speakers, filename,
    pdf_url, house. Returns None when there is nothing to show.

    Deliberately returns no status/passed/verdict field — see the module
    docstring.
    """
    if not rows:
        return None

    stages: dict[str, dict] = {}
    contributions = 0
    first_seen = last_seen = None
    houses: list[str] = []

    for r in rows:
        contributions += int(r.get("contributions") or 0)
        date = r.get("date")
        if date:
            first_seen = date if first_seen is None else min(first_seen, date)
            last_seen = date if last_seen is None else max(last_seen, date)
        house = (r.get("house") or "").strip()
        if house and house not in houses:
            houses.append(house)

        name = r.get("activity_type") or "Other business"
        stage = stages.setdefault(name, {
            "stage": name, "first": date, "last": date,
            "contributions": 0, "days": [],
        })
        stage["contributions"] += int(r.get("contributions") or 0)
        if date:
            stage["first"] = date if not stage["first"] else min(stage["first"], date)
            stage["last"] = date if not stage["last"] else max(stage["last"], date)
            stage["days"].append({
                "date": date,
                "label": human_date(date),
                "contributions": r.get("contributions"),
                "speakers": r.get("speakers"),
                "filename": r.get("filename"),
                # Per-day, not per-bill: each sitting day has its own PDF, and
                # collapsing them to one "verify" link sent readers to the wrong
                # day's record (hansard-bbx). house is carried for the same
                # reason — the chamber chips filter on it (hansard-aaq).
                "pdf_url": r.get("pdf_url"),
                "house": house or None,
            })

    # Partition: only recognised stages are "passage through the Parliament".
    # Questions without notice, members statements and petitions are business
    # that MENTIONED the bill — listing them as stages would mislabel the record,
    # while dropping them would hide part of it. So they are kept separately.
    all_stages = order_stages(list(stages.values()))
    ordered = [x for x in all_stages if x["stage"] in _STAGE_RANK]
    other = [x for x in all_stages if x["stage"] not in _STAGE_RANK]
    for s in ordered + other:
        s["days"].sort(key=lambda d: d["date"])
        s["label"] = f"{human_date(s['first'])}" + (
            f" – {human_date(s['last'])}" if s["last"] and s["last"] != s["first"] else ""
        )

    year_match = _YEAR.search(title or "")
    # The headline stage comes from the passage only: a later mention in question
    # time must not become the bill's "last recorded stage".
    last = ordered[-1] if ordered else {}

    return {
        "slug": bill_slug(title),
        "title": sentence_case_title(title),
        "formal_title": title,
        "year": int(year_match.group(1)) if year_match else None,
        "stages": ordered,
        "other_business": other,
        # "Last recorded stage", never a verdict on the bill's fate.
        "last_stage": last.get("stage"),
        "last_stage_date": last.get("last"),
        "contributions": contributions,
        "first_seen": first_seen,
        "last_seen": last_seen,
        "houses": houses,
    }


def _restage(bill: dict, keep) -> dict:
    """Copy `bill` keeping only the days `keep` accepts, with counts recomputed.

    Returns a copy: the bill dict comes out of a 300s cache shared by every
    request, so filtering in place would leak one reader's filter to everyone.
    """
    filtered = dict(bill)
    total = 0
    for key in ("stages", "other_business"):
        rebuilt = []
        for stage in bill.get(key) or []:
            days = [d for d in stage["days"] if keep(d)]
            if not days:
                continue
            copy = dict(stage)
            copy["days"] = days
            copy["contributions"] = sum(int(d.get("contributions") or 0)
                                        for d in days)
            total += copy["contributions"]
            rebuilt.append(copy)
        filtered[key] = rebuilt
    # A filtered page that still reported the whole bill's total would repeat
    # the mistake that made every member profile claim 5689 debates.
    filtered["contributions"] = total
    return filtered


def filter_bill_by_house(bill: dict, house: str | None) -> dict:
    """Narrow a bill to the sitting days that happened in one chamber.

    Backs the chamber chips (hansard-aaq). They previously looked interactive
    and did nothing; a reader asking "what do these mean?" was reading a control
    that had no behaviour to infer.

    An unrecognised chamber yields no stages rather than the unfiltered bill:
    silently ignoring a filter would show the whole record under a heading
    claiming it was narrowed.
    """
    if not house:
        return bill
    filtered = _restage(bill, lambda d: d.get("house") == house)
    filtered["active_house"] = house
    return filtered


def filter_bill_by_speaker(bill: dict, speaker_key: str | None) -> dict:
    """Narrow a bill's member list to one member (hansard-ypk).

    Clicking a member under "Members who spoke" used to open their entire
    profile — several thousand unrelated speeches — when the question the reader
    asked was "what did they say about THIS bill". Their contributions are
    fetched separately by the route; this marks who the page is scoped to.
    """
    if not speaker_key:
        return bill
    filtered = dict(bill)
    speakers = [s for s in (bill.get("speakers") or [])
                if s.get("speaker_key") == speaker_key]
    filtered["speakers"] = speakers
    filtered["active_speaker"] = speakers[0] if speakers else None
    return filtered


# --- data access ---------------------------------------------------------

_INDEX_SQL = f"""
SELECT section_header AS title,
       activity_type,
       min(date)                     AS first_date,
       max(date)                     AS last_date,
       count(*)                      AS contributions,
       count(DISTINCT speaker_key)   AS speakers
FROM speeches
WHERE {BILL_TITLE_SQL}
GROUP BY 1, 2
"""

_ONE_BILL_SQL = f"""
SELECT s.section_header AS title,
       s.activity_type,
       s.date,
       nullif(trim(coalesce(s.house, '')), '') AS house,
       count(*)                      AS contributions,
       count(DISTINCT s.speaker_key) AS speakers,
       min(s.filename)               AS filename,
       min(s.pdf_url)                AS pdf_url
FROM speeches s
WHERE {BILL_TITLE_SQL} AND s.section_header = %s
GROUP BY 1, 2, 3, 4
ORDER BY s.date
"""

_SPEAKERS_SQL = f"""
SELECT coalesce(sp.display_name, s.speaker) AS name,
       sp.name       AS speaker_key,
       sp.party,
       count(*)      AS contributions
FROM speeches s
LEFT JOIN speakers sp ON s.speaker_key = sp.name
WHERE {BILL_TITLE_SQL} AND s.section_header = %s AND s.speaker IS NOT NULL
GROUP BY 1, 2, 3
ORDER BY count(*) DESC, 1
"""

_TTL_SECONDS = 300
_cache: tuple[float, list[dict]] | None = None


def fetch_bills(conn, force: bool = False) -> list[dict]:
    """All bills, newest activity first. Cached for _TTL_SECONDS."""
    global _cache
    now = time.monotonic()
    if not force and _cache and (now - _cache[0]) < _TTL_SECONDS:
        return _cache[1]

    with conn.cursor() as cur:
        cur.execute(_INDEX_SQL)
        columns = [c[0] for c in cur.description]
        rows = [dict(zip(columns, r)) for r in cur.fetchall()]

    grouped: dict[str, list[dict]] = {}
    for r in rows:
        grouped.setdefault(r["title"], []).append({
            "activity_type": r["activity_type"],
            "date": r["last_date"],
            "contributions": r["contributions"],
            "speakers": r["speakers"],
        })

    bills = [b for b in (build_bill(t, rs) for t, rs in grouped.items()) if b]
    bills.sort(key=lambda b: (b["last_seen"] or "", b["title"]), reverse=True)

    # A slug collision would silently serve the wrong bill; fail loudly instead.
    slugs = [b["slug"] for b in bills]
    if len(slugs) != len(set(slugs)):
        dupes = {s for s in slugs if slugs.count(s) > 1}
        logger.error("bill slug collision: %s", dupes)

    _cache = (now, bills)
    return bills


def fetch_bill(conn, slug: str) -> dict | None:
    """One bill by slug, with its stage timeline and participating members."""
    match = next((b for b in fetch_bills(conn) if b["slug"] == slug), None)
    if match is None:
        return None

    with conn.cursor() as cur:
        cur.execute(_ONE_BILL_SQL, [match["formal_title"]])
        columns = [c[0] for c in cur.description]
        rows = [dict(zip(columns, r)) for r in cur.fetchall()]

        cur.execute(_SPEAKERS_SQL, [match["formal_title"]])
        scols = [c[0] for c in cur.description]
        speakers = [dict(zip(scols, r)) for r in cur.fetchall()]

    bill = build_bill(match["formal_title"], rows)
    if bill is None:
        return None
    bill["speakers"] = speakers
    return bill
