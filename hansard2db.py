#!/usr/bin/env python3
"""
Backward compatibility wrapper for hansard2db_hybrid.py
Redirects to the new modular CLI system.
"""
import sys
import argparse
from src.hansard.core.config import Config
from src.hansard.cli.batch_processor import BatchProcessor
from src.hansard.cli.analyzers import PerformanceAnalyzer, FileListAnalyzer


def main():
    """Main entry point maintaining backward compatibility."""
    parser = argparse.ArgumentParser(
        description='Parse parliamentary proceedings JSON and store in SQLite database'
    )
    parser.add_argument(
        'files',
        nargs='*',
        help='One or more JSON files to process'
    )
    parser.add_argument(
        '--db',
        default='parliament.db',
        help='Database file path (default: parliament.db)'
    )
    parser.add_argument(
        '--no-hybrid',
        action='store_true',
        help='Disable hybrid approach and use LLM for all decisions'
    )
    parser.add_argument(
        '--force',
        action='store_true',
        help='Force reprocessing of files even if they have been processed before'
    )
    parser.add_argument(
        '--list',
        action='store_true',
        help='List processed files'
    )
    parser.add_argument(
        '--analyze',
        action='store_true',
        help='Analyze hybrid approach performance'
    )

    args = parser.parse_args()
    
    # Create config from arguments
    config = Config.from_args(args)
    config.validate()
    
    # Handle list command
    if args.list:
        analyzer = FileListAnalyzer(config)
        analyzer.show_processed_files()
    
    # Handle analyze command
    if args.analyze:
        analyzer = PerformanceAnalyzer(config)
        analyzer.run_analysis()
        
    # Handle file processing
    if args.files:
        processor = BatchProcessor(config)
        success_count, failure_count, total_records = processor.process_files(args.files)
        
        print(f"\nProcessing complete!")
        print(f"Successfully processed: {success_count} files")
        print(f"Total records processed: {total_records}")
        if failure_count > 0:
            print(f"Failed to process: {failure_count} files")
        if success_count == 0 and not args.force:
            print("All files were already processed. Use --force to reprocess.")


if __name__ == "__main__":
    main()
