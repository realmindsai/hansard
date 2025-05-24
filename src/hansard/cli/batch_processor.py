"""
Batch processing utilities for hansard files.
"""
import glob
from pathlib import Path
from typing import List, Tuple
from ..core.config import Config
from ..parsers.base_parser import HansardParser
from ..utils.statistics import ProcessingStats


class BatchProcessor:
    """Handles batch processing of multiple hansard files."""
    
    def __init__(self, config: Config):
        self.config = config
        self.parser = HansardParser(config)
        self.stats = ProcessingStats()
    
    def process_files(self, file_paths: List[str]) -> Tuple[int, int, int]:
        """
        Process a list of file paths.
        
        Returns:
            Tuple of (success_count, failure_count, total_records)
        """
        success_count = 0
        failure_count = 0
        total_records = 0
        
        for file_path in file_paths:
            try:
                success, record_count = self.parser.parse_file(file_path)
                if success:
                    success_count += 1
                    total_records += record_count
                else:
                    failure_count += 1
            except Exception as e:
                print(f"Error processing {file_path}: {e}")
                failure_count += 1
        
        self._report_batch_summary(success_count, failure_count, total_records)
        return success_count, failure_count, total_records
    
    def process_directory(self, json_dir: str, max_files: int = None) -> Tuple[int, int, int]:
        """
        Process all JSON files in a directory.
        
        Returns:
            Tuple of (success_count, failure_count, total_records)
        """
        # Find all JSON files
        json_pattern = str(Path(json_dir) / "*.json")
        json_files = glob.glob(json_pattern)
        
        if not json_files:
            print(f"No JSON files found in {json_dir}")
            return 0, 0, 0
        
        # Limit files if specified
        if max_files and max_files > 0:
            json_files = json_files[:max_files]
        
        print(f"Found {len(json_files)} JSON files to process")
        
        # Filter out already processed files if not forcing
        if not self.config.force_reprocess:
            json_files = self._filter_unprocessed_files(json_files)
            print(f"Remaining files to process: {len(json_files)}")
        
        if not json_files:
            print("No files to process. All files may have been processed already.")
            return 0, 0, 0
        
        # Process in batches to manage memory
        return self._process_in_batches(json_files)
    
    def _filter_unprocessed_files(self, file_paths: List[str]) -> List[str]:
        """Filter out files that have already been processed."""
        unprocessed = []
        for file_path in file_paths:
            filename = Path(file_path).name
            if not self.parser.file_tracker.is_file_processed(filename):
                unprocessed.append(file_path)
        return unprocessed
    
    def _process_in_batches(self, file_paths: List[str]) -> Tuple[int, int, int]:
        """Process files in batches to manage command line length."""
        batch_size = self.config.batch_size
        num_batches = (len(file_paths) + batch_size - 1) // batch_size
        
        total_success = 0
        total_failure = 0
        total_records = 0
        
        for i in range(num_batches):
            start_idx = i * batch_size
            end_idx = min((i + 1) * batch_size, len(file_paths))
            batch_files = file_paths[start_idx:end_idx]
            
            print(f"\nProcessing batch {i+1}/{num_batches} ({len(batch_files)} files)...")
            
            success, failure, records = self.process_files(batch_files)
            total_success += success
            total_failure += failure
            total_records += records
        
        return total_success, total_failure, total_records
    
    def _report_batch_summary(self, success_count: int, failure_count: int, total_records: int):
        """Report summary of batch processing."""
        if success_count == 0 and failure_count == 0:
            return
        
        # Get overall statistics from the decision engine
        engine_stats = self.parser.decision_engine.stats
        total_decisions = engine_stats.rule_decisions + engine_stats.llm_decisions
        
        if total_decisions > 0 and self.config.use_hybrid:
            rule_percent = (engine_stats.rule_decisions / total_decisions) * 100
            print(f"\nDecision efficiency: {rule_percent:.2f}% handled by rules")
            print(f"Rule decisions: {engine_stats.rule_decisions}, LLM decisions: {engine_stats.llm_decisions}")
