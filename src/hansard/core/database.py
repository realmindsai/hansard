"""
Database operations for hansard processing.
"""
import sqlite3
from typing import Optional, List, Tuple
from .exceptions import DatabaseError


class DatabaseManager:
    """Manages database operations for hansard processing."""
    
    def __init__(self, db_path: str):
        self.db_path = db_path
        self.setup_database()
    
    def setup_database(self) -> None:
        """Create database tables and indexes."""
        try:
            with sqlite3.connect(self.db_path) as conn:
                c = conn.cursor()
                
                # Main texts table
                c.execute('''CREATE TABLE IF NOT EXISTS texts
                            (id INTEGER PRIMARY KEY,
                             text TEXT,
                             current_speaker TEXT,
                             page_header TEXT,
                             date TEXT,
                             filename TEXT,
                             label TEXT,
                             page_no INTEGER,
                             sequence_id INTEGER,
                             section_header TEXT,
                             external_page INTEGER)''')
                
                # Processed files tracking
                c.execute('''CREATE TABLE IF NOT EXISTS processed_files
                            (id INTEGER PRIMARY KEY,
                             filename TEXT UNIQUE,
                             processed_date DATETIME DEFAULT CURRENT_TIMESTAMP,
                             record_count INTEGER,
                             processing_time REAL)''')
                
                # LLM decisions tracking
                c.execute('''CREATE TABLE IF NOT EXISTS llm_decisions
                            (id INTEGER PRIMARY KEY,
                             last_text TEXT,
                             current_text TEXT,
                             prompt TEXT,
                             response TEXT,
                             is_speech BOOLEAN,
                             rule_based BOOLEAN DEFAULT 0,
                             processing_time REAL,
                             timestamp DATETIME DEFAULT CURRENT_TIMESTAMP)''')
                
                # Create indexes
                c.execute('CREATE INDEX IF NOT EXISTS idx_filename ON texts(filename)')
                c.execute('CREATE INDEX IF NOT EXISTS idx_is_speech ON llm_decisions(is_speech)')
                c.execute('CREATE INDEX IF NOT EXISTS idx_rule_based ON llm_decisions(rule_based)')
                
                conn.commit()
                
        except sqlite3.Error as e:
            raise DatabaseError(f"Failed to setup database: {e}")
    
    def get_connection(self) -> sqlite3.Connection:
        """Get a database connection."""
        try:
            return sqlite3.connect(self.db_path)
        except sqlite3.Error as e:
            raise DatabaseError(f"Failed to connect to database: {e}")
    
    def is_file_processed(self, filename: str) -> bool:
        """Check if a file has been processed."""
        with self.get_connection() as conn:
            c = conn.cursor()
            c.execute("SELECT filename FROM processed_files WHERE filename = ?", (filename,))
            return c.fetchone() is not None
    
    def get_processed_files(self) -> List[Tuple[str, str, int, Optional[float]]]:
        """Get list of processed files with metadata."""
        with self.get_connection() as conn:
            c = conn.cursor()
            c.execute("""
                SELECT filename, processed_date, record_count, processing_time 
                FROM processed_files 
                ORDER BY processed_date DESC
            """)
            return c.fetchall()
