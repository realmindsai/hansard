"""
Speaker pattern definitions for hansard processing.
"""
from dataclasses import dataclass
from typing import List, Callable


@dataclass
class SpeakerTemplate:
    """Template for matching different speaker formats."""
    name: str
    pattern: str
    extract_func: Callable
    priority: int = 1


class SpeakerPatterns:
    """Container for speaker matching patterns."""
    
    def __init__(self):
        self.templates = self._build_templates()
        self.exclusions = self._build_exclusions()
    
    def _build_templates(self) -> List[SpeakerTemplate]:
        """Build templates for different speaker formats."""
        return [
            SpeakerTemplate(
                name="formal_with_dash",
                pattern=r'^((?:Hon\.|Mr|Ms|Dr|Mrs|The Hon\.)\s+[A-Z][a-zA-Z\'\s\.-]+?(?:\s+[A-Z][a-zA-Z\'-]*)*)\s*(?:\([^)]+\))?\s*-\s+',
                extract_func=lambda m: m.group(1).strip(),
                priority=5
            ),
            
            SpeakerTemplate(
                name="formal_with_colon",
                pattern=r'^((?:Hon\.|Mr|Ms|Dr|Mrs|The Hon\.)\s+[A-Z][a-zA-Z\'\s\.-]+?(?:\s+[A-Z][a-zA-Z\'-]*)*)\s*(?:\([^)]+\))?\s*:\s*',
                extract_func=lambda m: m.group(1).strip(),
                priority=4
            ),
            
            SpeakerTemplate(
                name="parliamentary_roles",
                pattern=r'^(The\s+(?:PRESIDENT|SPEAKER|ACTING\s+SPEAKER|CHAIR|DEPUTY\s+PRESIDENT)(?:\s*\([^)]+\))?)\s*[:-]',
                extract_func=lambda m: m.group(1).strip(),
                priority=4
            ),
            
            SpeakerTemplate(
                name="multiple_initials",
                pattern=r'^((?:Hon\.|Mr|Ms|Dr)\s+(?:[A-Z]\.\s*){1,3}[A-Z][a-zA-Z\'-]+)\s*(?:\([^)]+\))?\s*[:-]',
                extract_func=lambda m: m.group(1).strip(),
                priority=4
            ),
            
            SpeakerTemplate(
                name="multi_part_names",
                pattern=r'^((?:Hon\.|Mr|Ms|Dr)\s+[A-Z][A-Z\s\'\-]{2,40}[A-Z])\s*(?:\([^)]+\))?\s*[:-]',
                extract_func=lambda m: m.group(1).strip(),
                priority=3
            ),
            
            SpeakerTemplate(
                name="mixed_case_name",
                pattern=r'^([A-Z][a-z]+\s+[A-Z]{2,}[A-Za-z]*(?:\s+[A-Z][a-zA-Z\']*)*)\s*(?:\([^)]+\))?\s*[:-]',
                extract_func=lambda m: m.group(1).strip(),
                priority=2
            ),
            
            SpeakerTemplate(
                name="motion_mover_dash",
                pattern=r'^((?:Hon\.|Mr|Ms|Dr)\s+[A-Z][a-zA-Z\'\s\-]+?)\s*(?:\([^)]+\))?\s*-\s*(?:I\s+|The\s+|This\s+|We\s+)',
                extract_func=lambda m: m.group(1).strip(),
                priority=3
            ),
            
            SpeakerTemplate(
                name="simple_titled",
                pattern=r'^((?:Hon\.|Mr|Ms|Dr)\s+[A-Z][a-zA-Z\'-]+)\s*(?:\([^)]+\))?\s*[:-]',
                extract_func=lambda m: m.group(1).strip(),
                priority=2
            ),
        ]
    
    def _build_exclusions(self) -> List[str]:
        """Patterns that should NOT be identified as speakers."""
        return [
            r'Committee\s*$',
            r'COMMITTEE\s*$', 
            r'^Motion\s+agreed',
            r'^Laid\s+on\s+table',
            r'^\d+\.',
            r'^QUESTIONS?\s+',
            r'^PETITIONS?\s*$',
            r'^PAPERS\s*$',
            r'^ADJOURNMENT\s*$',
            r'^ROYAL\s+ASSENT',
            r'^CONDOLENCES\s*$',
            r'^BUSINESS\s+OF\s+THE\s+HOUSE',
            r'^MEMBERS?\s+STATEMENTS?',
            r'^DISTINGUISHED\s+VISITOR',
            r'Debate\s+(?:interrupted|resumed)',
            r'Motion\s+agreed\s+to',
            r'House\s+adjourned',
            r'^Alert\s+Digest',
            r'^Report\s*,?\s*\d',
            r'^\d{4}-\d{2}',
            r'^[A-Z\s]+:\s*$',
        ]
    
    def get_sorted_templates(self) -> List[SpeakerTemplate]:
        """Get templates sorted by priority (highest first)."""
        return sorted(self.templates, key=lambda t: t.priority, reverse=True)
    
    def get_exclusion_patterns(self) -> List[str]:
        """Get exclusion patterns."""
        return self.exclusions
