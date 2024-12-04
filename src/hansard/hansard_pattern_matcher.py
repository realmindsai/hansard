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
    ELECTORATE = r'\([A-Za-z\s\-]+\)'
    ROLE = r'\([A-Za-z\s,\-]+(,\s*[A-Za-z\s\-]+)*\)'
    
    # Name components with updated patterns
    FIRST_NAME = r'[A-Z][a-zA-Z]+(?:-[A-Z][a-zA-Z]+)*'  # Handles "Mary-Anne"
    LAST_NAME_CAPS = r'[A-Z]+(?:\'[A-Z]+)?'  # Full caps
    LAST_NAME_NORMAL = r'[A-Z][a-z]+(?:\'[A-Z][a-z]+)?'  # Normal case
    LAST_NAME_MIXED = r'(?:[A-Z][a-z]*)?[A-Z]+'  # Mixed case like "McCURDY"
    MULTI_CAPS = r'(?:[A-Z][A-Z]+\s*)+' # Multiple caps words like "DE VIETRI"
    
    # Speaker role components
    SPEAKER_PREFIXES = r'(?:ACTING\s+|DEPUTY\s+)?'
    SPEAKER_ROLES = r'(?:SPEAKER|PRESIDENT|CHAIR)'
    
    # Speech ending variations
    SPEECH_END = r'\s*(?::\s*(?:I move:)?|[：:—-])\s*(?P<speech>.*)?'

    @classmethod
    def build_name_pattern(cls, components: List[str], optional_components: List[str] = None) -> str:
        """Build a regex pattern from required and optional components"""
        pattern = '^(?P<speaker>' + '\\s+'.join(components) + ')'
        
        if optional_components:
            for component in optional_components:
                pattern += f'(?:\\s*{component})?'
                
        pattern += cls.SPEECH_END
        return pattern

    @classmethod
    def build_role_list_pattern(cls) -> str:
        """Build a pattern that matches a list of roles"""
        return r'\s*(?:-\s*' + cls.ROLE + r')*'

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
            # Speaker pattern with name in parentheses
            SpeakerPatternMatcher(
                "speaker_role_with_name",
                pb.build_name_pattern(
                    ['The\\s+' + pb.SPEAKER_PREFIXES + pb.SPEAKER_ROLES],
                    [r'\([A-Za-z\s\-]+\)']
                )
            ),
            
            # Basic Speaker/President pattern
            SpeakerPatternMatcher(
                "speaker_role",
                pb.build_name_pattern(
                    ['The\\s+' + pb.SPEAKER_PREFIXES + pb.SPEAKER_ROLES]
                )
            ),

            # Multi-word capitals name (e.g., "DE VIETRI")
            SpeakerPatternMatcher(
                "speaker_multi_caps",
                pb.build_name_pattern(
                    [pb.FIRST_NAME, pb.MULTI_CAPS],
                    [pb.ELECTORATE, pb.TIME_STAMP]
                )
            ),
            
            # Mixed case surname with components
            SpeakerPatternMatcher(
                "speaker_mixed_case",
                pb.build_name_pattern(
                    [pb.FIRST_NAME, pb.LAST_NAME_MIXED],
                    [pb.ELECTORATE, pb.TIME_STAMP]
                )
            ),

            # Regular two-part name (e.g., "Jacinta Allan")
            SpeakerPatternMatcher(
                "speaker_normal_name",
                pb.build_name_pattern(
                    [pb.FIRST_NAME, pb.LAST_NAME_NORMAL]
                )
            ),

            # No-space name (e.g., "PaulineRICHARDS")
            SpeakerPatternMatcher(
                "speaker_no_space",
                pb.build_name_pattern(
                    [r'[A-Z][a-z]+[A-Z]+']
                )
            ),
            
            # Honorific name pattern
            SpeakerPatternMatcher(
                "speaker_honorific",
                pb.build_name_pattern(
                    [pb.HONORIFICS, r'[A-Z][A-Za-z\-]+'],
                    [r'\([^)]+\)']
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

# Test function
def test_matcher():
    test_cases = [
        "Mary-Anne THOMAS (Macedon - Leader of the House, Minister for Health, Minister for Health Infrastructure, Minister for Ambulance Services) (09:39): I move:",
        "Jacinta Allan : asdf",
        "The SPEAKER : asdf",
        "Gabrielle DE VIETRI : asdf",
        "Gabrielle DE VIETRI (Richmond) (14:25): asdf",
        "James Newbury : asdf",
        "The ACTING SPEAKER (Paul Hamer) : asdf",
        "Tim McCURDY (Ovens Valley) (10:18): asdfs",
        "PaulineRICHARDS: asdf"
    ]
    
    matcher = HansardPatternMatcher()
    print("\nTesting all patterns:")
    print("-" * 50)
    
    for test in test_cases:
        
        print(f"\nInput: {test}")
        matches = matcher.get_pattern_matches(test)
        if matches:
            for pattern_name, speaker in matches:
                print(f"✓ Matched by {pattern_name}: {speaker}")
        else:
            print("✗ No match found")

if __name__ == "__main__":
    test_matcher()