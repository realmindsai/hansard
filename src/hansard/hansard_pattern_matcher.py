from dataclasses import dataclass
from typing import Optional, List, Pattern
import re

@dataclass
class NameComponents:
    """Data class to store name pattern components"""
    first_name: str
    last_name: str
    honorific: Optional[str] = None
    electorate: Optional[str] = None
    roles: Optional[List[str]] = None
    timestamp: Optional[str] = None

class PatternBuilder:
    """Builder class for creating regex patterns"""
    
    # Basic building blocks
    HONORIFICS = r'(?:Mr|Mrs|Ms|Dr)'
    TIME_STAMP = r'\(\d{1,2}:\d{2}\)'
    ELECTORATE = r'\([A-Za-z\s\-\']+\)'
    
    # Name components
    FIRST_NAME = r'[A-Z][a-zA-Z]+(?:-[A-Z][a-zA-Z]+)*'  # Handles "Mary-Anne"
    LAST_NAME_CAPS = r'[A-Z]+(?:\'[A-Z]+)?'  # Handles "D'AMBROSIO"
    LAST_NAME_MIXED = r'(?:[A-Z][a-z]*)?[A-Z]+'  # Handles "McCURDY"
    LAST_NAME_NORMAL = r'[A-Z][a-zA-Z]+(?:\'[A-Za-z]+)?'  # Normal case
    
    # Role patterns
    MINISTERIAL_ROLES = (
        r'\([A-Za-z\s\-]+\s*-\s*'  # Electorate with dash
        r'(?:(?:Minister|Leader|Treasurer)\s+(?:for|of)\s+(?:the\s+)?[A-Za-z,\s&]+?'  # First role
        r'(?:,\s*(?:Minister|Leader|Treasurer)\s+(?:for|of)\s+(?:the\s+)?[A-Za-z,\s&]+?)*)'  # Additional roles
        r'\)'
    )
    
    # Speech ending variations
    SPEECH_END = r'(?::\s*(?:I move:)?|[:：—-])\s*(?P<speech>.*)?'

    @classmethod
    def build_name_pattern(cls, components: List[str], optional_components: List[str] = None) -> str:
        """Build a regex pattern from required and optional components"""
        pattern = '^(?P<speaker>' + '\\s+'.join(components) + ')'
        
        if optional_components:
            for component in optional_components:
                pattern += f'(?:\\s*{component})?'
                
        pattern += '\\s*' + cls.SPEECH_END
        return pattern

class SpeakerPatternMatcher:
    """Class to handle different types of speaker patterns"""
    
    def __init__(self, name: str, pattern: str):
        self.name = name
        self.pattern = re.compile(pattern)
        
    def match(self, text: str) -> Optional[str]:
        """Try to match the pattern against the text"""
        match = self.pattern.match(text)
        return match.group('speaker') if match else None

class HansardPatternMatcher:
    """Main class for matching speaker patterns in Hansard text"""
    
    def __init__(self):
        self.patterns = self._initialize_patterns()

    def _initialize_patterns(self) -> List[SpeakerPatternMatcher]:
        """Initialize all speaker patterns"""
        pb = PatternBuilder
        
        patterns = [
            # No-space pattern (highest priority)
            SpeakerPatternMatcher(
                "no_space_name",
                pb.build_name_pattern(
                    [r'[A-Z][a-z]+[A-Z]+'],
                    [pb.ELECTORATE, pb.TIME_STAMP]
                )
            ),
            
            # Mixed case with roles
            SpeakerPatternMatcher(
                "mixed_case_roles",
                pb.build_name_pattern(
                    [
                        f'(?:{pb.FIRST_NAME}(?:-{pb.FIRST_NAME})?)',
                        f'(?:{pb.LAST_NAME_MIXED}|{pb.LAST_NAME_CAPS})'
                    ],
                    [pb.MINISTERIAL_ROLES, pb.TIME_STAMP]
                )
            ),
            
            # Mixed case with simple electorate
            SpeakerPatternMatcher(
                "mixed_case_electorate",
                pb.build_name_pattern(
                    [
                        f'(?:{pb.FIRST_NAME}(?:-{pb.FIRST_NAME})?)',
                        f'(?:{pb.LAST_NAME_MIXED}|{pb.LAST_NAME_CAPS})'
                    ],
                    [pb.ELECTORATE, pb.TIME_STAMP]
                )
            ),
            
            # Speaker patterns
            SpeakerPatternMatcher(
                "acting_speaker",
                pb.build_name_pattern(
                    ['The\\s+(?:DEPUTY\\s+|ACTING\\s+)?(?:SPEAKER|PRESIDENT|CHAIR)'],
                    [r'\([A-Za-z\s\-]+\)']
                )
            ),
            
            # Simple name patterns
            SpeakerPatternMatcher(
                "simple_name_mixed",
                pb.build_name_pattern(
                    [pb.FIRST_NAME, f'(?:{pb.LAST_NAME_MIXED}|{pb.LAST_NAME_CAPS})']
                )
            ),
            
            # Simple name with normal case
            SpeakerPatternMatcher(
                "simple_name_normal",
                pb.build_name_pattern(
                    [pb.FIRST_NAME, pb.LAST_NAME_NORMAL]
                )
            ),
            
            # Multiple caps words (e.g., "DE VIETRI")
            SpeakerPatternMatcher(
                "multi_caps_name",
                pb.build_name_pattern(
                    [pb.FIRST_NAME, r'(?:[A-Z]+\s*)+'],
                    [pb.ELECTORATE, pb.TIME_STAMP]
                )
            )
        ]
        
        return patterns

    def find_speaker(self, text: str) -> Optional[str]:
        """Find the speaker in the text using all available patterns"""
        for pattern in self.patterns:
            if speaker := pattern.match(text):
                return speaker.strip()
        return None

    def get_pattern_matches(self, text: str) -> List[tuple[str, str]]:
        """Get all pattern matches with their pattern names"""
        matches = []
        for pattern in self.patterns:
            if speaker := pattern.match(text):
                matches.append((pattern.name, speaker.strip()))
        return matches

def test_specific_cases():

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
    
    matcher = HansardPatternMatcher()
    for test in test_inputs:
        print(f"\nInput: {test}")
        speaker = matcher.find_speaker(test)
        if speaker:
            print(f"✓ Found speaker: {speaker}")
            matches = matcher.get_pattern_matches(test)
            for pattern_name, _ in matches:
                print(f"  Matched by: {pattern_name}")
        else:
            print("✗ No speaker found")
            
            
if __name__ == "__main__":
    test_specific_cases()
            