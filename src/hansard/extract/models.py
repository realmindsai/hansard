"""Dataclasses for API extraction. See spec section 'Extraction Internals'."""
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class SpeechRef:
    """Reference to one indexed speech turn from a search-result page.

    sequence_id is assigned by the orchestrator (1-indexed running counter
    across all enum pages of the day), NOT by the parser.
    """
    api_uuid: str
    api_doc_index: int
    sequence_id: int
    house: str
    speaker_name: str
    speaker_party: str
    activity_type: str
    debate_title: str
    pdf_url: str
    sitting_date: date


@dataclass(frozen=True)
class SpeechDetail:
    """Fields parsed from a /isysquery/<uuid>/<n>/doc/ detail page."""
    body_text: str
    speaker_formal: str
    speaker_electorate: str
    time_of_day: str
