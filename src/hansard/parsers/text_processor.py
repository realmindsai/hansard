"""
Text processing utilities for hansard documents.
"""
import json
from pathlib import Path
from typing import Dict, List, Any, Iterator
from ..core.exceptions import ParsingError


class TextProcessor:
    """Processes text content from hansard JSON files."""
    
    def __init__(self):
        self.current_file = None
        self.current_data = None
    
    def load_file(self, file_path: str) -> None:
        """Load and parse a JSON file."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                self.current_data = json.load(f)
            self.current_file = Path(file_path).name
        except (json.JSONDecodeError, FileNotFoundError, IOError) as e:
            raise ParsingError(f"Failed to load file {file_path}: {e}")
    
    def get_texts(self) -> Iterator[Dict[str, Any]]:
        """Get iterator over text objects from loaded file."""
        if not self.current_data:
            raise ParsingError("No file loaded")
        
        texts = self.current_data.get('texts', [])
        if not texts:
            raise ParsingError("No texts found in file")
        
        for text_obj in texts:
            yield text_obj
    
    def get_text_count(self) -> int:
        """Get total number of texts in loaded file."""
        if not self.current_data:
            return 0
        return len(self.current_data.get('texts', []))
    
    def get_filename(self) -> str:
        """Get current filename."""
        if not self.current_file:
            raise ParsingError("No file loaded")
        return self.current_file
    
    def validate_text_object(self, text_obj: Dict[str, Any]) -> bool:
        """Validate that text object has required fields."""
        required_fields = ['text', 'label', 'prov']
        
        for field in required_fields:
            if field not in text_obj:
                return False
        
        # Validate prov structure
        if not isinstance(text_obj['prov'], list) or not text_obj['prov']:
            return False
        
        if 'page_no' not in text_obj['prov'][0]:
            return False
        
        return True
    
    def extract_text_info(self, text_obj: Dict[str, Any]) -> Dict[str, Any]:
        """Extract relevant information from text object."""
        if not self.validate_text_object(text_obj):
            raise ParsingError("Invalid text object structure")
        
        return {
            'text': text_obj['text'],
            'label': text_obj['label'],
            'page_no': text_obj['prov'][0]['page_no'],
            'bbox': text_obj['prov'][0].get('bbox', {}),
        }
    
    def is_page_footer_by_position(self, text_obj: Dict[str, Any], threshold: int = 734) -> bool:
        """Check if text is likely a page footer based on vertical position."""
        try:
            bbox = text_obj['prov'][0].get('bbox', {})
            top_position = bbox.get('t', 0)
            return top_position >= threshold
        except (KeyError, IndexError, TypeError):
            return False
