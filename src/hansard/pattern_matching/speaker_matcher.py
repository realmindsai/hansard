"""
Speaker pattern matching for hansard processing.
"""
import re
from typing import Optional, Dict
from .patterns import SpeakerPatterns
from .validators import ContextValidators


class HansardPatternMatcher:
    """Pattern matcher for identifying speakers in parliamentary text."""
    
    def __init__(self):
        self.patterns = SpeakerPatterns()
        self.validators = ContextValidators()
        self._compiled_cache = {}
    
    def find_speaker(self, line: str, context: Optional[Dict] = None) -> Optional[str]:
        """
        Find speaker in a line of text.
        
        Args:
            line: Text line to analyze
            context: Optional context dict
            
        Returns:
            Speaker name if found, None otherwise
        """
        if not line or not line.strip():
            return None
        
        line = line.strip()
        
        # Try each template in priority order
        for template in self.patterns.get_sorted_templates():
            pattern = self._get_compiled_pattern(template.pattern)
            match = pattern.match(line)
            
            if match:
                candidate = template.extract_func(match)
                
                # Apply validation filters
                if self._is_excluded(candidate, line):
                    continue
                
                if not self.validators.validate_with_context(line, candidate, context):
                    continue
                
                return self._clean_speaker_name(candidate)
        
        return None
    
    def _get_compiled_pattern(self, pattern: str) -> re.Pattern:
        """Get compiled regex pattern with caching."""
        if pattern not in self._compiled_cache:
            self._compiled_cache[pattern] = re.compile(pattern)
        return self._compiled_cache[pattern]
    
    def _is_excluded(self, candidate: str, line: str) -> bool:
        """Check if candidate matches exclusion patterns."""
        for pattern in self.patterns.get_exclusion_patterns():
            compiled_pattern = self._get_compiled_pattern(pattern)
            if compiled_pattern.search(candidate) or compiled_pattern.search(line):
                return True
        return False
    
    def _clean_speaker_name(self, raw_speaker: str) -> str:
        """Clean and normalize speaker name."""
        cleaned = raw_speaker.strip()
        cleaned = re.sub(r'[:-]+$', '', cleaned)
        cleaned = re.sub(r'\s+', ' ', cleaned)
        cleaned = re.sub(r'^The\s+Hon\.', 'Hon.', cleaned)
        
        # Remove trailing procedural words
        trailing_patterns = [
            r'\s+(presented|presented petition|Minister for|Treasurer|Premier).*$',
            r'\s+(took the chair|wish to|want to|rise to).*$'
        ]
        
        for pattern in trailing_patterns:
            cleaned = re.sub(pattern, '', cleaned, flags=re.IGNORECASE)
        
        return cleaned.strip()


# Backward compatibility
class ImprovedHansardPatternMatcher(HansardPatternMatcher):
    """Backward compatibility wrapper."""
    pass
