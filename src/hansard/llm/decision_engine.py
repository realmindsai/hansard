"""
Hybrid decision engine combining rules and LLM for text classification.
"""
import time
from typing import Optional, Tuple
import llm
from .rules import RuleEngine
from .prompts import PromptTemplates
from ..core.exceptions import LLMError
from ..utils.statistics import ProcessingStats


class DecisionEngine:
    """Hybrid rule-based and LLM decision engine."""
    
    def __init__(self, use_hybrid: bool = True, model_name: str = "qwen3:14b"):
        self.use_hybrid = use_hybrid
        self.rule_engine = RuleEngine() if use_hybrid else None
        self.model = self._initialize_model(model_name)
        self.stats = ProcessingStats()
    
    def _initialize_model(self, model_name: str):
        """Initialize the LLM model."""
        try:
            return llm.get_model(model_name)
        except Exception as e:
            models = llm.get_models()

            for model in models:
                print(f"{model.model_id}")
                if hasattr(model, 'aliases') and model.aliases:
                    print(f"  Aliases: {', '.join(model.aliases)}")
            raise LLMError(f"Failed to initialize LLM model {model_name}: {e}")
    
    def is_likely_speech(self, last_text: Optional[str], current_text: str) -> bool:
        """
        Determine if text is likely speech using hybrid approach.
        
        Returns:
            True if text is speech, False if header/procedural
        """
        start_time = time.time()
        
        # Try rule-based classification first if hybrid mode
        if self.use_hybrid and self.rule_engine:
            rule_result = self.rule_engine.classify(current_text, last_text)
            if rule_result is not None:
                is_speech, reason = rule_result
                processing_time = time.time() - start_time
                self.stats.add_rule_decision(is_speech)
                self._log_decision(last_text, current_text, reason, is_speech, True, processing_time)
                return is_speech
        
        # Fall back to LLM for ambiguous cases
        return self._llm_classify(last_text, current_text, start_time)
    
    def _llm_classify(self, last_text: Optional[str], current_text: str, start_time: float) -> bool:
        """Use LLM to classify text."""
        try:
            prompt = PromptTemplates.speech_continuation_prompt(last_text or "", current_text)
            response = self.model.prompt(prompt)
            response_text = response.text().strip()
            
            if not PromptTemplates.validate_response(response_text):
                raise LLMError(f"Invalid LLM response format: {response_text}")
            
            is_speech = PromptTemplates.extract_decision(response_text)
            processing_time = time.time() - start_time
            
            self.stats.add_llm_decision(is_speech)
            self._log_decision(last_text, current_text, response_text, is_speech, False, processing_time)
            
            return is_speech
            
        except Exception as e:
            raise LLMError(f"LLM classification failed: {e}")
    
    def _log_decision(self, last_text: Optional[str], current_text: str, 
                     response: str, is_speech: bool, rule_based: bool, processing_time: float) -> None:
        """Log decision for debugging and analysis."""
        if is_speech:
            print(f"--------------------------\n{response}:{last_text}\n{current_text}")
