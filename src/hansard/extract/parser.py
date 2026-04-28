"""Pure HTML → dataclass parsers. No I/O, no Postgres."""
from __future__ import annotations

import re
from datetime import date
from typing import List

from selectolax.parser import HTMLParser, Node

from .models import SpeechRef, SpeechDetail

_ISYSQUERY_RE = re.compile(r"/isysquery/([a-f0-9-]+)/(\d+)/doc/")
_PARTY_RE = re.compile(r"\(([A-Z]{2,5})\)\s*$")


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


def parse_detail_page(html: str) -> SpeechDetail:
    """Stub — implemented in Task 3.3."""
    raise NotImplementedError
