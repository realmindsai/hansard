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
    ELECTORATE = r'\([A-Za-z\s-]+\)'
    # Updated role pattern to handle multiple roles and longer descriptions
    ROLE = r'\([A-Za-z\s,\-]+(,\s*[A-Za-z\s\-]+)*\)'
    
    # Updated name components
    FIRST_NAME = r'[A-Z][a-zA-Z]+(?:-[A-Z][a-zA-Z]+)*'  # Handles Mary-Anne
    LAST_NAME_CAPS = r'[A-Z]+(?:\'[A-Z]+)?'
    LAST_NAME_NORMAL = r'[A-Z][a-z]+(?:\'[A-Z][a-z]+)?'
    
    # Updated speech ending to handle more variations
    SPEECH_END = r'(?::\s*I move:|[:—-])\s*(?P<speech>.*)'

    @classmethod
    def build_name_pattern(cls, components: List[str], optional_components: List[str] = None) -> str:
        """Build a regex pattern from required and optional components"""
        pattern = '^(?P<speaker>' + '\\s+'.join(components) + ')'
        
        if optional_components:
            for component in optional_components:
                pattern += f'(?:\\s*{component})?'
                
        pattern += '\\s*' + cls.SPEECH_END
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
            # Complex name with multiple roles and timestamps
            SpeakerPatternMatcher(
                "speaker_name_with_roles",
                pb.build_name_pattern(
                    [
                        f'{pb.FIRST_NAME}',  # Handles Mary-Anne
                        pb.LAST_NAME_CAPS
                    ],
                    [
                        # Updated to handle multiple roles with commas
                        r'\([A-Za-z\s\-]+((?:\s*,\s*[A-Za-z\s\-&]+)*)\)',
                        pb.TIME_STAMP
                    ]
                )
            ),
            
            # The Speaker/President pattern
            SpeakerPatternMatcher(
                "speaker_role",
                pb.build_name_pattern(
                    ['The\\s+(?:DEPUTY\\s+|ACTING\\s+)?(?:SPEAKER|PRESIDENT|CHAIR)'],
                    [r'\([^)]+\)']
                )
            ),
            
            # Regular name with honorific
            SpeakerPatternMatcher(
                "speaker_name",
                pb.build_name_pattern(
                    [pb.HONORIFICS, r'[A-Z][A-Za-z\-]+'],
                    [r'\([^)]+\)']
                )
            ),
            
            # Mixed case informal name
            SpeakerPatternMatcher(
                "speaker_name_informal",
                pb.build_name_pattern(
                    [pb.FIRST_NAME, pb.LAST_NAME_CAPS],
                    [pb.ELECTORATE, pb.TIME_STAMP]
                )
            ),
            
            # Name with apostrophe
            SpeakerPatternMatcher(
                "speaker_apostrophe",
                pb.build_name_pattern(
                    [pb.FIRST_NAME, r'D\'[A-Z]+'],
                    [r'\([^)]+\)']
                )
            )
        ]
        
        return patterns

    def find_speaker(self, text: str) -> Optional[str]:
        """Find the speaker in the text using all available patterns"""
        for pattern in self.patterns:
            if speaker := pattern.match(text):
                return speaker
        return None

    def get_pattern_matches(self, text: str) -> List[tuple[str, str]]:
        """Get all pattern matches with their pattern names"""
        matches = []
        for pattern in self.patterns:
            if speaker := pattern.match(text):
                matches.append((pattern.name, speaker))
        return matches