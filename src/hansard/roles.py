"""Mine electorate + role titles from Hansard speech preambles.

Every API speech opens with "Name (Electorate – Role1, Role2) (HH:MM):".
The parenthetical is the only structured record of ministries/roles in the
corpus, so role timelines are OBSERVED ranges (first/last speech delivered
while holding the title), not appointment dates. Pure functions only — the
DB pass lives in extract/store.py.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# Dash variants Hansard uses between electorate and roles.
_DASH_SPLIT = re.compile(r"\s*[–—-]\s+")
_TIME_ONLY = re.compile(r"^\d{1,2}:\d{2}$")
_PREAMBLE = re.compile(
    r"^\s*(?P<name>[A-Z][^(:\n]{0,80}?)\s*\((?P<paren>[^)]{1,200})\)"
)


@dataclass
class Preamble:
    electorate: str | None
    roles: list[str] = field(default_factory=list)


def parse_preamble(text: str | None) -> Preamble | None:
    if not text:
        return None
    m = _PREAMBLE.match(text)
    if not m:
        return None
    paren = m.group("paren").strip()
    if not paren or _TIME_ONLY.match(paren):
        return None
    parts = _DASH_SPLIT.split(paren, maxsplit=1)
    electorate = parts[0].strip() or None
    roles: list[str] = []
    if len(parts) == 2:
        roles = [r.strip() for r in parts[1].split(",") if r.strip()]
    return Preamble(electorate=electorate, roles=roles)


def merge_roles(rows) -> tuple[list[dict], dict[str, str]]:
    """Fold per-speech preambles into role ranges + latest clean electorate."""
    ranges: dict[tuple[str, str], dict] = {}
    latest_elec: dict[str, tuple[str, str]] = {}  # key -> (date, electorate)
    for r in rows or []:
        key, date = r.get("speaker_key"), r.get("date") or ""
        if not key:
            continue
        p = parse_preamble(r.get("text"))
        if p is None:
            continue
        if p.electorate and (key not in latest_elec or date >= latest_elec[key][0]):
            latest_elec[key] = (date, p.electorate)
        for role in p.roles:
            entry = ranges.setdefault((key, role), {
                "speaker_key": key, "role": role,
                "first_seen": date, "last_seen": date, "speech_count": 0,
            })
            entry["speech_count"] += 1
            entry["first_seen"] = min(entry["first_seen"], date)
            entry["last_seen"] = max(entry["last_seen"], date)
    roles = [ranges[k] for k in sorted(ranges)]
    electorates = {k: v[1] for k, v in latest_elec.items()}
    return roles, electorates
