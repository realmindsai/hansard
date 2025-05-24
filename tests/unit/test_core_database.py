"""
Tests for core database functionality.
"""
import pytest
import tempfile
import sqlite3
from pathlib import Path
from hansard.core.database import DatabaseManager
from hansard.core.exceptions import DatabaseError


class TestDatabaseManager:
    """Test database manager functionality."""
    
    def test_database_creation(self):
        """Test database and table creation."""
        with tempfile.NamedTemporaryFile(suffix='.db', delete=False) as tmp:
            db_path = tmp.name
        
        try:
            db = DatabaseManager(db_path)
            
            # Check that tables exist
            conn = db.get_connection()
            cursor = conn.cursor()
            
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = [row[0] for row in cursor.fetchall()]
            
            assert 'texts' in tables
            assert 'processed_files' in tables
            assert 'llm_decisions' in tables
            
            conn.close()
        finally:
            Path(db_path).unlink(missing_ok=True)
    
    def test_is_file_processed(self):
        """Test file processing check."""
        with tempfile.NamedTemporaryFile(suffix='.db', delete=False) as tmp:
            db_path = tmp.name
        
        try:
            db = DatabaseManager(db_path)
            
            # Initially no files processed
            assert not db.is_file_processed('test.json')
            
            # Add a processed file
            conn = db.get_connection()
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO processed_files (filename, record_count) VALUES (?, ?)",
                ('test.json', 100)
            )
            conn.commit()
            conn.close()
            
            # Now should be processed
            assert db.is_file_processed('test.json')
            
        finally:
            Path(db_path).unlink(missing_ok=True)
    
    def test_get_processed_files(self):
        """Test getting list of processed files."""
        with tempfile.NamedTemporaryFile(suffix='.db', delete=False) as tmp:
            db_path = tmp.name
        
        try:
            db = DatabaseManager(db_path)
            
            # Add some processed files
            conn = db.get_connection()
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO processed_files (filename, record_count, processing_time) VALUES (?, ?, ?)",
                ('file1.json', 100, 5.5)
            )
            cursor.execute(
                "INSERT INTO processed_files (filename, record_count, processing_time) VALUES (?, ?, ?)",
                ('file2.json', 200, 10.2)
            )
            conn.commit()
            conn.close()
            
            files = db.get_processed_files()
            assert len(files) == 2
            
            filenames = [f[0] for f in files]
            assert 'file1.json' in filenames
            assert 'file2.json' in filenames
            
        finally:
            Path(db_path).unlink(missing_ok=True)
    
    def test_database_error_handling(self):
        """Test database error handling."""
        # Test with invalid path
        with pytest.raises(DatabaseError):
            db = DatabaseManager('/invalid/path/test.db')
            db.get_connection()
