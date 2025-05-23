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
            "Jacinta ALLAN (Bendigo East - Premier) (14:30): I am pleased to update the house on the progress of several key government initiatives.",
            "Jacinta ALLAN"
        ),
        (
            "Georgie CROZIER (Southern Metropolitan - Leader of the Opposition in the Legislative Council, Shadow Minister for Health) (15:05): My question is to the minister representing the Attorney-General.",
            "Georgie CROZIER"
        )
    ]

    for input_text, expected_speaker in test_cases:
        extracted_speaker = matcher.find_speaker(input_text)
        assert extracted_speaker == expected_speaker, \
            f"Failed for input: '{input_text}'\nExpected: '{expected_speaker}'\nGot: '{extracted_speaker}'"


def test_speaker_role_with_name_pattern(matcher):
    test_cases = [
        ("The SPEAKER (Mr. Smith): Motion moved.", "The SPEAKER (Mr. Smith)"),
        ("The DEPUTY SPEAKER (Ms Jones): Question time.", "The DEPUTY SPEAKER (Ms Jones)"),
        ("The ACTING SPEAKER (Dr Brown): Debate ongoing.", "The ACTING SPEAKER (Dr Brown)"),
        ("The PRESIDENT (John Doe): Address.", "The PRESIDENT (John Doe)"),
        ("The CHAIR (Jane Roe): Meeting adjourned.", "The CHAIR (Jane Roe)")
    ]
    for input_text, expected_speaker in test_cases:
        # We need to access the specific pattern.
        # This test will check if find_speaker can pick it up, assuming pattern ordering is appropriate.
        # A more direct test would be to call the pattern's match method itself,
        # but that requires refactoring HansardPatternMatcher to expose named patterns.
        # For now, we test if find_speaker can resolve it.
        extracted_speaker = matcher.find_speaker(input_text)
        assert extracted_speaker == expected_speaker,             f"Pattern 'speaker_role_with_name' failed for input: '{input_text}'\nExpected: '{expected_speaker}'\nGot: '{extracted_speaker}'"

def test_speaker_role_pattern(matcher):
    test_cases = [
        ("The SPEAKER: Order!", "The SPEAKER"),
        ("The DEPUTY SPEAKER: Please proceed.", "The DEPUTY SPEAKER"),
        ("The ACTING PRESIDENT: We will now vote.", "The ACTING PRESIDENT"),
        ("The CHAIR: The ayes have it.", "The CHAIR")
    ]
    for input_text, expected_speaker in test_cases:
        extracted_speaker = matcher.find_speaker(input_text)
        assert extracted_speaker == expected_speaker,             f"Pattern 'speaker_role' failed for input: '{input_text}'\nExpected: '{expected_speaker}'\nGot: '{extracted_speaker}'"

def test_speaker_multi_caps_pattern(matcher):
    test_cases = [
        ("Gabrielle DE VIETRI: My question is...", "Gabrielle DE VIETRI"),
        ("David VAN DER KAMP (Location) (10:00): Statement.", "David VAN DER KAMP"),
        # This case also tests that the first name is non-greedy if a similar pattern follows
        ("Jean PIERRE DU BOIS: Some speech here. Not Jean PIERRE DU PONT.", "Jean PIERRE DU BOIS")
    ]
    for input_text, expected_speaker in test_cases:
        extracted_speaker = matcher.find_speaker(input_text)
        assert extracted_speaker == expected_speaker,             f"Pattern 'speaker_multi_caps' failed for input: '{input_text}'\nExpected: '{expected_speaker}'\nGot: '{extracted_speaker}'"

def test_speaker_mixed_case_pattern(matcher):
    test_cases = [
        ("Tim McCURDY (Ovens Valley) (10:15): My question is...", "Tim McCURDY"),
        ("Sarah LeSTRANGE: A point of order.", "Sarah LeSTRANGE"),
        ("John MacDONALD (Region) (11:20): I rise to speak.", "John MacDONALD")
    ]
    for input_text, expected_speaker in test_cases:
        extracted_speaker = matcher.find_speaker(input_text)
        assert extracted_speaker == expected_speaker,             f"Pattern 'speaker_mixed_case' failed for input: '{input_text}'\nExpected: '{expected_speaker}'\nGot: '{extracted_speaker}'"

def test_speaker_normal_name_pattern(matcher):
    test_cases = [
        ("Jacinta Allan: Good morning.", "Jacinta Allan"),
        ("John Smith (Electorate): I have a question.", "John Smith"), #This might be matched by mixed_case too, but good to have
        ("Mary-Anne Jones (Region) (12:00): Thank you.", "Mary-Anne Jones")
    ]
    for input_text, expected_speaker in test_cases:
        extracted_speaker = matcher.find_speaker(input_text)
        assert extracted_speaker == expected_speaker,             f"Pattern 'speaker_normal_name' failed for input: '{input_text}'\nExpected: '{expected_speaker}'\nGot: '{extracted_speaker}'"

def test_speaker_no_space_pattern(matcher):
    test_cases = [
        ("PaulineRICHARDS: The bill is read.", "PaulineRICHARDS"),
        ("JohnDOE (Somewhere) (09:00): Another example.", "JohnDOE")
    ]
    for input_text, expected_speaker in test_cases:
        extracted_speaker = matcher.find_speaker(input_text)
        assert extracted_speaker == expected_speaker,             f"Pattern 'speaker_no_space' failed for input: '{input_text}'\nExpected: '{expected_speaker}'\nGot: '{extracted_speaker}'"

def test_speaker_honorific_pattern(matcher):
    test_cases = [
        ("Mr WALSH: Thank you, Speaker.", "Mr WALSH"),
        ("Ms D'AMBROSIO (Mill Park): Good morning.", "Ms D'AMBROSIO"),
        ("Dr READ: I would like to...", "Dr READ"),
        ("Mrs Smith (Location) (01:23): A statement.", "Mrs Smith")
    ]
    for input_text, expected_speaker in test_cases:
        extracted_speaker = matcher.find_speaker(input_text)
        assert extracted_speaker == expected_speaker,             f"Pattern 'speaker_honorific' failed for input: '{input_text}'\nExpected: '{expected_speaker}'\nGot: '{extracted_speaker}'"


def test_complex_and_edge_cases(matcher):
    test_cases = [
        # No speech content
        ("Mr Smith:", "Mr Smith"),
        ("Ms Jones (Electorate):", "Ms Jones"),
        ("Dr Brown (Region) (10:00):", "Dr Brown"),
        ("The SPEAKER:", "The SPEAKER"),
        ("Mary-Anne THOMAS (Macedon - Leader of the House):", "Mary-Anne THOMAS"),

        # Unusual punctuation/spacing
        ("Mr   Smith  :", "Mr   Smith"), # Multiple spaces before colon
        ("Ms.Jones (Electorate) :", "Ms.Jones"), # Period in honorific, space before colon
        ("Dr Brown(Region)(10:00) :  ", "Dr Brown"), # No space after name/electorate/time, multiple spaces after colon

        # Things that look like speakers but are not (testing negative predictive value)
        # These should ideally *not* match, or match specific parts if that's the defined behavior.
        # For now, we assume find_speaker should return None if it's not a clear speaker line.
        # This part of the test might need refinement based on how strictly "speaker line" is defined.
        ("Report by The Speaker's Committee on Finance (11:30): The report is tabled.", None), # "The Speaker's Committee" is not a speaker
        ("The agenda item is Hon. Mr Smith's bill.", None), # Name is part of a possessive phrase
        ("Discussion about Dr. Emily Carter and Mr. John Read.", None), # Names within a sentence, not as speakers
        ("Meeting with THE HONOURABLE MEMBER FOR SOMEWHERE.", None), # All caps, but not a typical speaker intro
        ("Contact: Mr. Example at example@example.com", None) # Part of contact information
    ]
    for input_text, expected_speaker in test_cases:
        extracted_speaker = matcher.find_speaker(input_text)
        assert extracted_speaker == expected_speaker,             f"Complex/edge case failed for input: '{input_text}'\nExpected: '{expected_speaker}'\nGot: '{extracted_speaker}'"


def test_find_first_speaker_among_multiple(matcher):
    """Test that only one speaker is extracted from each input."""
    test_cases = [
        ("Mary-Anne THOMAS (Macedon) (09:39): First speaker", "Mary-Anne THOMAS"),
        ("The SPEAKER: First speaker. Ms D'AMBROSIO (Mill Park): Second speaker.", "The SPEAKER"),
        ("Dr READ: First speaker. Tim McCURDY (Ovens Valley) (10:15): Second speaker.", "Dr READ"),
        ("Mr JONES (Somewhere): Speech. Mrs SMITH (Elsewhere) (11:00): More speech.", "Mr JONES")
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
