"""
Tests for pattern matching functionality.
"""
import pytest
from hansard.pattern_matching.speaker_matcher import HansardPatternMatcher
from hansard.pattern_matching.patterns import SpeakerPatterns
from hansard.pattern_matching.validators import ContextValidators


class TestHansardPatternMatcher:
    """Test speaker pattern matching."""
    
    def test_formal_speaker_patterns(self):
        """Test formal speaker patterns with titles."""
        matcher = HansardPatternMatcher()
        
        test_cases = [
            ("Hon. T. C. THEOPHANOUS (Minister for Energy Industries) - I wish to add my support", "Hon. T. C. THEOPHANOUS"),
            ("Mr LENDERS (Minister for Finance) - I move:", "Mr LENDERS"),
            ("Hon. ANDREA COOTE (Monash) - This morning, together with over 1000 Victorians", "Hon. ANDREA COOTE"),
            ("The PRESIDENT - I also wish to join the condolence motion", "The PRESIDENT"),
        ]
        
        for input_text, expected in test_cases:
            result = matcher.find_speaker(input_text)
            assert result == expected, f"Failed for: {input_text}"
    
    def test_exclusion_patterns(self):
        """Test that non-speakers are properly excluded."""
        matcher = HansardPatternMatcher()
        
        exclusion_cases = [
            "Committee - The Honourables W. R. Baxter, Andrew Brideson",
            "Motion agreed to in silence, honourable members showing unanimous",
            "QUESTIONS WITHOUT NOTICE",
            "ROYAL ASSENT",
            "Australian Broadcasting Corporation: Victorian sport",
        ]
        
        for test_case in exclusion_cases:
            result = matcher.find_speaker(test_case)
            assert result is None, f"Should not match: {test_case}"
    
    def test_speaker_name_cleaning(self):
        """Test speaker name cleaning functionality."""
        matcher = HansardPatternMatcher()
        
        # Test internal cleaning method
        test_cases = [
            ("Hon. John SMITH:", "Hon. John SMITH"),
            ("The Hon. Mary JONES - ", "Hon. Mary JONES"),
            ("Mr. Peter BROWN  ", "Mr. Peter BROWN"),
        ]
        
        for input_name, expected in test_cases:
            result = matcher._clean_speaker_name(input_name)
            assert result == expected


class TestSpeakerPatterns:
    """Test speaker pattern definitions."""
    
    def test_pattern_priority_ordering(self):
        """Test that patterns are ordered by priority."""
        patterns = SpeakerPatterns()
        sorted_templates = patterns.get_sorted_templates()
        
        # Check that priorities are in descending order
        priorities = [t.priority for t in sorted_templates]
        assert priorities == sorted(priorities, reverse=True)
    
    def test_exclusion_patterns_exist(self):
        """Test that exclusion patterns are defined."""
        patterns = SpeakerPatterns()
        exclusions = patterns.get_exclusion_patterns()
        
        assert len(exclusions) > 0
        assert any('Committee' in pattern for pattern in exclusions)
        assert any('QUESTIONS' in pattern for pattern in exclusions)


class TestContextValidators:
    """Test context validation functionality."""
    
    def test_speech_indicators_validation(self):
        """Test speech indicator validation."""
        validators = ContextValidators()
        
        # Lines with speech indicators should pass
        assert validators._validate_speech_indicators("Speaker: Hello", "Speaker", {})
        assert validators._validate_speech_indicators("Speaker - Hello", "Speaker", {})
        assert validators._validate_speech_indicators("Speaker — Hello", "Speaker", {})
        assert validators._validate_speech_indicators("Is this a question?", "Speaker", {})
        
        # Lines without indicators should fail
        assert not validators._validate_speech_indicators("Speaker", "Speaker", {})
    
    def test_reasonable_length_validation(self):
        """Test reasonable length validation."""
        validators = ContextValidators()
        
        # Normal length names should pass
        assert validators._validate_reasonable_length("", "Hon. John Smith", {})
        assert validators._validate_reasonable_length("", "Mr Peter Brown", {})
        
        # Too many parts should fail
        long_name = " ".join(["Part"] * 15)
        assert not validators._validate_reasonable_length("", long_name, {})
        
        # Empty should fail
        assert not validators._validate_reasonable_length("", "", {})
