"""Pure HTML → dataclass parsers. No I/O, no Postgres."""
from __future__ import annotations

import re
from datetime import date
from typing import List

from selectolax.parser import HTMLParser, Node

from .models import SpeechRef, SpeechDetail

_ISYSQUERY_RE = re.compile(r"/isysquery/([a-f0-9-]+)/(\d+)/doc/")
_PARTY_RE = re.compile(r"\(([A-Z]{2,5})\)\s*$")
_RESULT_COUNT_RE = re.compile(r"\b(\d[\d,]*)\s+results?\b", re.IGNORECASE)
_SPEAKER_PREFIX_RE = re.compile(
    r"^\s*([A-Z][A-Za-z]+\s+[A-Z][A-Z]+)"      # First Last (formal name in mixed-case + ALL-CAPS surname)
    r"\s+\(([^)]+)\)"                            # (Electorate or other parenthetical)
    r"(?:\s+\((\d{1,2}:\d{2})\))?"              # optional (HH:MM)
    r"\s*[:\-]"                                  # colon or dash separator
)


def _collapse_inline_ws(text: str) -> str:
    """Collapse whitespace WITHIN one paragraph, including newlines.

    Line wrapping and indentation inside a <p> are the source HTML's layout,
    not the speaker's structure, so they collapse to single spaces. Paragraph
    separation is applied by the caller, which is the only place that knows
    where a real break is. Never infer a break from punctuation: this is a
    verbatim record and an invented paragraph is a fidelity bug.
    """
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def _clean_member(text: str) -> tuple[str, str]:
    """Split '<name>\\xa0\\xa0(PARTY)' into (name, party). Trim NBSP and whitespace."""
    if not text:
        return "", ""
    t = text.replace("\xa0", " ").strip()
    # Collapse internal whitespace runs to single spaces.
    t = re.sub(r"\s+", " ", t)
    m = _PARTY_RE.search(t)
    if m:
        party = m.group(1)
        name = _PARTY_RE.sub("", t).strip()
        return name, party
    return t, ""


def _collect_per_block(tree: HTMLParser) -> List[dict]:
    """Walk the result table once and emit a dict per result block.

    A result block starts at a <div id="titlestyle"> and ends just before the
    next titlestyle (or end of table). Within each block we scope CSS selectors
    so a missing field in one block does NOT shift fields in the next block.
    """
    blocks: List[dict] = []
    table = tree.css_first("table#searchresultstable")
    if table is None:
        return blocks

    # Use traverse() to walk all descendants in document order, segmenting at
    # each titlestyle. (Note: iter() only walks immediate children — we need
    # traverse() to reach the deeply-nested rows in the table.)
    current: dict | None = None
    for node in table.traverse(include_text=False):
        if node.tag == "div" and node.attributes.get("id") == "titlestyle":
            if current is not None:
                blocks.append(current)
            current = {"title_node": node}
        elif current is not None:
            cls = node.attributes.get("class", "") or ""
            if node.attributes.get("title") == "House":
                current.setdefault("house_node", node)
            elif "result-member" in cls:
                current.setdefault("member_node", node)
            elif "activity" in cls:
                current.setdefault("activity_node", node)
            elif node.tag == "a" and "isysquery" not in (node.attributes.get("href") or ""):
                # PDF link is the non-isysquery anchor inside #pdficon.
                parent = node.parent
                if parent is not None and parent.attributes.get("id") == "pdficon":
                    current.setdefault("pdf_node", node)
    if current is not None:
        blocks.append(current)
    return blocks


def parse_enum_page(html: str, sitting_date: date, starting_sequence_id: int = 1) -> List[SpeechRef]:
    """Parse a search-results HTML page into a list of SpeechRef.

    sequence_id is assigned 1-indexed starting from ``starting_sequence_id``,
    so the orchestrator can stitch multi-page enumerations into a single
    monotonic sequence per sitting day.

    Returns empty list if the page contains "No results".
    """
    if "No results" in html:
        return []

    tree = HTMLParser(html)
    refs: List[SpeechRef] = []
    seq = starting_sequence_id

    for block in _collect_per_block(tree):
        title_node = block["title_node"]
        a = title_node.css_first("a")
        if a is None:
            continue
        href = a.attributes.get("href") or ""
        m = _ISYSQUERY_RE.search(href)
        if m is None:
            continue
        api_uuid = m.group(1)
        api_doc_index = int(m.group(2))
        debate_title = a.text(strip=True)

        house_node = block.get("house_node")
        member_node = block.get("member_node")
        activity_node = block.get("activity_node")
        pdf_node = block.get("pdf_node")

        speaker_name, speaker_party = (
            _clean_member(member_node.text(strip=True)) if member_node else ("", "")
        )
        refs.append(SpeechRef(
            api_uuid=api_uuid, api_doc_index=api_doc_index,
            sequence_id=seq,
            house=house_node.text(strip=True) if house_node else "",
            speaker_name=speaker_name,
            speaker_party=speaker_party,
            activity_type=activity_node.text(strip=True) if activity_node else "",
            debate_title=debate_title,
            pdf_url=(pdf_node.attributes.get("href") if pdf_node else "") or "",
            sitting_date=sitting_date,
        ))
        seq += 1

    return refs


def parse_total_result_count(html: str) -> int:
    """Return the integer 'X results' count from an enum page, or 0 if no results."""
    if "No results" in html:
        return 0
    m = _RESULT_COUNT_RE.search(html)
    return int(m.group(1).replace(",", "")) if m else 0


def parse_detail_page(html: str) -> SpeechDetail:
    """Extract body + speaker prefix from a /isysquery/<uuid>/<n>/doc/ page.

    The detail page wraps the speech in ``div.speech-content``. Inside that
    div the actual speech turns are ``<p>`` paragraphs; the div also contains
    a JS-driven "Search terms:" banner (``<script>``) and a block of
    ``<meta>`` tags carrying record metadata. We strip the banner/meta and
    extract the paragraph text. If no ``<p>`` paragraphs exist, we fall back
    to the cleaned text content of the div.
    """
    tree = HTMLParser(html)
    nodes = tree.css("div.speech-content")
    body_text = ""
    if nodes:
        # Use the last speech-content node — when the page contains both a
        # banner div and a content div, the body lives in the latter.
        node = nodes[-1]
        # Strip out non-speech noise that lives inside the same div.
        for noisy in node.css("script, style, meta"):
            noisy.decompose()
        ps = node.css("p")
        if ps:
            # Join on a blank line, not a space (hansard-klo). Each <p> is a real
            # paragraph the member spoke as one; joining them with " " and then
            # collapsing \s+ is what produced a corpus of 100,517 speeches with
            # zero newlines in it, the longest 322,876 characters unbroken.
            # Spacer <p> elements are dropped rather than emitted as blank gaps.
            paragraphs = [_collapse_inline_ws(p.text(separator=" ")) for p in ps]
            body_text = "\n\n".join(p for p in paragraphs if p)
        else:
            body_text = _collapse_inline_ws(node.text(separator=" "))
    else:
        body_text = _collapse_inline_ws(body_text)

    # Strip the upstream "Search terms:" banner if it survived <script> stripping.
    # The label is a bare text node sibling of the highlight script (not inside
    # any tag), so decompose() leaves it behind. About 13% of api detail pages
    # have it landing at the start of body_text otherwise.
    body_text = re.sub(r"^Search terms:\s*", "", body_text)

    m = _SPEAKER_PREFIX_RE.match(body_text)
    if m:
        speaker_formal = m.group(1).strip()
        speaker_electorate = m.group(2).strip()
        time_of_day = (m.group(3) or "").strip()
    else:
        speaker_formal = ""
        speaker_electorate = ""
        time_of_day = ""

    return SpeechDetail(
        body_text=body_text,
        speaker_formal=speaker_formal,
        speaker_electorate=speaker_electorate,
        time_of_day=time_of_day,
    )
