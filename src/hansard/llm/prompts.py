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
    def validate_response(response: str) -> bool:
        """Validate LLM response format."""
        response_clean = response.strip().upper()
        return "YES" in response_clean or "NO" in response_clean
    
    @staticmethod
    def extract_decision(response: str) -> bool:
        """Extract boolean decision from LLM response."""
        return "YES" in response.strip().upper()
