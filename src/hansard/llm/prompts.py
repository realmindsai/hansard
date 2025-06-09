"""
LLM prompt templates for hansard processing.
"""


class PromptTemplates:
    """Templates for LLM prompts."""
    
    @staticmethod
    def speech_continuation_prompt(last_text: str, current_text: str) -> str:
        """Create prompt for determining if text is speech continuation."""
        return f"""You are an expert in English parliamentary proceedings, and English grammar in general.
             The following are 2 pieces of text, from parliamentary proceedings.  
            Your job is to determine if the potential sentence continuation
            is a logical continuation of the sentence of the text, or if it is in fact a section header.  
            It is likely a section header if the previous sentence finishes, 
            and there is no grammatical sense having the potential sentence continuation appended to it.
            <text>
            {last_text}
            </text>
             <potential_sentence_continuation>
            {current_text}
            </potential_sentence_continuation>
            Is the potential_sentence_continuation a continuation of the sentence in the previous text? Answer with YES or NO only: 
            {current_text}"""
    
    @staticmethod
    def _clean_response(response: str) -> str:
        """Clean LLM response by removing thinking tags and extracting answer."""
        # Remove <think>...</think> blocks
        import re
        
        # Remove thinking blocks
        cleaned = re.sub(r'<think>.*?</think>', '', response, flags=re.DOTALL)
        
        # Remove any remaining XML-like tags
        cleaned = re.sub(r'<[^>]+>', '', cleaned)
        
        # Clean up whitespace
        cleaned = cleaned.strip()
        
        return cleaned.upper()
    
    @staticmethod
    def validate_response(response: str) -> bool:
        """Validate LLM response format."""
        # Clean up response before validation
        cleaned_response = PromptTemplates._clean_response(response)
        return "YES" in cleaned_response or "NO" in cleaned_response
    
    @staticmethod
    def extract_decision(response: str) -> bool:
        """Extract boolean decision from LLM response."""
        # Clean up response by removing thinking tags and extracting actual answer
        cleaned_response = PromptTemplates._clean_response(response)
        return "YES" in cleaned_response.strip().upper()
