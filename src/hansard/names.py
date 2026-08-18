"""Speaker and party canonicalisation for identity resolution.

Why this exists (hansard-ggo): the members page showed the same person several
times — "David Limbrick" beside "David Limbrick (Libertarian)", two Lily
D'Ambrosios, two Michael O'Briens differing only by apostrophe character — with
blank party cells on the duplicates and mangled casing ("Bev Mcarthur").

The cause was downstream, not in the record. speeches.speaker already holds
correct casing ("Bev McArthur", "Gabrielle de Vietri", "Daniela De Martino",
"Kim O’Keeffe"); rebuild_speakers lowercased it to form the grouping key and the
templates then re-cased it with Jinja's `title` filter.

So: canonicalise for MATCHING only, and take display names verbatim from the
record. There are deliberately no Mc/Mac/O'/de casing heuristics here — any such
rule would have to choose between "Daniela De Martino" and "Gabrielle de Vietri"
and would get one of them wrong. The source already knows.
"""
from __future__ import annotations

import bisect
import re
import unicodedata

# Trailing parenthetical only, e.g. "David Limbrick (Libertarian)". Anchored at
# end so a mid-name parenthetical is left alone.
_TRAILING_PAREN = re.compile(r"\s*\([^)]*\)\s*$")
_WHITESPACE = re.compile(r"\s+")

# Distinct name forms for one person that no rule derives. Keyed on the
# otherwise-canonical key, mapped to the preferred key. Keep this list short and
# evidence-backed — each entry is a claim that two names are the same human.
_NAME_ALIASES = {
    "nicholas mcgowan": "nick mcgowan",
}

# Party codes the SAME member used interchangeably, which makes them a coding
# inconsistency rather than a defection. Verified by grouping speeches per
# person and looking for members carrying two codes at once:
#   clifford hayes  SA + SAP     Sustainable Australia
#   david limbrick  LD + LDP     Liberal Democrats
#   tim quilty      LD + LDP
#   fiona patten    RP + RVP     Reason Party
#   jeff bourman    SFP + SFFP   Shooters, Fishers and Farmers
#   rodney barton   TM + TMP     Transport Matters
# Deliberately NOT merged: ALP/IND (Cheeseman, Vaghela, Fowles), ALP/DLP
# (Somyurek), LIB/IND (Finn) — those are real party changes and belong in the
# timeline, not folded together.
_PARTY_ALIASES = {
    "LDP": "LD",
    "SAP": "SA",
    "RVP": "RP",
    "SFFP": "SFP",
    "TMP": "TM",
}


def _fold_apostrophes(value: str) -> str:
    """Map typographic apostrophes/quotes onto ASCII "'".

    NFKC does not do this — U+2019 RIGHT SINGLE QUOTATION MARK survives
    normalisation — so it has to be explicit. This is what makes
    "Michael O’Brien" and "Michael O'Brien" the same person.
    """
    for ch in ("’", "‘", "ʼ", "´", "`"):
        value = value.replace(ch, "'")
    return value


def canonical_key(raw: str | None) -> str:
    """Return the matching key for a raw speaker string.

    Folds apostrophe variants, strips a trailing party suffix, collapses
    whitespace, and casefolds. Applies the explicit name-alias map last.
    """
    if not raw:
        return ""
    value = unicodedata.normalize("NFKC", raw)
    value = _fold_apostrophes(value)
    value = _TRAILING_PAREN.sub("", value)
    value = _WHITESPACE.sub(" ", value).strip().casefold()
    return _NAME_ALIASES.get(value, value)


def canonical_party(code: str | None) -> str | None:
    """Collapse known duplicate party codes; return None for blank input."""
    if not code or not code.strip():
        return None
    code = code.strip().upper()
    return _PARTY_ALIASES.get(code, code)


def strip_party_suffix(raw: str) -> str:
    """Remove a trailing "(Party Name)" without touching casing."""
    return _TRAILING_PAREN.sub("", raw).strip()


def pick_display_name(variants) -> str | None:
    """Choose the display name from observed (raw_name, count) pairs.

    Takes the spelling the record uses most often, with the party suffix
    removed. Casing is preserved exactly as it appears in the source — see the
    module docstring for why nothing is reconstructed here. Ties break on the
    name to keep rebuilds deterministic.
    """
    cleaned: dict[str, int] = {}
    for raw, count in variants or []:
        if not raw:
            continue
        name = strip_party_suffix(unicodedata.normalize("NFKC", raw))
        if not name:
            continue
        cleaned[name] = cleaned.get(name, 0) + int(count or 0)
    if not cleaned:
        return None
    return max(sorted(cleaned), key=lambda n: cleaned[n])


def _minmax(current, candidate, newest: bool):
    """Track min/max over date strings, tolerating None. ISO dates sort lexically."""
    if candidate is None:
        return current
    if current is None:
        return candidate
    return max(current, candidate) if newest else min(current, candidate)


def merge_speakers(rows, sitting_rows=None, house_day_rows=None):
    """Collapse raw per-(speaker, party) aggregates into canonical entities.

    ``rows`` are dicts with keys: speaker, party, n, first_seen, last_seen,
    electorate, house — one row per distinct raw spelling and party code, which
    is what the SQL aggregation in store.py produces.

    ``sitting_rows`` is an optional iterable of ``(raw_speaker, date)`` pairs used
    to count the distinct sitting days each member spoke on. Supplying it adds
    ``sitting_days`` — this stays "days spoken", unchanged in meaning.

    ``house_day_rows`` is an optional iterable of ``(house, date)`` pairs — every
    day either chamber sat, regardless of who spoke. Supplying it adds
    ``house_sitting_days``: the count of distinct days the member's house(s) sat
    within the member's own first_seen..last_seen window. ``speeches_per_sitting_day``
    is then ``speech_count / house_sitting_days`` — the honest denominator, since
    a member can only be compared against the days their chamber actually sat, not
    the days they personally spoke. Both are None without ``house_day_rows``.

    Returns ``(speakers, parties)``:
      * speakers — one row per person, with ``name`` as the canonical lookup key,
        ``display_name`` taken verbatim from the record, and ``party`` set to the
        most recently observed party.
      * parties — the party timeline: one row per (person, party), so a genuine
        defection is preserved as history instead of collapsing into a single
        "mode of party" value.
    """
    people: dict[str, dict] = {}
    # (key, party) -> timeline entry
    timeline: dict[tuple[str, str], dict] = {}

    for r in rows or []:
        key = canonical_key(r.get("speaker"))
        if not key:
            continue
        n = int(r.get("n") or 0)
        party = canonical_party(r.get("party"))

        p = people.setdefault(key, {
            "name": key, "variants": [], "houses": set(), "speech_count": 0,
            "first_seen": None, "last_seen": None,
            "electorate": None, "_electorate_at": None,
            "party": None, "_party_at": None,
        })
        p["variants"].append((r.get("speaker"), n))
        p["speech_count"] += n
        p["first_seen"] = _minmax(p["first_seen"], r.get("first_seen"), newest=False)
        p["last_seen"] = _minmax(p["last_seen"], r.get("last_seen"), newest=True)
        if r.get("house"):
            p["houses"].add(r["house"])

        last = r.get("last_seen")
        # Most recent non-blank electorate wins.
        if r.get("electorate") and (p["_electorate_at"] is None or (last or "") >= p["_electorate_at"]):
            p["electorate"], p["_electorate_at"] = r["electorate"], last or ""
        # Current party = the one seen most recently. Rows whose party is blank
        # (the suffixed duplicates) must not clobber a known party.
        if party and (p["_party_at"] is None or (last or "") >= p["_party_at"]):
            p["party"], p["_party_at"] = party, last or ""

        if party:
            t = timeline.setdefault((key, party), {
                "name": key, "party": party, "speech_count": 0,
                "first_seen": None, "last_seen": None,
            })
            t["speech_count"] += n
            t["first_seen"] = _minmax(t["first_seen"], r.get("first_seen"), newest=False)
            t["last_seen"] = _minmax(t["last_seen"], r.get("last_seen"), newest=True)

    # Distinct sitting days per person, folded onto the same canonical key so a
    # day a member spoke under two spellings counts once.
    days: dict[str, set] = {}
    if sitting_rows is not None:
        for raw, day in sitting_rows:
            key = canonical_key(raw)
            if key and day:
                days.setdefault(key, set()).add(day)

    # Every day either chamber sat, regardless of who spoke — the denominator
    # for the honest per-sitting-day rate. Built once, before the speakers loop.
    house_days: dict[str, list[str]] = {}
    if house_day_rows is not None:
        for house, day in house_day_rows:
            if house and day:
                house_days.setdefault(house, []).append(day)
        for dates in house_days.values():
            dates.sort()

    speakers = []
    for key in sorted(people):
        p = people[key]
        sitting_days = len(days[key]) if key in days else None

        hsd = None
        if house_days and p["houses"] and p["first_seen"] and p["last_seen"]:
            window: set[str] = set()
            for h in p["houses"]:
                dates = house_days.get(h, [])
                lo = bisect.bisect_left(dates, p["first_seen"])
                hi = bisect.bisect_right(dates, p["last_seen"])
                window.update(dates[lo:hi])
            hsd = len(window) or None
        rate = round(p["speech_count"] / hsd, 2) if hsd else None

        speakers.append({
            "name": key,
            "display_name": pick_display_name(p["variants"]),
            "party": p["party"],
            "electorate": p["electorate"],
            "houses": sorted(p["houses"]),
            "first_seen": p["first_seen"],
            "last_seen": p["last_seen"],
            "speech_count": p["speech_count"],
            "sitting_days": sitting_days,
            "house_sitting_days": hsd,
            "speeches_per_sitting_day": rate,
        })

    parties = [timeline[k] for k in sorted(timeline)]
    return speakers, parties
