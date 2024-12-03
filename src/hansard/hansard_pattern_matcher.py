import re

class HansardPatternMatcher:
    def __init__(self):
        # Base patterns
        # Basic building blocks
        self.honorifics = r'(?:Mr|Mrs|Ms|Dr)'
        self.time_stamp = r'\(\d{1,2}:\d{2}\)'
        self.electorate = r'\([A-Za-z\s-]+\)'  # Added hyphen for electorate names
        self.role = r'\([A-Za-z\s,\-]+\)'  # Pattern for ministerial roles
        # Simple name patterns 
        self.first_name = r'[A-Z][a-zA-Z\-]+'  # Modified to handle Mary-Anne
        self.last_name_caps = r'[A-Z]+(?:\'[A-Z]+)?'  # Handles D'AMBROSIO
        self.last_name_normal = r'[A-Z][a-z]+(?:\'[A-Z][a-z]+)?'  # Handles D'Ambrosio
        # Line endings - combine alternatives into one pattern
        self.speech_end = r'(?::\s*I move:|[:—-])\s*(?P<speech>.*)'
        # Compile all regex patterns
        self.compile_patterns()

    def compile_patterns(self):
        """Compile all regex patterns"""
        # The Speaker/President patterns
        self.speaker_role = re.compile(
            r'^(?P<speaker>The\s+(?:DEPUTY\s+|ACTING\s+)?(?:SPEAKER|PRESIDENT|CHAIR))'
            r'(?:\s*\([^)]+\))*\s*' + self.speech_end
        )
        # Regular name patterns
        self.speaker_name = re.compile(
            r'^(?P<speaker>' + self.honorifics + r'\s+[A-Z][A-Za-z\-]+)'
            r'(?:\s*\([^)]+\))*\s*' + self.speech_end
        )
        # Complex name with role pattern
        self.speaker_name_with_roles = re.compile(
            r'^(?P<speaker>' + self.first_name + r'(?:\-' + self.first_name + r')?\s+' + self.last_name_caps + ')'
            r'(?:\s*' + self.electorate + r')?'
            r'(?:\s*\-\s*' + self.role + r')*'
            r'(?:\s*' + self.time_stamp + r')?\s*' + self.speech_end
        )
        # Mixed case patterns (Tim McCURDY, Dennis WOLLERSHEIM) 
        self.speaker_name_informal = re.compile(
            r'^(?P<speaker>' + self.first_name + r'\s+' + self.last_name_caps + ')'
            r'(?:\s*' + self.electorate + r')?'
            r'(?:\s*' + self.time_stamp + r')?\s*' + self.speech_end
        )
        self.speaker_apostrophe = re.compile(
            r'^(?P<speaker>' + self.first_name + r'\s+D\'[A-Z]+)'
            r'(?:\s*\([^)]+\))*\s*' + self.speech_end
        )

    def find_speaker(self, text):
        """Find the speaker in the text"""
        match = None
        for pattern in [self.speaker_role, 
                        self.speaker_name, 
                        self.speaker_name_informal, 
                        self.speaker_apostrophe]:
            match = pattern.match(text)
            if match:
                return match.group('speaker')
        return None