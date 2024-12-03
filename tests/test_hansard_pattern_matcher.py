import pytest
from hansard.hansard_pattern_matcher import HansardPatternMatcher
import re

@pytest.fixture
def matcher():
    return HansardPatternMatcher()

def test_speaker_extraction(matcher):
    test_cases = [
        (
            "Mary-Anne THOMAS (Macedon - Leader of the House, Minister for Health, Minister for Health Infrastructure, Minister for Ambulance Services) (09:39): Some speech",
            "Mary-Anne THOMAS"
        ),
        (
            "The SPEAKER: Order in the house!",
            "The SPEAKER"
        ),
        (
            "Mr WALSH: Thank you, Speaker.",
            "Mr WALSH"
        ),
        (
            "Ms D'AMBROSIO (Mill Park): Good morning.",
            "Ms D'AMBROSIO"
        ),
        (
            "Tim McCURDY (Ovens Valley) (10:15): My question is...",
            "Tim McCURDY"
        ),
        (
            "The DEPUTY SPEAKER (Mr Halse): Please proceed.",
            "The DEPUTY SPEAKER"
        ),
        (
            "Dr READ: I would like to...",
            "Dr READ"
        ),
    ]

    for input_text, expected_speaker in test_cases:
        extracted_speaker = matcher.find_speaker(input_text)
        assert extracted_speaker == expected_speaker, \
            f"Failed for input: '{input_text}'\nExpected: '{expected_speaker}'\nGot: '{extracted_speaker}'"

def test_no_speaker_found(matcher):
    test_cases = [
        "Regular text without speaker",
        "12:30 PM - Meeting started",
        "(Something in parentheses)",
    ]

    for input_text in test_cases:
        extracted_speaker = matcher.find_speaker(input_text)
        assert extracted_speaker is None, \
            f"Expected None for input '{input_text}' but got '{extracted_speaker}'"


def test_single_speaker_extraction(matcher):
    """Test that only one speaker is extracted from each input."""
    test_inputs = [
        "Mary-Anne THOMAS (Macedon) (09:39): First speaker",
        "The SPEAKER: First speaker. Ms D'AMBROSIO (Mill Park): Second speaker.",
        "Dr READ: First speaker. Tim McCURDY (Ovens Valley): Second speaker."
    ]

    for input_text in test_inputs:
        speaker = matcher.find_speaker(input_text)
        assert speaker is not None, "No speaker found"
