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
# A name: 2+ capitalised words (apostrophes, hyphens, dots allowed), tight
# bound so surrounding prose isn't swallowed.
_NAMED = re.compile(
    r"(?<![\w'’-])((?:[A-Z][\w'’.\-]*\s+){1,4}[A-Z][\w'’.\-]*)\s+interjected\b"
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


def _strip_leading_stopwords(name: str) -> str:
    words = name.split()
    while len(words) > 1 and words[0] in _LEADING_STOPWORDS:
        words = words[1:]
    return " ".join(words)


def extract_interjections(text: str | None) -> list[str | None]:
    """Return one entry per recorded interjection, in document order.

    A name string for a named interjection ("X interjected"), `None` for
    an anonymous one ("Members interjecting." / "A member interjected.").
    Presiding-officer "Order!" calls are not interjections and are ignored.
    """
    if not text or "interject" not in text.lower():
        return []

    # Single left-to-right scan over both patterns, ordered by match
    # start position, so anonymous and named interjections interleave in
    # document order (test_multiple_and_curly_apostrophe guards this).
    events: list[tuple[int, str | None]] = []
    for m in _ANON.finditer(text):
        events.append((m.start(), None))
    for m in _NAMED.finditer(text):
        events.append((m.start(), _strip_leading_stopwords(m.group(1).strip())))
    events.sort(key=lambda e: e[0])
    return [name for _, name in events]
