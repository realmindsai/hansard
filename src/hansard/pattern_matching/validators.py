"""
Context validators for hansard pattern matching.
"""
import re
from typing import Optional, Dict


class ContextValidators:
    """Validators for speaker pattern matching context."""
    
    def __init__(self):
        self.validators = [
            self._validate_speech_indicators,
            self._validate_not_procedural,
            self._validate_reasonable_length,
            self._validate_not_pure_caps_section,
        ]
    
    def validate_with_context(self, line: str, candidate: str, 
                            context: Optional[Dict] = None) -> bool:
        """Validate speaker candidate using all context validators."""
        if context is None:
            context = {}
        
        for validator in self.validators:
            if not validator(line, candidate, context):
                return False
        return True
    
    def _validate_speech_indicators(self, line: str, candidate: str, context: Dict) -> bool:
        """Check if line has indicators of speech."""
        return any([
            ':' in line,
            ' - ' in line,
            ' — ' in line,
            line.strip().endswith('?'),
        ])
    
    def _validate_not_procedural(self, line: str, candidate: str, context: Dict) -> bool:
        """Ensure it's not procedural text."""
        procedural_patterns = [
            r'^Motion\s+agreed\s+to',
            r'^Laid\s+on\s+table',
            r'^Ordered\s+to\s+be\s+printed',
            r'^Read\s+first\s+time',
            r'^Received\s+from\s+Assembly'
        ]
        
        for pattern in procedural_patterns:
            if re.match(pattern, line, re.IGNORECASE):
                return False
        return True
    
    def _validate_reasonable_length(self, line: str, candidate: str, context: Dict) -> bool:
        """Speaker names should be reasonable length."""
        name_parts = candidate.split()
        return 1 <= len(name_parts) <= 10
    
    def _validate_not_pure_caps_section(self, line: str, candidate: str, context: Dict) -> bool:
        """Avoid section headers that are all caps."""
        if (len(line.strip()) < 30 and 
            line.strip().isupper() and 
            line.strip().endswith(':') and
            not any(role in candidate for role in ['PRESIDENT', 'SPEAKER', 'CHAIR', 'Hon.', 'Mr', 'Ms', 'Dr'])):
            return False
        return True
