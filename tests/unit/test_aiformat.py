"""Unit tests for web/app/aiformat.py — the shared AI-facing formatter.

Pure functions, no DB. The envelope rules here are the contract shared by
?format=md, the MCP tools, and hansard-7pk copy blocks: every output opens
with the coverage window, states its own scope, and carries the
verbatim-not-fact caveat.
"""
import datetime as dt
import re

from web.app import aiformat


STATS = {
    "speech_count": 100517,
    "member_count": 193,
    "coverage_start": "2018-12-19",
    "coverage_end": "2026-08-14",
    "sitting_days": 354,
    "last_updated": dt.datetime(2026, 8, 14, 4, 12, 0),
}

SPEECH = {
    "id": 12345,
    "speaker": "Jacinta ALLAN",
    "display_name": "Jacinta Allan",
    "party": "ALP",
    "electorate": "Bendigo East",
    "house": "Legislative Assembly",
    "date": "2025-03-18",
    "section_header": "HOUSING STATEMENT",
    "activity_type": "Members statements",
    "text": "Full verbatim text of the speech. " * 40,
    "chunk_text": "an excerpt of the speech",
    "pdf_url": "https://example.parliament.vic.gov.au/x.pdf",
}


class TestEnvelope:
    def test_contains_window_and_counts(self):
        out = aiformat.envelope(STATS, "search: housing", "top 20 excerpts")
        assert "100,517 speeches" in out
        assert "19 December 2018" in out or "19 Dec 2018" in out
        assert "This block: top 20 excerpts." in out
        assert "does not make it true" in out

    def test_title_line(self):
        out = aiformat.envelope(STATS, "search: housing", "x")
        assert out.splitlines()[0] == "# Victorian Hansard — search: housing"

    def test_source_and_notes(self):
        out = aiformat.envelope(STATS, "t", "s", source_url="https://x/y",
                                notes=("A note.",))
        assert "Source: https://x/y" in out
        assert "A note." in out

    def test_survives_empty_stats(self):
        out = aiformat.envelope({}, "t", "s")
        assert "unavailable" in out.lower()

    def test_last_updated(self):
        out = aiformat.envelope(STATS, "t", "s")
        assert "2026-08-14" in out


class TestOutOfCoverage:
    def test_names_window_and_disclaims(self):
        note = aiformat.out_of_coverage_note(STATS, "Steve Bracks")
        assert "Steve Bracks" in note
        assert "2018" in note
        assert "not evidence" in note


class TestSpeechBlock:
    def test_full_uses_complete_text(self):
        out = aiformat.speech_block(SPEECH, full=True)
        assert SPEECH["text"].strip() in out

    def test_excerpt_uses_chunk_text(self):
        out = aiformat.speech_block(SPEECH, full=False)
        assert "an excerpt of the speech" in out
        assert SPEECH["text"].strip() not in out

    def test_carries_citation_fields(self):
        out = aiformat.speech_block(SPEECH)
        assert "Jacinta Allan" in out
        assert "ALP" in out and "Bendigo East" in out
        assert "Legislative Assembly" in out
        assert "HOUSING STATEMENT" in out
        assert "speech_id: 12345" in out
        assert "(https://example.parliament.vic.gov.au/x.pdf)" in out

    def test_handles_missing_fields(self):
        out = aiformat.speech_block({"text": "hi"})
        assert "hi" in out


class TestFormatSpeeches:
    def test_envelope_plus_separated_blocks(self):
        rows = [SPEECH, {**SPEECH, "id": 2, "text": "Second speech."}]
        out = aiformat.format_speeches(STATS, "test set", "2 speeches, full text", rows)
        assert out.count("\n---\n") == 1
        assert "Second speech." in out
        assert out.startswith("# Victorian Hansard — test set")


class TestJsonPayload:
    def test_shape_and_datetime_stringified(self):
        p = aiformat.json_payload(STATS, "test", [{"date": "2025-01-01",
                                                   "fetched_at": dt.datetime(2026, 1, 1)}])
        assert p["what"] == "test"
        assert p["coverage"]["speech_count"] == 100517
        assert isinstance(p["coverage"]["last_updated"], str)
        assert isinstance(p["results"][0]["fetched_at"], str)


class TestDebate:
    def _turns(self, n):
        return [{**SPEECH, "id": i, "sequence_id": i, "text": f"Turn {i} text."}
                for i in range(n)]

    def test_whole_debate_in_order(self):
        out = aiformat.format_debate(STATS, "BAIL BILL 2025", "2025-03-18", self._turns(3))
        assert out.index("Turn 0") < out.index("Turn 1") < out.index("Turn 2")

    def test_pagination_cuts_at_turn_boundary_and_says_so(self):
        out = aiformat.format_debate(STATS, "S", "2025-03-18", self._turns(90), part=1)
        assert "Turn 39 text." in out and "Turn 40 text." not in out
        assert "part 1 of 3" in out
        out2 = aiformat.format_debate(STATS, "S", "2025-03-18", self._turns(90), part=3)
        assert "Turn 89 text." in out2 and "Turn 79 text." not in out2


class TestBill:
    BILL = {
        "formal_title": "YOUTH JUSTICE BILL 2024",
        "title": "Youth justice bill 2024",
        "slug": "youth-justice-bill-2024",
        "year": 2024,
        "contributions": 120,
        "first_seen": "2024-05-01",
        "last_seen": "2024-08-15",
        "houses": ["Legislative Assembly", "Legislative Council"],
        "last_stage": "Third reading",
        "last_stage_date": "2024-08-15",
        "stages": [
            {"stage": "Second reading", "first": "2024-05-01", "last": "2024-06-10",
             "contributions": 80, "label": "1 May 2024 – 10 June 2024",
             "days": [{"date": "2024-05-01", "label": "1 May 2024",
                       "contributions": 40, "speakers": 12,
                       "filename": "2024-05-01_1", "pdf_url": None}]},
            {"stage": "Third reading", "first": "2024-08-15", "last": "2024-08-15",
             "contributions": 10, "label": "15 August 2024", "days": []},
        ],
        "other_business": [
            {"stage": "Questions without notice", "first": "2024-06-01",
             "last": "2024-06-01", "contributions": 2, "label": "1 June 2024",
             "days": []},
        ],
        "speakers": [{"name": "Jacinta Allan", "speaker_key": "jacinta allan",
                      "party": "ALP", "contributions": 5}],
    }

    def test_stages_and_other_business(self):
        out = aiformat.format_bill(STATS, self.BILL)
        assert "Second reading" in out and "Third reading" in out
        assert "Also raised in" in out
        assert "Questions without notice" in out

    def test_never_claims_passage_outcome(self):
        out = aiformat.format_bill(STATS, self.BILL)
        assert re.search(r"\b(passed|defeated|failed|rejected|became law)\b",
                         out, re.I) is None
        assert "Last recorded stage" in out


class TestSitting:
    def test_overview_without_full_text(self):
        debates = [{"section_header": "BAIL BILL 2025", "debate_title": None,
                    "house": "Assembly", "contributions": 40, "speakers": 12,
                    "filename": "2025-03-18_1", "pdf_url": "https://p/x.pdf"}]
        out = aiformat.format_sitting(STATS, "2025-03-18", debates)
        assert "BAIL BILL 2025" in out
        assert "40" in out
        assert "get_debate" in out  # pointer to how to drill in


class TestSpeakerProfile:
    def test_identity_and_party_timeline(self):
        profile = {
            "name": "jacinta allan", "display_name": "Jacinta Allan",
            "party": "ALP", "electorate": "Bendigo East",
            "first_seen": "2018-12-19", "last_seen": "2026-08-14",
            "speech_count": 2100, "sitting_days": 300,
            "parties": [{"party": "ALP", "first_seen": "2018-12-19",
                         "last_seen": "2026-08-14", "speech_count": 2100}],
            "activity": [{"activity_type": "Second reading", "n": 400}],
            "top_sections": [{"section_header": "QUESTIONS WITHOUT NOTICE", "n": 300}],
            "recent": [{"id": 9, "date": "2026-08-14",
                        "section_header": "BUDGET", "summary": "Argued X."}],
        }
        out = aiformat.format_speaker(STATS, profile)
        assert "Jacinta Allan" in out
        assert "ALP" in out and "Bendigo East" in out
        assert "Second reading" in out
        assert "speech_id: 9" in out or "id: 9" in out


class TestSpeakerRolesAndInteractions:
    """Task 11 landed the "## Roles" and "## Interactions" sections and the
    lower-bound caveat; this covers what wasn't already asserted by
    TestSpeakerProfile above: section headers + role date ranges + the exact
    caveat wording, the empty-list case (no empty headers), and the honest
    per-sitting-day rate in the identity line."""

    PROFILE = {
        "name": "jane smith", "display_name": "Jane Smith",
        "party": "ALP", "electorate": "Testville",
        "first_seen": "2018-12-19", "last_seen": "2026-08-14",
        "speech_count": 500, "sitting_days": 100,
        "speeches_per_sitting_day": 4.5,
        "roles": [{"role": "Minister for Testing", "first_seen": "2020-01-01",
                   "last_seen": "2022-06-30", "speech_count": 50}],
        "interactions": {
            "gives": [{"display_name": "Bob Jones", "other_key": "bob jones",
                       "party": "LIB", "n": 12}],
            "receives": [{"display_name": "Alice Green", "other_key": "alice green",
                          "party": "GRN", "n": 8}],
        },
    }

    def test_roles_and_interactions_sections_render(self):
        out = aiformat.format_speaker(STATS, self.PROFILE)
        assert "## Roles" in out
        assert "## Interactions" in out
        # Role date range, rendered through human_date.
        assert "1 January 2020" in out and "30 June 2022" in out
        assert ("Named interjections recorded in Hansard — anonymous "
                "interjections aren't attributable, so these are lower "
                "bounds.") in out

    def test_empty_roles_and_interactions_render_no_headers(self):
        profile = {**self.PROFILE, "roles": [],
                   "interactions": {"gives": [], "receives": []}}
        out = aiformat.format_speaker(STATS, profile)
        assert "## Roles" not in out
        assert "## Interactions" not in out

    def test_identity_line_includes_rate_when_present(self):
        out = aiformat.format_speaker(STATS, self.PROFILE)
        assert "4.50 speeches per sitting day of their house" in out

    def test_identity_line_omits_rate_when_none(self):
        profile = {**self.PROFILE, "speeches_per_sitting_day": None}
        out = aiformat.format_speaker(STATS, profile)
        assert "speeches per sitting day" not in out


class TestSearchResults:
    def test_excerpts_with_ids(self):
        rows = [{**SPEECH, "speech_id": 77, "id": None}]
        out = aiformat.format_search_results(STATS, "housing", "exact", rows,
                                             "top 1 ranked excerpts")
        assert "an excerpt of the speech" in out
        assert "77" in out
        assert "housing" in out
