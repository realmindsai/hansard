import re
from typing import Optional, List, Dict, Tuple
from dataclasses import dataclass

@dataclass
class SpeakerTemplate:
    """Template for matching different speaker formats"""
    name: str
    pattern: str
    extract_func: callable
    priority: int = 1  # Higher priority templates checked first

class ImprovedHansardPatternMatcher:
    def __init__(self):
        self.templates = self._build_templates()
        self.exclusion_patterns = self._build_exclusions()
        self.context_validators = self._build_context_validators()
        
        # Cache for performance
        self._compiled_templates = {}
        self._compiled_exclusions = {}
        
    def _build_templates(self) -> List[SpeakerTemplate]:
        """Build templates for different speaker formats found in parliamentary transcripts"""
        return [
            # Template 1: Hon./Mr/Ms/Dr NAME (ROLE/LOCATION) - SPEECH (with dash)
            SpeakerTemplate(
                name="formal_with_dash",
                pattern=r'^((?:Hon\.|Mr|Ms|Dr|Mrs|The Hon\.)\s+[A-Z][a-zA-Z\'\s\.-]+?(?:\s+[A-Z][a-zA-Z\'-]*)*)\s*(?:\([^)]+\))?\s*-\s+',
                extract_func=lambda m: m.group(1).strip(),
                priority=5
            ),
            
            # Template 2: Hon./Mr/Ms/Dr NAME (ROLE/LOCATION): SPEECH (with colon)
            SpeakerTemplate(
                name="formal_with_colon",
                pattern=r'^((?:Hon\.|Mr|Ms|Dr|Mrs|The Hon\.)\s+[A-Z][a-zA-Z\'\s\.-]+?(?:\s+[A-Z][a-zA-Z\'-]*)*)\s*(?:\([^)]+\))?\s*:\s*',
                extract_func=lambda m: m.group(1).strip(),
                priority=4
            ),
            
            # Template 3: The PRESIDENT/SPEAKER (with optional name):
            SpeakerTemplate(
                name="parliamentary_roles",
                pattern=r'^(The\s+(?:PRESIDENT|SPEAKER|ACTING\s+SPEAKER|CHAIR|DEPUTY\s+PRESIDENT)(?:\s*\([^)]+\))?)\s*[:-]',
                extract_func=lambda m: m.group(1).strip(),
                priority=4
            ),
            
            # Template 4: Names with multiple initials (Hon. P. R. HALL, Hon. D. McL. DAVIS)
            SpeakerTemplate(
                name="multiple_initials",
                pattern=r'^((?:Hon\.|Mr|Ms|Dr)\s+(?:[A-Z]\.\s*){1,3}[A-Z][a-zA-Z\'-]+)\s*(?:\([^)]+\))?\s*[:-]',
                extract_func=lambda m: m.group(1).strip(),
                priority=4
            ),
            
            # Template 5: Complex names with multiple parts (BILL FORWOOD, ANDREA COOTE)
            SpeakerTemplate(
                name="multi_part_names",
                pattern=r'^((?:Hon\.|Mr|Ms|Dr)\s+[A-Z][A-Z\s\'\-]{2,40}[A-Z])\s*(?:\([^)]+\))?\s*[:-]',
                extract_func=lambda m: m.group(1).strip(),
                priority=3
            ),
            
            # Template 6: FirstName LASTNAME format
            SpeakerTemplate(
                name="mixed_case_name",
                pattern=r'^([A-Z][a-z]+\s+[A-Z]{2,}[A-Za-z]*(?:\s+[A-Z][a-zA-Z\']*)*)\s*(?:\([^)]+\))?\s*[:-]',
                extract_func=lambda m: m.group(1).strip(),
                priority=2
            ),
            
            # Template 7: Motion movers with dash
            SpeakerTemplate(
                name="motion_mover_dash",
                pattern=r'^((?:Hon\.|Mr|Ms|Dr)\s+[A-Z][a-zA-Z\'\s\-]+?)\s*(?:\([^)]+\))?\s*-\s*(?:I\s+|The\s+|This\s+|We\s+)',
                extract_func=lambda m: m.group(1).strip(),
                priority=3
            ),
            
            # Template 8: Simple names with titles
            SpeakerTemplate(
                name="simple_titled",
                pattern=r'^((?:Hon\.|Mr|Ms|Dr)\s+[A-Z][a-zA-Z\'-]+)\s*(?:\([^)]+\))?\s*[:-]',
                extract_func=lambda m: m.group(1).strip(),
                priority=2
            ),
        ]
    
    def _build_exclusions(self) -> List[str]:
        """Patterns that should NOT be identified as speakers"""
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
            r'^\d{4}-\d{2}',  # Dates
            r'^[A-Z\s]+:\s*$',  # Section headers ending with colon only
        ]
    
    def _build_context_validators(self) -> List[callable]:
        """Functions to validate speaker candidates based on context"""
        return [
            self._validate_speech_indicators,
            self._validate_not_procedural,
            self._validate_reasonable_length,
            self._validate_not_pure_caps_section,
        ]
    
    def _get_compiled_pattern(self, pattern: str, cache_dict: dict) -> re.Pattern:
        """Get compiled regex pattern with caching"""
        if pattern not in cache_dict:
            cache_dict[pattern] = re.compile(pattern, re.IGNORECASE)
        return cache_dict[pattern]
    
    def _validate_speech_indicators(self, line: str, candidate: str, context: dict) -> bool:
        """Check if line has indicators of speech (colon, dash + speech)"""
        # Must have colon, dash, or other speech indicators
        if ':' in line:
            return True
        if ' - ' in line:  # Any dash is potentially valid
            return True
        if ' — ' in line:  # Em dash
            return True
        # Check for question format
        if line.strip().endswith('?'):
            return True
        return False
    
    def _validate_not_procedural(self, line: str, candidate: str, context: dict) -> bool:
        """Ensure it's not procedural text"""
        # Be more lenient - only exclude obvious procedural patterns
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
    
    def _validate_reasonable_length(self, line: str, candidate: str, context: dict) -> bool:
        """Speaker names should be reasonable length"""
        # Be more lenient with length requirements
        name_parts = candidate.split()
        # Allow 1-10 parts (Hon. + initials + names can be long)
        return 1 <= len(name_parts) <= 10
    
    def _validate_not_pure_caps_section(self, line: str, candidate: str, context: dict) -> bool:
        """Avoid section headers that are all caps"""
        # Be more permissive - only exclude obvious section headers
        if (len(line.strip()) < 30 and 
            line.strip().isupper() and 
            line.strip().endswith(':') and
            not any(role in candidate for role in ['PRESIDENT', 'SPEAKER', 'CHAIR', 'Hon.', 'Mr', 'Ms', 'Dr'])):
            return False
        return True
    
    def is_excluded(self, candidate: str, line: str) -> bool:
        """Check if candidate matches exclusion patterns"""
        for pattern in self.exclusion_patterns:
            compiled_pattern = self._get_compiled_pattern(pattern, self._compiled_exclusions)
            if compiled_pattern.search(candidate) or compiled_pattern.search(line):
                return True
        return False
    
    def validate_with_context(self, line: str, candidate: str, context: dict = None) -> bool:
        """Validate speaker candidate using context validators"""
        if context is None:
            context = {}
            
        # Run all context validators
        for validator in self.context_validators:
            if not validator(line, candidate, context):
                return False
        return True
    
    def clean_speaker_name(self, raw_speaker: str) -> str:
        """Clean and normalize speaker name"""
        # Remove common suffixes and clean up
        cleaned = raw_speaker.strip()
        
        # Remove trailing punctuation except periods in titles
        cleaned = re.sub(r'[:-]+$', '', cleaned)
        
        # Normalize spacing
        cleaned = re.sub(r'\s+', ' ', cleaned)
        
        # Handle "The Hon." vs "Hon."
        cleaned = re.sub(r'^The\s+Hon\.', 'Hon.', cleaned)
        
        # Clean up any trailing words that got captured
        # Remove common trailing words that shouldn't be part of the name
        trailing_patterns = [
            r'\s+(presented|presented petition|Minister for|Treasurer|Premier).*$',
            r'\s+(took the chair|wish to|want to|rise to).*$'
        ]
        
        for pattern in trailing_patterns:
            cleaned = re.sub(pattern, '', cleaned, flags=re.IGNORECASE)
        
        return cleaned.strip()
    
    def find_speaker(self, line: str, context: dict = None) -> Optional[str]:
        """
        Main method to find speaker in a line
        
        Args:
            line: Text line to analyze
            context: Optional context dict with prev_lines, next_lines, line_num, etc.
            
        Returns:
            Speaker name if found, None otherwise
        """
        if not line or not line.strip():
            return None
            
        line = line.strip()
        
        # Sort templates by priority (highest first)
        sorted_templates = sorted(self.templates, key=lambda t: t.priority, reverse=True)
        
        for template in sorted_templates:
            # Get compiled pattern
            if template.pattern not in self._compiled_templates:
                self._compiled_templates[template.pattern] = re.compile(template.pattern)
            
            pattern = self._compiled_templates[template.pattern]
            match = pattern.match(line)
            
            if match:
                candidate = template.extract_func(match)
                
                # Apply exclusion filters
                if self.is_excluded(candidate, line):
                    continue
                
                # Apply context validation
                if not self.validate_with_context(line, candidate, context):
                    continue
                
                # Clean and return the speaker name
                return self.clean_speaker_name(candidate)
        
        return None
    
    def analyze_line_debug(self, line: str, context: dict = None) -> Dict:
        """
        Debug method to see why a line did/didn't match
        
        Returns detailed analysis of the matching process
        """
        if not line or not line.strip():
            return {"result": None, "reason": "Empty line"}
        
        line = line.strip()
        debug_info = {
            "line": line,
            "templates_tried": [],
            "exclusions_triggered": [],
            "context_failures": [],
            "result": None
        }
        
        sorted_templates = sorted(self.templates, key=lambda t: t.priority, reverse=True)
        
        for template in sorted_templates:
            template_info = {"name": template.name, "matched": False, "candidate": None}
            
            if template.pattern not in self._compiled_templates:
                self._compiled_templates[template.pattern] = re.compile(template.pattern)
            
            pattern = self._compiled_templates[template.pattern]
            match = pattern.match(line)
            
            if match:
                candidate = template.extract_func(match)
                template_info["matched"] = True
                template_info["candidate"] = candidate
                
                # Check exclusions
                if self.is_excluded(candidate, line):
                    template_info["excluded"] = True
                    debug_info["exclusions_triggered"].append(template.name)
                    debug_info["templates_tried"].append(template_info)
                    continue
                
                # Check context validation
                if not self.validate_with_context(line, candidate, context):
                    template_info["context_failed"] = True
                    debug_info["context_failures"].append(template.name)
                    debug_info["templates_tried"].append(template_info)
                    continue
                
                # Success!
                cleaned = self.clean_speaker_name(candidate)
                template_info["final_result"] = cleaned
                debug_info["result"] = cleaned
                debug_info["templates_tried"].append(template_info)
                break
            
            debug_info["templates_tried"].append(template_info)
        
        return debug_info


# Backward compatibility - keep the old class name but use new implementation
class HansardPatternMatcher(ImprovedHansardPatternMatcher):
    """Backward compatibility wrapper"""
    pass


def test_improved_matcher():
    """Test the improved matcher with examples from the parliamentary transcript"""
    
    matcher = ImprovedHansardPatternMatcher()
    
    test_cases = [
        # Should MATCH - legitimate speakers from your examples
        "Hon. T. C. THEOPHANOUS (Minister for Energy Industries) - I wish to add my support",
        "Hon. ANDREA COOTE (Monash) - This morning, together with over 1000 Victorians",
        "Hon. D. McL. DAVIS (East Yarra) - It is a great pleasure to be associated",
        "Hon. BILL FORWOOD (Templestowe) - Dick Hamer made a difference.",
        "Mr GAVIN JENNINGS (Minister for Aged Care) - Today the Parliament of Victoria",
        "Hon. RICHARD DALLA-RIVA (East Yarra) - It is a great privilege to rise today",
        "Hon. M. R. THOMSON (Minister for Small Business) - I consider it an honour",
        "Hon. B. W. BISHOP (North Western) - It is with regret and sadness",
        "The PRESIDENT - I also wish to join the condolence motion",
        "Hon. PHILIP DAVIS (Gippsland) - Again it is with sadness that I join today",
        "Hon. W. R. BAXTER (North Eastern) - I am privileged on behalf of The Nationals",
        "Hon. P. R. HALL (Gippsland) - The Nationals readily join the government",
        "Hon. B. N. ATKINSON - The trust fund is unlikely to be an adequate amount",
        "Hon. A. P. Olexander - Why?",
        "Hon. KAYE DARVENIZA (Melbourne West) - I inform the house of how delighted",
        "Hon. DAVID KOCH (Western) - I bring to the attention of members",
        
        # Traditional formats that should still work
        "Mr LENDERS (Minister for Finance) - I move:",
        "The ACTING SPEAKER (Paul Hamer) : What is your point of order?",
        
        # Should NOT match - false positives to avoid  
        "Privileges Committee - The Honourables W. R. Baxter, Andrew Brideson",
        "Standing Orders Committee - The President, Ms Argondizzo",
        "Motion agreed to in silence, honourable members showing unanimous",
        "QUESTIONS WITHOUT NOTICE",
        "ROYAL ASSENT",
        "Laid on table by Clerk:",
        "CONDOLENCES",
        "Alert Digest No. 1 of 2004",
        
        # Edge case that was misclassified
        "Australian Broadcasting Corporation: Victorian sport",  # Should NOT match
    ]
    
    print("Testing Improved Speaker Matcher (Fixed Version)")
    print("=" * 55)
    
    matches = 0
    total_should_match = 18  # First 18 are legitimate speakers
    
    for i, test_line in enumerate(test_cases):
        result = matcher.find_speaker(test_line)
        should_match = i < total_should_match
        
        if should_match:
            status = "✓" if result else "✗ MISS"
            if result:
                matches += 1
        else:
            status = "✓" if not result else "✗ FALSE+"
            
        print(f"{i+1:2d}. {status} {result or 'NO MATCH'}")
        print(f"    Input: {test_line[:80]}{'...' if len(test_line) > 80 else ''}")
        print()
    
    print(f"\nSUMMARY: {matches}/{total_should_match} legitimate speakers matched ({matches/total_should_match*100:.1f}%)")


def test_specific_cases():
    """Original test cases to ensure backward compatibility"""
    test_inputs = [
        "Mary-Anne THOMAS (Macedon) (09:39): First speaker",
        "The SPEAKER: First speaker. ",
        "Ms D'AMBROSIO (Mill Park): Second speaker.",
        "Dr READ: First speaker",
        "Tim McCURDY (Ovens Valley): Second speaker.",
        "Hon. T. C. THEOPHANOUS (Minister for Energy Industries) - I wish to add",
        "Hon. D. McL. DAVIS (East Yarra) - It is a great pleasure",
        "Australian Broadcasting Corporation: Victorian sport",  # Should NOT match
    ]

    matcher = HansardPatternMatcher()
    print("Testing backward compatibility with original test cases:")
    print("=" * 60)
    
    matched_count = 0
    for i, test in enumerate(test_inputs, 1):
        speaker = matcher.find_speaker(test)
        if speaker:
            matched_count += 1
            print(f"{i:2d}. ✓ {speaker}")
        else:
            print(f"{i:2d}. ✗ NO MATCH")
        print(f"     {test[:70]}{'...' if len(test) > 70 else ''}")
        print()
    
    print(f"Matched {matched_count}/{len(test_inputs)} cases ({matched_count/len(test_inputs)*100:.1f}%)")


if __name__ == "__main__":
    print("RUNNING IMPROVED MATCHER TESTS")
    print("=" * 60)
    test_improved_matcher()
    
    print("\n\n" + "=" * 60)
    print("RUNNING BACKWARD COMPATIBILITY TESTS")
    print("=" * 60)
    test_specific_cases()
