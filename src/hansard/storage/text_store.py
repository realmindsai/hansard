"""
Text storage operations for hansard processing.
"""
import sqlite3
from typing import Optional, Dict, Any
from ..core.exceptions import DatabaseError


class TextStore:
    """Handles storing text records in the database."""
    
    def __init__(self, db_connection: sqlite3.Connection):
        self.conn = db_connection
    
    def store_text_record(self, text_info: Dict[str, Any], filename: str, 
                         sequence_id: int, headers: Dict[str, Any]) -> None:
        """Store a single text record in the database."""
        try:
            c = self.conn.cursor()
            c.execute('''INSERT INTO texts
                        (text, filename, label, page_no, sequence_id,
                         section_header, page_header, date, external_page, current_speaker)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                        (text_info['text'],
                         filename,
                         text_info['label'],
                         text_info['page_no'],
                         sequence_id,
                         headers.get('section_header'),
                         headers.get('page_header'),
                         headers.get('date'),
                         headers.get('external_page'),
                         headers.get('current_speaker')))
            self.conn.commit()
        except sqlite3.Error as e:
            raise DatabaseError(f"Failed to store text record: {e}")
    
    def get_text_count_for_file(self, filename: str) -> int:
        """Get count of stored texts for a filename."""
        try:
            c = self.conn.cursor()
            c.execute("SELECT COUNT(*) FROM texts WHERE filename = ?", (filename,))
            return c.fetchone()[0]
        except sqlite3.Error as e:
            raise DatabaseError(f"Failed to get text count: {e}")
    
    def delete_texts_for_file(self, filename: str) -> int:
        """Delete all texts for a filename. Returns count deleted."""
        try:
            c = self.conn.cursor()
            c.execute("DELETE FROM texts WHERE filename = ?", (filename,))
            deleted_count = c.rowcount
            self.conn.commit()
            return deleted_count
        except sqlite3.Error as e:
            raise DatabaseError(f"Failed to delete texts: {e}")
    
    def get_latest_sequence_id(self, filename: str) -> Optional[int]:
        """Get the highest sequence_id for a filename."""
        try:
            c = self.conn.cursor()
            c.execute("SELECT MAX(sequence_id) FROM texts WHERE filename = ?", (filename,))
            result = c.fetchone()[0]
            return result if result is not None else 0
        except sqlite3.Error as e:
            raise DatabaseError(f"Failed to get latest sequence_id: {e}")
