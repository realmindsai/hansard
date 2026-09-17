"""Homepage feed: group a sitting day's speeches into one card per debate.

Previously the feed iterated speeches, so a debate containing several speeches by
the same member produced several near-identical cards — the reported symptom was
a hero card with a quote followed by a bare, snippet-less repeat of the same
speaker, bill and date (hansard-5q4).

Grouping happens here in Python rather than SQL so it can be unit-tested, and
because a single sitting day is only a few hundred rows.
"""
from __future__ import annotations

from .display import (is_procedural, is_quotable_text, sentence_case_title,
                      strip_speech_preamble)


def _chamber(house: str | None, page_header: str | None = None) -> str | None:
    """Resolve the chamber, preferring speeches.house.

    page_header is NULL on every row in the corpus and always has been, so the
    old `"council" in page_header else Assembly` test silently labelled every
    debate "Legislative Assembly". house is populated. Returns None when neither
    is known rather than guessing a chamber.
    """
    for value in (house, page_header):
        text = (value or "").lower()
        if "council" in text:
            return "Legislative Council"
        if "assembly" in text:
            return "Legislative Assembly"
    return None


def build_debate_cards(rows, limit: int | None = None) -> list[dict]:
    """Collapse speech rows into debate cards, busiest debate first.

    ``rows`` are speech dicts for one sitting day. A debate is identified by
    (date, section_header). NOT by filename: speeches.filename is per-speech
    ("2026-07-29_259" is date plus position in the day), so keying on it gave
    every speech its own card and made every card read "1 contribution".
    """
    debates: dict[tuple, dict] = {}

    for r in rows or []:
        key = (r.get("date"), r.get("section_header"))
        card = debates.setdefault(key, {
            "filename": r.get("filename"),
            "section_header": r.get("section_header"),
            "title": sentence_case_title(r.get("debate_title") or r.get("section_header")),
            "date": r.get("date"),
            "chamber": _chamber(r.get("house"), r.get("page_header")),
            "contributions": 0,
            "_speakers": {},          # canonical key -> [display name, count]
            "_quotes": [],
            "pdf_url": r.get("pdf_url"),
            "page_no": r.get("page_no"),
            "party": r.get("party"),
            "electorate": r.get("electorate"),
            "summary": None,
        })

        card["contributions"] += 1

        # Count speakers on the canonical key so one member appearing under two
        # spellings is not counted twice.
        spk_key = r.get("speaker_key") or (r.get("speaker") or "").lower()
        entry = card["_speakers"].setdefault(spk_key, [r.get("speaker"), 0, r])
        entry[1] += 1

        # A curated representative_quote is preferred, but only if it is not
        # itself boilerplate — several are tabling formulae. It is exempt from the
        # length floor, being short on purpose; raw text is not. Each candidate
        # carries its own speech row: the byline must be the person who said it.
        curated = r.get("representative_quote")
        if curated and str(curated).strip():
            card["_quotes"].append((str(curated).strip(), True, r))
        # Strip Hansard's attribution preamble so the quote opens on substance.
        body = strip_speech_preamble(r.get("text"))
        if body:
            card["_quotes"].append((body, False, r))
        if card["summary"] is None and r.get("summary"):
            card["summary"] = r["summary"]

    cards = []
    for card in debates.values():
        speakers = card.pop("_speakers")
        quotes = card.pop("_quotes")

        # Lead speaker = biggest contributor; ties break on name for determinism.
        lead_key = max(sorted(speakers), key=lambda k: speakers[k][1])
        lead = speakers[lead_key]
        card["lead_speaker"] = lead[0]
        card["speaker_count"] = len(speakers)
        # Attribution and party come from the lead speaker's own row.
        lead_row = lead[2]
        card["party"] = lead_row.get("party")
        card["electorate"] = lead_row.get("electorate")
        card["pdf_url"] = lead_row.get("pdf_url") or card["pdf_url"]

        def usable(text: str, curated: bool) -> bool:
            # Curated quotes only have to avoid boilerplate; raw speech text must
            # also clear the length floor.
            return not is_procedural(text) if curated else is_quotable_text(text)

        # Quote selection order: the lead speaker's own usable quote, then any
        # other member's usable quote, then the lead's boilerplate, then any
        # boilerplate — a card is never quote-less. When the chosen quote is
        # not the lead's, the byline SWITCHES to the quote's actual author:
        # on a verbatim record, the name under a quote must be the person who
        # said it (a real front-page card put a Liberal's words under the ALP
        # minister who happened to be the debate's busiest contributor).
        def spk(row):
            return row.get("speaker_key") or (row.get("speaker") or "").lower()

        good_lead = [q for q in quotes if spk(q[2]) == lead_key and usable(q[0], q[1])]
        good_other = [q for q in quotes if spk(q[2]) != lead_key and usable(q[0], q[1])]
        any_lead = [q for q in quotes if spk(q[2]) == lead_key]
        chosen = (good_lead or good_other or any_lead or quotes or [None])[0]
        if chosen is None:
            card["quote"] = ""
            card["quote_speaker"] = None
            card["quote_party"] = None
            card["quote_electorate"] = None
            card["quote_pdf_url"] = None
        else:
            card["quote"] = chosen[0]
            author_row = chosen[2]
            card["quote_speaker"] = author_row.get("speaker")
            card["quote_party"] = author_row.get("party")
            card["quote_electorate"] = author_row.get("electorate")
            card["quote_pdf_url"] = author_row.get("pdf_url") or card["pdf_url"]
        cards.append(card)

    cards.sort(key=lambda c: (-c["contributions"], c["title"] or ""))
    return cards[:limit] if limit else cards
