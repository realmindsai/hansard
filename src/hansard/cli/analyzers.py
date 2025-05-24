"""
Analysis utilities for hansard processing results.
"""
import sqlite3
from typing import List, Tuple, Optional
from ..core.config import Config
from ..core.database import DatabaseManager
from ..storage.decision_store import DecisionStore
from ..storage.file_tracker import FileTracker


class PerformanceAnalyzer:
    """Analyzes performance of hybrid rule+LLM approach."""
    
    def __init__(self, config: Config):
        self.config = config
        self.db = DatabaseManager(config.db_path)
    
    def run_analysis(self):
        """Run complete performance analysis."""
        print("Analyzing hybrid approach performance...")
        
        with self.db.get_connection() as conn:
            decision_store = DecisionStore(conn)
            stats = decision_store.get_decision_stats()
        
        if stats['total_decisions'] == 0:
            print("No decisions found in the database.")
            return
        
        self._report_decision_breakdown(stats)
        self._report_timing_analysis(stats)
        self._show_example_decisions()
    
    def _report_decision_breakdown(self, stats: dict):
        """Report breakdown of decision types."""
        total = stats['total_decisions']
        rule_count = stats['rule_decisions']
        llm_count = stats['llm_decisions']
        
        print(f"\nDecision Breakdown:")
        print(f"Total decisions: {total}")
        print(f"Rule-based decisions: {rule_count} ({stats['rule_efficiency']:.2f}%)")
        print(f"LLM decisions: {llm_count} ({(llm_count/total*100):.2f}%)")
        print(f"Speech (YES): {stats['speech_decisions']} ({(stats['speech_decisions']/total*100):.2f}%)")
        print(f"Header (NO): {stats['header_decisions']} ({(stats['header_decisions']/total*100):.2f}%)")
    
    def _report_timing_analysis(self, stats: dict):
        """Report timing analysis if available."""
        if stats['avg_rule_time'] > 0 and stats['avg_llm_time'] > 0:
            print(f"\nTiming Analysis:")
            print(f"Average rule decision time: {stats['avg_rule_time']:.6f} seconds")
            print(f"Average LLM decision time: {stats['avg_llm_time']:.2f} seconds")
            
            speedup = stats['avg_llm_time'] / stats['avg_rule_time']
            print(f"Speedup factor: {speedup:.2f}x faster with rules")
            
            time_saved = stats['rule_decisions'] * (stats['avg_llm_time'] - stats['avg_rule_time'])
            print(f"Estimated time saved: {time_saved:.2f} seconds ({time_saved/60:.2f} minutes)")
    
    def _show_example_decisions(self):
        """Show example decisions for inspection."""
        with self.db.get_connection() as conn:
            c = conn.cursor()
            
            print("\nExample YES decisions:")
            c.execute("SELECT last_text, current_text, response FROM llm_decisions WHERE is_speech = 1 ORDER BY RANDOM() LIMIT 3")
            for last_text, current_text, response in c.fetchall():
                print(f"  Previous: \"{last_text}\"")
                print(f"  Current: \"{current_text}\"")
                print(f"  Response: {response}\n")
            
            print("Example NO decisions:")
            c.execute("SELECT last_text, current_text, response FROM llm_decisions WHERE is_speech = 0 ORDER BY RANDOM() LIMIT 3")
            for last_text, current_text, response in c.fetchall():
                print(f"  Previous: \"{last_text}\"")
                print(f"  Current: \"{current_text}\"")
                print(f"  Response: {response}\n")


class FileListAnalyzer:
    """Analyzes and reports on processed files."""
    
    def __init__(self, config: Config):
        self.config = config
        self.db = DatabaseManager(config.db_path)
    
    def show_processed_files(self):
        """Display list of processed files with statistics."""
        with self.db.get_connection() as conn:
            file_tracker = FileTracker(conn)
            files = file_tracker.get_processed_files()
            summary = file_tracker.get_processing_summary()
        
        if not files:
            print("No processed files found in the database.")
            self._show_fallback_file_list()
            return
        
        print(f"Found {len(files)} processed files:")
        print("-" * 80)
        
        for i, (filename, processed_date, record_count, processing_time) in enumerate(files, 1):
            time_str = f"{processing_time:.2f}s" if processing_time else "N/A"
            print(f"{i:3d}. {filename}")
            print(f"     Date: {processed_date} | Records: {record_count} | Time: {time_str}")
        
        self._show_summary_stats(summary)
    
    def _show_fallback_file_list(self):
        """Show files from texts table if no tracking data available."""
        with self.db.get_connection() as conn:
            c = conn.cursor()
            c.execute("SELECT DISTINCT filename FROM texts")
            files = c.fetchall()
            
            if files:
                print(f"Found {len(files)} distinct filenames in texts table:")
                for i, (filename,) in enumerate(files, 1):
                    c.execute("SELECT COUNT(*) FROM texts WHERE filename = ?", (filename,))
                    count = c.fetchone()[0]
                    print(f"  {i:3d}. {filename} - {count} records")
    
    def _show_summary_stats(self, summary: dict):
        """Show summary statistics."""
        print("-" * 80)
        print(f"Summary:")
        print(f"Total files: {summary['total_files']}")
        print(f"Total records: {summary['total_records']}")
        print(f"Total processing time: {summary['total_processing_time']:.2f} seconds ({summary['total_processing_time']/60:.2f} minutes)")
        if summary['avg_time_per_file'] > 0:
            print(f"Average time per file: {summary['avg_time_per_file']:.2f} seconds")
        if summary['avg_records_per_file'] > 0:
            print(f"Average records per file: {summary['avg_records_per_file']:.1f}")
