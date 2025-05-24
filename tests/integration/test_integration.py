"""
Integration tests for full parsing workflow.
"""
import pytest
import tempfile
import json
from pathlib import Path
from hansard.core.config import Config
from hansard.parsers.base_parser import HansardParser


class TestFullParsing:
    """Test complete parsing workflow."""
    
    @pytest.fixture
    def sample_hansard_data(self):
        """Create sample hansard JSON data."""
        return {
            "texts": [
                {
                    "text": "Hon. JOHN SMITH (Minister) - I rise to speak on this matter.",
                    "label": "text",
                    "prov": [{"page_no": 1, "bbox": {"t": 100}}]
                },
                {
                    "text": "This is an important issue that affects all Victorians.",
                    "label": "text", 
                    "prov": [{"page_no": 1, "bbox": {"t": 150}}]
                },
                {
                    "text": "QUESTIONS WITHOUT NOTICE",
                    "label": "section_header",
                    "prov": [{"page_no": 2, "bbox": {"t": 200}}]
                },
                {
                    "text": "Hon. MARY JONES (Opposition) - Can the minister explain?",
                    "label": "text",
                    "prov": [{"page_no": 2, "bbox": {"t": 250}}]
                }
            ]
        }
    
    @pytest.fixture
    def temp_files(self, sample_hansard_data):
        """Create temporary files for testing."""
        # Create temp database
        db_file = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        db_path = db_file.name
        db_file.close()
        
        # Create temp JSON file
        json_file = tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False)
        json.dump(sample_hansard_data, json_file)
        json_path = json_file.name
        json_file.close()
        
        yield db_path, json_path
        
        # Cleanup
        Path(db_path).unlink(missing_ok=True)
        Path(json_path).unlink(missing_ok=True)
    
    def test_full_parsing_workflow(self, temp_files):
        """Test complete parsing from JSON to database."""
        db_path, json_path = temp_files
        
        # Create config and parser
        config = Config(db_path=db_path, use_hybrid=True)
        parser = HansardParser(config)
        
        # Parse the file
        success, record_count = parser.parse_file(json_path)
        
        assert success
        assert record_count > 0
        
        # Check that data was stored
        conn = parser.db.get_connection()
        cursor = conn.cursor()
        
        # Check texts table
        cursor.execute("SELECT COUNT(*) FROM texts")
        text_count = cursor.fetchone()[0]
        assert text_count == record_count
        
        # Check that speakers were identified
        cursor.execute("SELECT current_speaker FROM texts WHERE current_speaker IS NOT NULL")
        speakers = cursor.fetchall()
        assert len(speakers) > 0
        
        # Should have found speakers
        speaker_names = [s[0] for s in speakers]
        assert any("JOHN SMITH" in name for name in speaker_names)
        assert any("MARY JONES" in name for name in speaker_names)
        
        # Check processed files tracking
        cursor.execute("SELECT filename FROM processed_files")
        processed = cursor.fetchall()
        assert len(processed) == 1
        
        conn.close()
    
    def test_reprocessing_prevention(self, temp_files):
        """Test that files aren't reprocessed unless forced."""
        db_path, json_path = temp_files
        
        config = Config(db_path=db_path, force_reprocess=False)
        parser = HansardParser(config)
        
        # First processing
        success1, count1 = parser.parse_file(json_path)
        assert success1
        assert count1 > 0
        
        # Second processing without force should skip
        success2, count2 = parser.parse_file(json_path)
        assert success2  # Should succeed but skip
        assert count2 == 0  # No new records
        
        # Third processing with force should reprocess
        config.force_reprocess = True
        parser = HansardParser(config)  # New parser with force config
        success3, count3 = parser.parse_file(json_path, force=True)
        assert success3
        assert count3 > 0  # Should process records again
    
    def test_error_handling(self):
        """Test error handling for invalid files."""
        with tempfile.NamedTemporaryFile(suffix='.db', delete=False) as db_file:
            db_path = db_file.name
        
        try:
            config = Config(db_path=db_path)
            parser = HansardParser(config)
            
            # Test with non-existent file
            success, count = parser.parse_file('/nonexistent/file.json')
            assert not success
            assert count == 0
            
        finally:
            Path(db_path).unlink(missing_ok=True)
