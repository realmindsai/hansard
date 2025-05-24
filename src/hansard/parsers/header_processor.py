"""
Header processing for hansard documents.
"""
import re
from datetime import datetime
from typing import Optional, List


class HeaderProcessor:
    """Processes and tracks running headers in hansard documents."""
    
    def __init__(self):
        self.reset()
    
    def reset(self) -> None:
        """Reset all running header state."""
        self.running_section_header = ""
        self.running_page_header_list = []
        self.running_date = None
        self.running_external_page = None
        self.non_header_count = 0
        self.last_was_header = False
    
    def process_header_text(self, text: str) -> None:
        """Process text that should be treated as a header."""
        text = text.strip()
        
        # Try parsing as date
        if self._try_parse_date(text):
            return
        
        # Handle page numbers
        if text.isdigit():
            self.running_external_page = int(text)
            return
        
        # Handle page headers
        if self.non_header_count >= 2:
            self.running_page_header_list = []
        
        if text not in self.running_page_header_list:
            self.running_page_header_list.append(text)
    
    def _try_parse_date(self, text: str) -> bool:
        """Try to parse text as a date and store if successful."""
        # Simple date format
        try:
            datetime.strptime(text, '%d %B %Y')
            self.running_date = text
            return True
        except ValueError:
            pass
        
        # Extended date format
        match = re.match(r'\w+ (\d{1,2} \w+ \d{4})', text)
        if match:
            date_str = match.group(1)
            try:
                datetime.strptime(date_str, '%d %B %Y')
                self.running_date = date_str
                return True
            except ValueError:
                pass
        
        return False
    
    def update_counts(self, is_header: bool) -> None:
        """Update header counting state."""
        if is_header:
            self.non_header_count = 0
            self.last_was_header = True
        else:
            self.non_header_count += 1
            self.last_was_header = False
    
    def get_page_headers_text(self) -> Optional[str]:
        """Get combined page headers as text."""
        if not self.running_page_header_list:
            return None
        return "\n".join(self.running_page_header_list)
    
    def should_treat_as_header(self, text: str) -> bool:
        """Determine if text should be treated as a header based on context."""
        return (
            self.last_was_header and
            text.upper() == text and
            len(text.strip()) > 0
        )
