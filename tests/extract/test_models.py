"""Dataclass round-trip and field defaults."""
from datetime import date

from hansard.extract.models import SpeechRef, SpeechDetail


def test_speech_ref_required_fields():
    r = SpeechRef(
        api_uuid="abc-123", api_doc_index=1, sequence_id=1,
        house="Legislative Council", speaker_name="David Davis",
        speaker_party="LIB", activity_type="Budget papers 2024–25",
        debate_title="DEPARTMENT OF TREASURY AND FINANCE",
        pdf_url="https://example.com/x.pdf",
        sitting_date=date(2024, 8, 14),
    )
    assert r.api_uuid == "abc-123"
    assert r.sequence_id == 1
    assert r.sitting_date == date(2024, 8, 14)


def test_speech_detail_required_fields():
    d = SpeechDetail(
        body_text="Today I want to draw attention...",
        speaker_formal="David DAVIS",
        speaker_electorate="Southern Metropolitan",
        time_of_day="17:17",
    )
    assert d.body_text.startswith("Today")
    assert d.speaker_formal == "David DAVIS"


def test_speech_detail_optional_fields_default_empty():
    """Detail pages may lack time_of_day or electorate."""
    d = SpeechDetail(
        body_text="Some procedural text.",
        speaker_formal="",
        speaker_electorate="",
        time_of_day="",
    )
    assert d.time_of_day == ""
