"""Presentation helpers: human dates, bill-title casing, procedural-text detection.

These exist because the site is a civic record and its chrome kept
misrepresenting it: ISO dates read as machine output (hansard-r2g), Hansard's
all-caps bill titles were shouted three times per card (hansard-eh7), and cards
led with tabling formulae instead of anything a reader wanted.

Everything here is render-time only. Stored values keep the record's own
spelling and casing — nothing in this module writes to the database.
"""
from __future__ import annotations

import datetime as _dt
import re

_MONTHS = ["January", "February", "March", "April", "May", "June",
           "July", "August", "September", "October", "November", "December"]


def human_date(value) -> str:
    """Render a date as "2 April 2026".

    Accepts date/datetime objects or strings. speeches.date is TEXT, so
    unparseable values are returned unchanged rather than raising — a bad date
    should not take down a page.
    """
    if value is None or value == "":
        return ""
    if isinstance(value, (_dt.date, _dt.datetime)):
        d = value
    else:
        text = str(value).strip()
        head = text.split("T")[0].split(" ")[0]
        try:
            d = _dt.date.fromisoformat(head)
        except ValueError:
            return str(value)
    return f"{d.day} {_MONTHS[d.month - 1]} {d.year}"


# Words left lowercase inside a title (never in first position).
_SMALL_WORDS = {
    "a", "an", "and", "as", "at", "be", "but", "by", "for", "from", "if", "in",
    "into", "nor", "of", "on", "or", "over", "per", "the", "to", "up", "via",
    "with", "within", "without",
}

# Tokens whose casing must survive verbatim. Keyed by uppercase form.
_ACRONYMS = {
    "MP": "MP", "MPS": "MPs", "VCAT": "VCAT", "TAFE": "TAFE", "GST": "GST",
    "COVID": "COVID", "COVID-19": "COVID-19", "WORKSAFE": "WorkSafe",
    "ALP": "ALP", "IBAC": "IBAC", "CFA": "CFA", "SES": "SES", "NDIS": "NDIS",
    "PTV": "PTV", "EPA": "EPA", "AFL": "AFL", "TAC": "TAC", "VEC": "VEC",
    "ATO": "ATO", "ACCC": "ACCC", "COAG": "COAG", "OECD": "OECD", "GP": "GP",
    "GPS": "GPs", "ICU": "ICU", "LGBTIQ": "LGBTIQ", "LGBTIQA": "LGBTIQA",
    "RSPCA": "RSPCA", "RACV": "RACV", "CBD": "CBD", "THC": "THC",
}

# Digits are included after the first letter so hyphenated forms like COVID-19
# match as one token and can be found in the acronym table.
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9'’.-]*")


def sentence_case_title(title: str | None) -> str:
    """Case an ALL-CAPS Hansard title for display.

    Only all-caps input is reformatted — mixed-case titles are assumed to be
    intentional and are passed through. The stored value is never modified; this
    is display-only so the record keeps its own text.
    """
    if not title:
        return ""
    # Anything already carrying lowercase letters is left alone.
    if any(c.islower() for c in title):
        return title

    def fix(match: re.Match) -> str:
        word = match.group(0)
        upper = word.upper()
        if upper in _ACRONYMS:
            return _ACRONYMS[upper]
        lower = word.lower()
        if match.start() > 0 and lower in _SMALL_WORDS:
            return lower
        return lower[:1].upper() + lower[1:]

    return _WORD.sub(fix, title)


# Formulae that carry no substance. Anchored loosely because Hansard phrasing
# varies, but each pattern names a specific procedural act.
_PROCEDURAL_PATTERNS = [
    r"\bstatement of compatibility\b",
    r"\bbe now read a (first|second|third) time\b",
    r"\bi move that the bill\b",
    r"\bincorporated into hansard\b",
    r"\bi lay on the table\b",
    r"\blaid on the table\b",
    r"\bordered that\b.*\bbe (printed|incorporated)\b",
    r"\bcharter of human rights and responsibilities\b",
    r"\bi present a (statement|report)\b",
    r"\bsecond-reading speech\b",
]
_PROCEDURAL = re.compile("|".join(_PROCEDURAL_PATTERNS), re.IGNORECASE)

# Raw speech text shorter than this is usually an interjection or fragment
# rather than a usable pull quote. Deliberately NOT applied to a curated
# representative_quote, which is short on purpose.
MIN_QUOTABLE_CHARS = 80


def is_procedural(text: str | None) -> bool:
    """True when a passage is tabling/motion boilerplate rather than argument.

    Blank text counts as procedural so that "pick the first non-procedural
    passage" never selects an empty quote. Length is not considered here — see
    is_quotable_text for that.
    """
    if not text or not text.strip():
        return True
    return bool(_PROCEDURAL.search(text))


def is_quotable_text(text: str | None) -> bool:
    """True when raw speech text is substantive AND long enough to pull from."""
    if is_procedural(text):
        return False
    return len(text.strip()) >= MIN_QUOTABLE_CHARS


# Hansard writes the attribution into the speech text itself, e.g.
#   "Anthony CARBINES (Ivanhoe – Leader of the House, Minister for Police) (09:39): …"
#   "Matt FREGON (Ashwood) (17:10): (1720) My adjournment matter is …"
# Quoting the start of the text therefore opens with the member's name and full
# ministerial title instead of anything they said. Requiring the bracketed
# timestamp before the colon keeps this from firing on an ordinary sentence that
# merely contains a colon.
_SPEECH_PREAMBLE = re.compile(
    r"""^\s*
        [^():]{2,80}                 # speaker name, optionally with electorate/roles
        \([^)]{1,200}\)\s*           # (Electorate – Roles)
        \(\d{1,2}:\d{2}\)\s*:\s*     # (HH:MM):
        (?:\(\d{2,6}\)\s*)?          # optional adjournment reference number
    """,
    re.VERBOSE,
)


_LEADING_DATE = re.compile(r"^(\d{4}-\d{2}-\d{2})")


def date_from_filename(filename: str | None) -> str | None:
    """Pull the sitting date out of a speeches.filename value.

    speeches.filename is per-SPEECH — "2026-07-29_259" is date plus position in
    the day, not a sitting file. A debate is therefore identified by
    (date, section_header); filename alone selects a single speech, which is why
    the debate page used to show one contribution instead of the whole debate.
    Legacy PDF-style names ("2026-08-14_Legislative_Council_Proof.pdf") share the
    same leading-date shape.
    """
    if not filename:
        return None
    match = _LEADING_DATE.match(filename)
    return match.group(1) if match else None


def strip_speech_preamble(text: str | None) -> str:
    """Remove Hansard's leading speaker attribution from a speech body."""
    if not text:
        return ""
    return _SPEECH_PREAMBLE.sub("", text, count=1).strip()


_PARA_BREAK = re.compile(r"\n\s*\n")


def paragraphs(text: str | None) -> list[str]:
    """Split a speech body into paragraphs for rendering (hansard-klo).

    Splits ONLY on blank lines — the breaks the source HTML's <p> elements
    carried and the extract now preserves. It never infers a break from
    sentence endings or length: this is a verbatim parliamentary record, and
    invented structure would misrepresent how something was said.

    Rows extracted before the backfill have no newlines at all and come back as
    a single paragraph, which is exactly the old rendering — so this is safe to
    deploy ahead of the backfill completing.
    """
    if not text:
        return []
    return [p for p in (part.strip() for part in _PARA_BREAK.split(text)) if p]


def pick_quote(candidates) -> str:
    """Return the first substantive passage from ``candidates``, else the first non-empty."""
    items = [c for c in (candidates or []) if c and str(c).strip()]
    for c in items:
        if not is_procedural(c):
            return str(c).strip()
    return str(items[0]).strip() if items else ""
