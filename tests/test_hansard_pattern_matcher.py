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
        "QUESTIONS WITHOUT NOTICE AND MINISTERS STATEMENTS",
    ]

    for input_text in test_cases:
        extracted_speaker = matcher.find_speaker(input_text)
        assert extracted_speaker is None, \
            f"Expected None for input '{input_text}' but got '{extracted_speaker}'"


def test_single_speaker_extraction(matcher):
    """Test that only one speaker is extracted from each input."""

    test_inputs = [
        "Mary-Anne THOMAS (Macedon) (09:39): First speaker",
        "The SPEAKER: First speaker. ",
        "Ms D'AMBROSIO (Mill Park): Second speaker.",
        "Dr READ: First speaker",
        "Tim McCURDY (Ovens Valley): Second speaker.",
       "Vicki WARD (Eltham - Minister for Prevention of Family Violence, Minister for Employment) (10:02): Congratulations",
        "Ros SPENCE (Kalkallo - Minister for Agriculture, Minister for Community Sport, Minister for Carers and Volunteers) (10:00): There",
        "Lily D'AMBROSIO (Mill Park - Minister for Climate Action, Minister for Energy and Resources, Minister for the State Electricity Commission) (09:57): I r",
        "Melissa HORNE (Williamstown - Minister for Casino, Gaming and Liquor Regulation, Minister for Local Government, Minister for Ports and Freight, Minister for Roads and Road Safety) (09:54): I w",
        "Anthony CARBINES (Ivanhoe - Minister for Police, Minister for Crime Prevention, Minister for Racing) (09:48): I am pleased to i",
        "Mary-Anne THOMAS (Macedon - Leader of the House, Minister for Health, Minister for Health Infrastructure, Minister for Ambulance Services) (09:39): I move:",
         "Tim McCURDY (Ovens Valley) (10:15): My question is...",
        "Mary-Anne THOMAS (Macedon) (09:39): First speaker",
          "Tim Richardson : asdfsadf",
        "Jade Benham : asfd",
        "Tim PALLAS (Werribee - Treasurer, Minister for Industrial Relations, Minister for Economic Growth) (14:40): asdf",
        "Jacinta Allan : I did not hear the question. I am happy to hear it again",
        "Gabrielle DE VIETRI (Richmond) (14:25):",
        "James Newbury : 118, under which I take personal offence.",
        "The ACTING SPEAKER (Paul Hamer) : What is your point of order?",
        "PaulineRICHARDS (Cranbourne) (10:14): asdf"
   ]

    for input_text in test_inputs:
        speaker = matcher.find_speaker(input_text)
        assert speaker is not None, f"No speaker found {input_text}"
