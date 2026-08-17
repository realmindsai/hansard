"""Sittings index: browse the corpus by the day Parliament sat.

"Sittings" was one of three nav items pointing at a "Coming soon." stub
(hansard-cbi). It is the one worth building: the corpus already knows every
sitting day, and "what happened on 14 August?" is a question search answers
badly — you cannot search for a date and get the day's business.

Grouping lives here as a pure function over rows so it can be tested without a
database, and because a year/month tree is easier to get right in Python than in
SQL.
"""
from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field

from .display import human_date

_MONTHS = ["January", "February", "March", "April", "May", "June",
           "July", "August", "September", "October", "November", "December"]


@dataclass
class SittingDay:
    date: str
    debates: int = 0
    speeches: int = 0
    speakers: int = 0
    houses: list[str] = field(default_factory=list)

    @property
    def _parsed(self) -> _dt.date | None:
        try:
            return _dt.date.fromisoformat(self.date)
        except (ValueError, TypeError):
            return None

    @property
    def label(self) -> str:
        """"14 August 2026", or the raw value if it will not parse."""
        return human_date(self.date) or self.date

    @property
    def weekday(self) -> str:
        d = self._parsed
        return d.strftime("%A") if d else ""


def group_by_period(days) -> list[dict]:
    """Group sitting days into a newest-first year → month → days tree.

    Days whose date will not parse are dropped rather than raising:
    speeches.date is TEXT, so a single bad value must not take out the page.
    """
    years: dict[int, dict] = {}

    for d in days or []:
        parsed = d._parsed
        if parsed is None:
            continue
        year = years.setdefault(parsed.year, {
            "year": parsed.year, "sitting_days": 0, "speeches": 0, "debates": 0,
            "_months": {},
        })
        month = year["_months"].setdefault(parsed.month, {
            "month": parsed.month, "label": _MONTHS[parsed.month - 1],
            "sitting_days": 0, "speeches": 0, "debates": 0, "days": [],
        })
        for bucket in (year, month):
            bucket["sitting_days"] += 1
            bucket["speeches"] += d.speeches
            bucket["debates"] += d.debates
        month["days"].append(d)

    out = []
    for year in sorted(years.values(), key=lambda y: -y["year"]):
        months = year.pop("_months")
        year["months"] = [
            {**m, "days": sorted(m["days"], key=lambda x: x.date, reverse=True)}
            for m in sorted(months.values(), key=lambda m: -m["month"])
        ]
        out.append(year)
    return out


# One row per sitting day. A debate is (date, section_header) — see CLAUDE.md on
# why filename cannot be used for this.
SITTING_DAYS_SQL = """
SELECT date,
       count(*)                                   AS speeches,
       count(DISTINCT section_header)             AS debates,
       count(DISTINCT speaker_key)                AS speakers,
       array_remove(array_agg(DISTINCT house), NULL) AS houses
FROM speeches
WHERE date IS NOT NULL AND date <> ''
GROUP BY date
ORDER BY date DESC
"""


def fetch_sitting_days(conn) -> list[SittingDay]:
    with conn.cursor() as cur:
        cur.execute(SITTING_DAYS_SQL)
        return [
            SittingDay(date=r[0], speeches=r[1], debates=r[2], speakers=r[3],
                       houses=list(r[4] or []))
            for r in cur.fetchall()
        ]


DAY_DEBATES_SQL = """
SELECT s.section_header,
       s.debate_title,
       s.house,
       count(*)                    AS contributions,
       count(DISTINCT s.speaker_key) AS speakers,
       min(s.filename)             AS filename,
       min(s.pdf_url)              AS pdf_url
FROM speeches s
WHERE s.date = %s AND s.section_header IS NOT NULL
GROUP BY 1, 2, 3
ORDER BY count(*) DESC, 1
"""


def fetch_day(conn, date: str) -> list[dict]:
    """Debates held on one sitting day, busiest first."""
    with conn.cursor() as cur:
        cur.execute(DAY_DEBATES_SQL, [date])
        columns = [c[0] for c in cur.description]
        return [dict(zip(columns, r)) for r in cur.fetchall()]
