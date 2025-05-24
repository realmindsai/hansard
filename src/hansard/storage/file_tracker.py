"""
File processing tracking for hansard processing.
"""
import sqlite3
from typing import List, Tuple, Optional
from ..core.exceptions import DatabaseError


class FileTracker:
    """Tracks processed files and their metadata."""
    
    def __init__(self, db_connection: sqlite3.Connection):
        self.conn = db_connection
    
    def is_file_processed(self, filename: str) -> bool:
        """Check if a file has been processed."""
        try:
            c = self.conn.cursor()
            c.execute("SELECT filename FROM processed_files WHERE filename = ?", (filename,))
            return c.fetchone() is not None
        except sqlite3.Error as e:
            raise DatabaseError(f"Failed to check processed file: {e}")
    
    def mark_file_processed(self, filename: str, record_count: int, 
                           processing_time: float) -> None:
        """Mark a file as processed."""
        try:
            c = self.conn.cursor()
            c.execute('''INSERT OR REPLACE INTO processed_files 
                        (filename, record_count, processing_time, processed_date) 
                        VALUES (?, ?, ?, CURRENT_TIMESTAMP)''', 
                        (filename, record_count, processing_time))
            self.conn.commit()
        except sqlite3.Error as e:
            raise DatabaseError(f"Failed to mark file as processed: {e}")
    
    def get_processed_files(self) -> List[Tuple[str, str, int, Optional[float]]]:
        """Get list of processed files with metadata."""
        try:
            c = self.conn.cursor()
            c.execute("""
                SELECT filename, processed_date, record_count, processing_time 
                FROM processed_files 
                ORDER BY processed_date DESC
            """)
            return c.fetchall()
        except sqlite3.Error as e:
            raise DatabaseError(f"Failed to get processed files: {e}")
    
    def get_processing_summary(self) -> dict:
        """Get summary statistics for processed files."""
        try:
            c = self.conn.cursor()
            
            # Total files and records
            c.execute("SELECT COUNT(*), SUM(record_count), SUM(processing_time) FROM processed_files")
            total_files, total_records, total_time = c.fetchone()
            
            # Average processing time per file
            c.execute("SELECT AVG(processing_time) FROM processed_files WHERE processing_time IS NOT NULL")
            avg_time_per_file = c.fetchone()[0] or 0
            
            # Average records per file
            c.execute("SELECT AVG(record_count) FROM processed_files WHERE record_count IS NOT NULL")
            avg_records_per_file = c.fetchone()[0] or 0
            
            return {
                'total_files': total_files or 0,
                'total_records': total_records or 0,
                'total_processing_time': total_time or 0,
                'avg_time_per_file': avg_time_per_file,
                'avg_records_per_file': avg_records_per_file
            }
        except sqlite3.Error as e:
            raise DatabaseError(f"Failed to get processing summary: {e}")
    
    def remove_file_tracking(self, filename: str) -> bool:
        """Remove file from tracking. Returns True if file was tracked."""
        try:
            c = self.conn.cursor()
            c.execute("DELETE FROM processed_files WHERE filename = ?", (filename,))
            was_tracked = c.rowcount > 0
            self.conn.commit()
            return was_tracked
        except sqlite3.Error as e:
            raise DatabaseError(f"Failed to remove file tracking: {e}")
