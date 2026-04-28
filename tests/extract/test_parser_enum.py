"""Parser tests for enumeration (search-result) pages."""
from datetime import date
from pathlib import Path

import pytest

from hansard.extract.parser import parse_enum_page

FIX = Path(__file__).parent / "fixtures"


def test_busy_day_returns_speech_refs():
    html = (FIX / "enum_2024-08-14_p01_bs10.html").read_text("utf-8")
    refs = parse_enum_page(html, sitting_date=date(2024, 8, 14), starting_sequence_id=1)
    # The fixture is a BATCHSIZE=10 page; expect ~10 result rows.
    assert 5 <= len(refs) <= 12, f"expected ~10 refs, got {len(refs)}"
    first = refs[0]
    assert first.sitting_date == date(2024, 8, 14)
    assert first.sequence_id == 1
    assert first.api_uuid           # non-empty
    assert first.api_doc_index >= 1
    assert first.house in {"Legislative Council", "Legislative Assembly"}
    assert first.pdf_url.startswith("https://")


def test_sequence_id_increments_within_page():
    html = (FIX / "enum_2024-08-14_p01_bs10.html").read_text("utf-8")
    refs = parse_enum_page(html, sitting_date=date(2024, 8, 14), starting_sequence_id=11)
    # Second page would start at 11; verify monotonic increase.
    seqs = [r.sequence_id for r in refs]
    assert seqs == list(range(11, 11 + len(refs)))


def test_no_results_returns_empty_list():
    html = (FIX / "enum_no_results.html").read_text("utf-8")
    refs = parse_enum_page(html, sitting_date=date(2024, 12, 25), starting_sequence_id=1)
    assert refs == []


def test_result_member_party_split():
    """speaker_name and speaker_party are split out of '<name>\\xa0(PARTY)' format."""
    html = (FIX / "enum_2024-08-14_p01_bs10.html").read_text("utf-8")
    refs = parse_enum_page(html, sitting_date=date(2024, 8, 14), starting_sequence_id=1)
    members_with_party = [r for r in refs if r.speaker_party]
    # At least some refs should have a parsed party (LIB / ALP / NAT / GRN / IND).
    assert members_with_party, "expected at least one ref with parsed party"
    assert all(r.speaker_party in {"ALP", "LIB", "NAT", "GRN", "IND", ""} or len(r.speaker_party) <= 6
               for r in members_with_party)


def test_speaker_optional_for_procedural_rows():
    """Some result rows (e.g. NOTICES OF MOTION) have no speaker — speaker_name='' is OK."""
    html = (FIX / "enum_2024-08-14_p01_bs10.html").read_text("utf-8")
    refs = parse_enum_page(html, sitting_date=date(2024, 8, 14), starting_sequence_id=1)
    # Don't assert any specific procedural row exists in this fixture; just verify
    # that empty speaker_name is permitted and doesn't crash the parser.
    for r in refs:
        assert isinstance(r.speaker_name, str)


from hansard.extract.parser import parse_total_result_count


def test_total_result_count_busy_day():
    html = (FIX / "enum_2024-08-14_p01_bs10.html").read_text("utf-8")
    n = parse_total_result_count(html)
    # 14 August 2024 returned 309 results in our probes — accept a window in case
    # the upstream index is updated between probe time and test time.
    assert 250 <= n <= 400, f"expected ~309 results, got {n}"


def test_total_result_count_no_results():
    html = (FIX / "enum_no_results.html").read_text("utf-8")
    assert parse_total_result_count(html) == 0
