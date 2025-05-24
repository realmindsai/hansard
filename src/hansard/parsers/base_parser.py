"""
Main parser class orchestrating hansard document processing.
"""
import time
from typing import Tuple, Optional
from pathlib import Path
from tqdm import tqdm

from ..core.database import DatabaseManager
from ..core.config import Config
from ..pattern_matching.speaker_matcher import HansardPatternMatcher
from ..llm.decision_engine import DecisionEngine
from ..storage.text_store import TextStore
from ..storage.decision_store import DecisionStore
from ..storage.file_tracker import FileTracker
from ..parsers.text_processor import TextProcessor
from ..parsers.header_processor import HeaderProcessor
from ..utils.statistics import ProcessingStats
from ..core.exceptions import ParsingError


class HansardParser:
    """Main parser for hansard documents."""
    
    def __init__(self, config: Config):
        self.config = config
        self.db = DatabaseManager(config.db_path)
        self.pattern_matcher = HansardPatternMatcher()
        self.decision_engine = DecisionEngine(config.use_hybrid, config.llm_model)
        self.text_processor = TextProcessor()
        self.header_processor = HeaderProcessor()
        self.stats = ProcessingStats()
        
        # Initialize storage handlers
        self._init_storage()
        
        # State for current parsing session
        self.current_speaker = None
        self.last_text = None
    
    def _init_storage(self):
        """Initialize storage handlers with database connection."""
        conn = self.db.get_connection()
        self.text_store = TextStore(conn)
        self.decision_store = DecisionStore(conn)
        self.file_tracker = FileTracker(conn)
    
    def parse_file(self, file_path: str, force: bool = None) -> Tuple[bool, int]:
        """
        Parse a single hansard file.
        
        Returns:
            Tuple of (success, record_count)
        """
        if force is None:
            force = self.config.force_reprocess
        
        filename = Path(file_path).name
        
        # Check if already processed
        if not force and self.file_tracker.is_file_processed(filename):
            print(f"Skipping {filename} (already processed)")
            return True, 0
        
        # Reset state for new file
        self._reset_file_state()
        
        try:
            # Load and validate file
            self.text_processor.load_file(file_path)
            total_texts = self.text_processor.get_text_count()
            
            start_time = time.time()
            record_count = 0
            
            # Process each text in the file
            for sequence_id, text_obj in enumerate(
                tqdm(self.text_processor.get_texts(), total=total_texts, desc=f"Processing {filename}"), 
                1
            ):
                if self._process_text_object(text_obj, filename, sequence_id):
                    record_count += 1
                    self.stats.add_record()
            
            # Record processing completion
            processing_time = time.time() - start_time
            self.file_tracker.mark_file_processed(filename, record_count, processing_time)
            self.stats.add_file(processing_time)
            
            # Report file statistics
            self.stats.report_file_stats(filename, record_count, processing_time)
            
            return True, record_count
            
        except Exception as e:
            print(f"Error processing {file_path}: {str(e)}")
            return False, 0
    
    def _reset_file_state(self):
        """Reset state for processing a new file."""
        self.header_processor.reset()
        self.current_speaker = None
        self.last_text = None
        self.stats.reset()
    
    def _process_text_object(self, text_obj: dict, filename: str, sequence_id: int) -> bool:
        """Process a single text object. Returns True if stored as text record."""
        # Extract and validate text information
        text_info = self.text_processor.extract_text_info(text_obj)
        text = text_info['text']
        label = text_info['label']
        
        # Check for speaker
        speaker = self.pattern_matcher.find_speaker(text)
        if speaker:
            self.current_speaker = speaker
            self.header_processor.update_counts(False)
            self.last_text = text
            self._store_text_record(text_info, filename, sequence_id)
            return True
        
        # Handle section headers with decision logic
        if label == "section_header":
            if self._is_section_header(text):
                self.current_speaker = None
                self.header_processor.update_counts(False)
                self._store_text_record(text_info, filename, sequence_id)
                return True
        
        # Handle page headers/footers
        elif label in ["page_header", "page_footer"]:
            self.header_processor.process_header_text(text)
            self.header_processor.update_counts(True)
            return False
        
        # Handle other text based on context
        else:
            if self.header_processor.should_treat_as_header(text):
                self.header_processor.process_header_text(text)
                self.header_processor.update_counts(True)
                return False
            else:
                # Standard text
                self.header_processor.update_counts(False)
                self.last_text = text
                self._store_text_record(text_info, filename, sequence_id)
                return True
    
    def _is_section_header(self, text: str) -> bool:
        """Determine if section header text should be stored."""
        if text == text.upper():
            return True
        
        # Use decision engine for ambiguous cases
        return not self.decision_engine.is_likely_speech(self.last_text, text)
    
    def _store_text_record(self, text_info: dict, filename: str, sequence_id: int):
        """Store text record with current header context."""
        headers = {
            'section_header': self.header_processor.running_section_header,
            'page_header': self.header_processor.get_page_headers_text(),
            'date': self.header_processor.running_date,
            'external_page': self.header_processor.running_external_page,
            'current_speaker': self.current_speaker
        }
        
        self.text_store.store_text_record(text_info, filename, sequence_id, headers)
