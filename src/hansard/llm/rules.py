"""
Rule-based decision engine for hansard text classification.
"""
import re
from typing import Optional, Tuple


class RuleEngine:
    """Rule-based classification for speech vs header text."""
    
    def __init__(self):
        self.false_patterns = self._build_false_patterns()
        self.true_patterns = self._build_true_patterns()
    
    def _build_false_patterns(self) -> list:
        """Patterns that indicate text is NOT speech (header/procedural)."""
        return [
            # Procedural phrases
            lambda text, _: text.strip() in [
                "Motion agreed to.", "Leave refused.", "Debate adjourned.", 
                "Question agreed to.", "Debate resumed.", "Bills", "Royal assent"
            ],
            
            # Titles and headings
            lambda text, last: (
                text.strip().startswith("The ") and 
                len(text.strip().split()) <= 4 and 
                not (last and last.strip().endswith((":", "-", "–", ",")))
            ),
            
            # All uppercase headers
            lambda text, _: (
                text.strip() == text.strip().upper() and 
                len(text.strip()) > 5 and 
                len(text.strip().split()) > 1
            ),
            
            # Short disconnected text
            lambda text, _: (
                len(text.strip().split()) <= 2 and 
                not text.strip().lower().startswith(("and", "or", "but", "so", "as", "if", "the", "a", "an"))
            ),
            
            # Specific patterns
            lambda text, _: text.strip().startswith(("Part ", "Chapter ", "Division ")),
            
            # Vote counts
            lambda text, _: bool(re.match(r"^(Ayes|Noes),? \d+$", text.strip())),
        ]
    
    def _build_true_patterns(self) -> list:
        """Patterns that indicate text IS speech."""
        return [
            # Sentence continuations
            lambda text, last: last and last.strip().endswith(("and", "or", "the", "a", "an", "-", "–", ",", ":")),
            
            # Interjections
            lambda text, _: text.strip() in [
                "A member interjected.", "An honourable member interjected.", 
                "Members interjected.", "Honourable members interjected."
            ],
            
            # Quoted continuations
            lambda text, last: (
                last and last.count('"') % 2 == 1 and '"' in text
            ),
            
            # List continuations
            lambda text, last: (
                last and last.strip().endswith(("-", "–", ";", ":")) and 
                not text.strip().startswith(("The", "Mr", "Mrs", "Dr", "Hon"))
            ),
            
            # Grammatical continuations
            lambda text, last: (
                last and last.strip().endswith(("of", "by", "with", "for", "from", "to", "in", "on", "at")) and 
                len(text.strip().split()) > 1
            ),
            
            # Motion outcomes
            lambda text, last: (
                last and last.strip().startswith("That ") and 
                text.strip() in ["Motion agreed to.", "Motion agreed to and debate adjourned."]
            ),
        ]
    
    def classify(self, text: str, last_text: Optional[str] = None) -> Optional[Tuple[bool, str]]:
        """
        Classify text using rules.
        
        Returns:
            Tuple of (is_speech, reason) if rule applies, None if ambiguous
        """
        text_norm = text.strip() if text else ""
        last_norm = last_text.strip() if last_text else ""
        
        # Check false patterns (NOT speech)
        for i, pattern in enumerate(self.false_patterns):
            if pattern(text_norm, last_norm):
                return False, f"NO (Rule {i+1})"
        
        # Check true patterns (IS speech)
        for i, pattern in enumerate(self.true_patterns):
            if pattern(text_norm, last_norm):
                return True, f"YES (Rule {i+1})"
        
        # No rule applies - ambiguous case
        return None
