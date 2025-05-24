"""
Decision storage and tracking for hansard processing.
"""
import sqlite3
from typing import Optional
from ..core.exceptions import DatabaseError


class DecisionStore:
    """Handles storing LLM and rule-based decisions."""
    
    def __init__(self, db_connection: sqlite3.Connection):
        self.conn = db_connection
    
    def store_decision(self, last_text: Optional[str], current_text: str, 
                      response: str, is_speech: bool, rule_based: bool, 
                      processing_time: float) -> None:
        """Store a classification decision."""
        try:
            c = self.conn.cursor()
            c.execute('''INSERT INTO llm_decisions
                        (last_text, current_text, prompt, response, is_speech, 
                         rule_based, processing_time)
                        VALUES (?, ?, ?, ?, ?, ?, ?)''',
                        (last_text, current_text, "", response, is_speech, 
                         rule_based, processing_time))
            self.conn.commit()
        except sqlite3.Error as e:
            raise DatabaseError(f"Failed to store decision: {e}")
    
    def get_decision_stats(self) -> dict:
        """Get statistics about stored decisions."""
        try:
            c = self.conn.cursor()
            
            # Total decisions
            c.execute("SELECT COUNT(*) FROM llm_decisions")
            total = c.fetchone()[0]
            
            # Rule vs LLM breakdown
            c.execute("SELECT COUNT(*) FROM llm_decisions WHERE rule_based = 1")
            rule_count = c.fetchone()[0]
            
            # Speech vs header breakdown
            c.execute("SELECT COUNT(*) FROM llm_decisions WHERE is_speech = 1")
            speech_count = c.fetchone()[0]
            
            # Average processing times
            c.execute("SELECT AVG(processing_time) FROM llm_decisions WHERE rule_based = 1 AND processing_time IS NOT NULL")
            avg_rule_time = c.fetchone()[0] or 0
            
            c.execute("SELECT AVG(processing_time) FROM llm_decisions WHERE rule_based = 0 AND processing_time IS NOT NULL")
            avg_llm_time = c.fetchone()[0] or 0
            
            return {
                'total_decisions': total,
                'rule_decisions': rule_count,
                'llm_decisions': total - rule_count,
                'speech_decisions': speech_count,
                'header_decisions': total - speech_count,
                'avg_rule_time': avg_rule_time,
                'avg_llm_time': avg_llm_time,
                'rule_efficiency': (rule_count / total * 100) if total > 0 else 0
            }
        except sqlite3.Error as e:
            raise DatabaseError(f"Failed to get decision stats: {e}")
    
    def delete_decisions_for_timeframe(self, hours: int) -> int:
        """Delete decisions older than specified hours. Returns count deleted."""
        try:
            c = self.conn.cursor()
            c.execute("""DELETE FROM llm_decisions 
                        WHERE timestamp < datetime('now', '-{} hours')""".format(hours))
            deleted_count = c.rowcount
            self.conn.commit()
            return deleted_count
        except sqlite3.Error as e:
            raise DatabaseError(f"Failed to delete old decisions: {e}")
