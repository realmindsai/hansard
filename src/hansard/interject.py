"""Extract recorded interjections from verbatim speech text.

Hansard embeds interjections inline in the interrupted member's speech:
"… – Lily D'Ambrosio interjected. …" (named) or "Members interjecting."
(anonymous). This module only READS text — attribution and word counts are
never altered (verbatim principle). Presiding-officer calls to order
("The SPEAKER: Order!") are procedure, not interjections, and are excluded.
"""
from __future__ import annotations

import re

# Anonymous first so "Members interjecting"/"A member interjected" never
# get half-captured as a name.
_ANON = re.compile(
    r"\b(?:Members?|Honourable members|An? (?:honourable )?member|"
    r"Opposition members?|Government members?)\s+interject(?:ed|ing)\b",
    re.IGNORECASE,
)
# A name: 2+ capitalised words (apostrophes, hyphens, dots allowed), plus
# lowercase name particles ("de", "van", …) that may appear mid-name but
# never as the final word. Tight bound so surrounding prose isn't
# swallowed.
_PARTICLES = ("de", "da", "van", "von", "der", "le", "la")
_NAMED = re.compile(
    r"(?<![\w'’-])"
    r"((?:(?:[A-Z][\w'’.\-]*|" + "|".join(_PARTICLES) + r")\s+){1,4}"
    r"[A-Z][\w'’.\-]*)"
    r"\s+interjected\b"
)

# Sentence-initial capitalised filler words that can precede a name inside
# the same capital-letter run (e.g. ". Then Danny O'Brien interjected") but
# are never themselves part of a member's name. Stripped from the front of
# a captured name, one at a time, as long as a word remains.
_LEADING_STOPWORDS = frozenset({
    "The", "A", "An", "This", "That", "These", "Those", "Then", "Now",
    "Later", "Meanwhile", "Next", "After", "Before", "When", "While",
    "Here", "There", "We", "I", "It", "So", "But", "And", "Or", "Yet",
    "However",
})

# Generic nouns that _NAMED can capitalisation-match (e.g. "The Members
# interjected") but that are not names — they describe an anonymous
# interjection our regex phrasing didn't happen to catch directly, so they
# still emit an event, just as `None` rather than a fabricated "name".
_GENERIC_NOUN_BLOCKLIST = frozenset({
    "member", "members", "honourable member", "honourable members",
    "government member", "government members",
    "opposition member", "opposition members",
})

# Presiding officers: "The SPEAKER interjected" is not a real interjection
# record (procedure, not a member speaking out of turn) — dropped entirely,
# not even as an anonymous event.
_PRESIDING_OFFICER_TITLES = frozenset({
    "speaker", "president", "deputy speaker", "acting speaker",
})


def _strip_leading_stopwords(name: str) -> str:
    words = name.split()
    while len(words) > 1 and words[0] in _LEADING_STOPWORDS:
        words = words[1:]
    return " ".join(words)


def _spans_overlap(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def extract_interjections(text: str | None) -> list[str | None]:
    """Return one entry per recorded interjection, in document order.

    A name string for a named interjection ("X interjected"), `None` for
    an anonymous one ("Members interjecting." / "A member interjected.").
    Presiding-officer "Order!" calls, and presiding officers "interjecting",
    are not interjections and are ignored.
    """
    if not text or "interject" not in text.lower():
        return []

    anon_matches = list(_ANON.finditer(text))
    anon_spans = [m.span() for m in anon_matches]

    # Single left-to-right scan over both patterns, ordered by match
    # start position, so anonymous and named interjections interleave in
    # document order (test_multiple_and_curly_apostrophe guards this).
    events: list[tuple[int, str | None]] = []
    for m in anon_matches:
        events.append((m.start(), None))
    for m in _NAMED.finditer(text):
        span = m.span()
        if any(_spans_overlap(span, a) for a in anon_spans):
            # Already counted via _ANON — e.g. "The Members interjected"
            # matches both patterns; don't double-count as a phantom name.
            continue
        name = _strip_leading_stopwords(m.group(1).strip())
        lname = name.lower()
        if lname in _PRESIDING_OFFICER_TITLES:
            continue
        if lname in _GENERIC_NOUN_BLOCKLIST:
            events.append((m.start(), None))
            continue
        events.append((m.start(), name))
    events.sort(key=lambda e: e[0])
    return [name for _, name in events]
