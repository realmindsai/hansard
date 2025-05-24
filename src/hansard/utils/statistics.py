"""
Statistics tracking for hansard processing.
"""
import sys
from typing import TextIO


class ProcessingStats:
    """Track processing statistics during hansard parsing."""
    
    def __init__(self, output: TextIO = sys.stderr):
        self.output = output
        self.reset()
    
    def reset(self) -> None:
        """Reset all statistics."""
        self.rule_decisions = 0
        self.llm_decisions = 0
        self.speech_decisions = 0
        self.header_decisions = 0
        self.records_processed = 0
        self.files_processed = 0
        self.processing_time = 0.0
    
    def add_rule_decision(self, is_speech: bool) -> None:
        """Record a rule-based decision."""
        self.rule_decisions += 1
        if is_speech:
            self.speech_decisions += 1
        else:
            self.header_decisions += 1
    
    def add_llm_decision(self, is_speech: bool) -> None:
        """Record an LLM decision."""
        self.llm_decisions += 1
        if is_speech:
            self.speech_decisions += 1
        else:
            self.header_decisions += 1
    
    def add_record(self) -> None:
        """Record a processed text record."""
        self.records_processed += 1
    
    def add_file(self, processing_time: float = 0.0) -> None:
        """Record a processed file."""
        self.files_processed += 1
        self.processing_time += processing_time
    
    def report_file_stats(self, filename: str, record_count: int, 
                         file_processing_time: float) -> None:
        """Report statistics for a single file."""
        print(f"\nFile: {filename}", file=self.output)
        print(f"Records processed: {record_count}", file=self.output)
        print(f"Processing time: {file_processing_time:.2f} seconds", file=self.output)
        
        total_decisions = self.rule_decisions + self.llm_decisions
        print(f"Total decisions: {total_decisions}", file=self.output)
        
        if total_decisions > 0:
            rule_percent = (self.rule_decisions / total_decisions) * 100
            print(f"Rule-based: {self.rule_decisions}, LLM: {self.llm_decisions}", file=self.output)
            print(f"Rule efficiency: {rule_percent:.2f}% decisions handled by rules", file=self.output)
        
        print(f"Speech (YES): {self.speech_decisions}, Header (NO): {self.header_decisions}", file=self.output)
    
    def report_summary(self) -> None:
        """Report overall processing summary."""
        print("\nProcessing complete!", file=self.output)
        print(f"Successfully processed: {self.files_processed} files", file=self.output)
        print(f"Total records processed: {self.records_processed}", file=self.output)
        print(f"Total processing time: {self.processing_time:.2f} seconds", file=self.output)
        
        total_decisions = self.rule_decisions + self.llm_decisions
        if total_decisions > 0:
            rule_percent = (self.rule_decisions / total_decisions) * 100
            print(f"\nOverall rule efficiency: {rule_percent:.2f}%", file=self.output)
            print(f"Total decisions: {total_decisions}", file=self.output)
            print(f"Rule-based: {self.rule_decisions}, LLM: {self.llm_decisions}", file=self.output)
