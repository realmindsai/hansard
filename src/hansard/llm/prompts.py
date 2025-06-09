"""
LLM prompt templates for hansard processing.
"""


class PromptTemplates:
    """Templates for LLM prompts."""
    
    @staticmethod
    def speech_continuation_prompt(last_text: str, current_text: str) -> str:
        """Create prompt for determining if text is speech continuation."""
        return f"""You are an expert in English parliamentary proceedings (handard), and English grammar in general.
             The following are 2 pieces of hansard text, one from the of the previous page, another from the top of the next page
            Your job is to determine if the text from the top of the next page is a section header, ie, does it signal the end of the speech on the previous page?
            It is likely a section header if the previous sentence finishes, and there is no grammatical or logical sense having the next page text appended to it, as part of the flow of a hansard speech.
            It is unlikely to be a section header if there a logical or grammatical continuation with the text from the previous page
            <previous_page_text>
            {last_text}
            </previous_page_text>
             <next_page_text>
            {current_text}
            </next_page_text>
            Is the next_page_text a break from the sentence in the previous_page_text ie, it it likely the start of a new section? Answer with YES or NO only: 
            """
    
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
