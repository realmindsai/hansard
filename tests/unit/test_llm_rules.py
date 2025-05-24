"""
Tests for LLM rule-based decision engine.
"""
import pytest
from hansard.llm.rules import RuleEngine
from hansard.llm.prompts import PromptTemplates


class TestRuleEngine:
    """Test rule-based classification."""
    
    def test_false_patterns(self):
        """Test patterns that should classify as NOT speech."""
        engine = RuleEngine()
        
        false_cases = [
            ("Motion agreed to.", None),
            ("QUESTIONS WITHOUT NOTICE", None),
            ("Part 1", None),
            ("Ayes, 25", None),
            ("The House", "Previous sentence."),  # No continuation
        ]
        
        for text, last_text in false_cases:
            result = engine.classify(text, last_text)
            assert result is not None, f"Should have rule for: {text}"
            is_speech, reason = result
            assert not is_speech, f"Should be False for: {text}"
            assert "NO" in reason
    
    def test_true_patterns(self):
        """Test patterns that should classify as speech."""
        engine = RuleEngine()
        
        true_cases = [
            ("continue this", "Previous sentence and"),  # Continuation
            ("A member interjected.", None),  # Interjection
            ("second part", "First part with"),  # Grammatical continuation
            ("Motion agreed to.", "That we should do this"),  # Motion outcome
        ]
        
        for text, last_text in true_cases:
            result = engine.classify(text, last_text)
            assert result is not None, f"Should have rule for: {text}"
            is_speech, reason = result
            assert is_speech, f"Should be True for: {text}"
            assert "YES" in reason
    
    def test_ambiguous_cases(self):
        """Test cases that should be ambiguous (no rule applies)."""
        engine = RuleEngine()
        
        ambiguous_cases = [
            ("Some random text", "Previous text"),
            ("Normal sentence", "Another sentence"),
        ]
        
        for text, last_text in ambiguous_cases:
            result = engine.classify(text, last_text)
            # Should return None for ambiguous cases
            assert result is None, f"Should be ambiguous for: {text}"


class TestPromptTemplates:
    """Test LLM prompt templates."""
    
    def test_speech_continuation_prompt(self):
        """Test speech continuation prompt creation."""
        last_text = "Previous sentence"
        current_text = "Current sentence"
        
        prompt = PromptTemplates.speech_continuation_prompt(last_text, current_text)
        
        assert last_text in prompt
        assert current_text in prompt
        assert "YES or NO only" in prompt
    
    def test_response_validation(self):
        """Test response validation."""
        # Valid responses
        assert PromptTemplates.validate_response("YES")
        assert PromptTemplates.validate_response("NO")
        assert PromptTemplates.validate_response("YES (Rule-based)")
        assert PromptTemplates.validate_response("NO - this is header")
        
        # Invalid responses
        assert not PromptTemplates.validate_response("MAYBE")
        assert not PromptTemplates.validate_response("UNCLEAR")
        assert not PromptTemplates.validate_response("")
    
    def test_decision_extraction(self):
        """Test decision extraction from responses."""
        # YES cases
        assert PromptTemplates.extract_decision("YES")
        assert PromptTemplates.extract_decision("YES (Rule-based)")
        assert PromptTemplates.extract_decision("yes, this is speech")
        
        # NO cases
        assert not PromptTemplates.extract_decision("NO")
        assert not PromptTemplates.extract_decision("NO (Rule-based)")
        assert not PromptTemplates.extract_decision("no, this is header")
