#!/usr/bin/env python3
"""
Backward compatibility wrapper for run_hansard2db_hybrid.py
Redirects to the new modular CLI system.
"""
import argparse
from src.hansard.core.config import Config
from src.hansard.cli.batch_processor import BatchProcessor
from src.hansard.cli.analyzers import PerformanceAnalyzer, FileListAnalyzer


def main():
    """Main entry point maintaining backward compatibility."""
    parser = argparse.ArgumentParser(
        description='Process Hansard JSON files using hybrid approach and analyze performance'
    )
    parser.add_argument(
        '--db',
        default='/Users/dewoller/code/hansard/parliament_hansard.db',
        help='Database file path'
    )
    parser.add_argument(
        '--json-dir',
        default='/Users/dewoller/code/hansard/parliment_original_docling',
        help='Directory containing JSON files'
    )
    parser.add_argument(
        '--batch-size',
        type=int,
        default=50,
        help='Number of files to process in each batch'
    )
    parser.add_argument(
        '--max-files',
        type=int,
        default=None,
        help='Maximum number of files to process (for testing)'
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
        '--process',
        action='store_true',
        help='Process JSON files with hansard2db_hybrid.py'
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
    
    # If no actions specified, default to process and analyze
    if not (args.process or args.analyze or args.list):
        args.process = True
        args.analyze = True
    
    # Create config
    config = Config(
        db_path=args.db,
        use_hybrid=not args.no_hybrid,
        force_reprocess=args.force,
        batch_size=args.batch_size
    )
    config.validate()
    
    # Handle commands
    if args.list:
        analyzer = FileListAnalyzer(config)
        analyzer.show_processed_files()
    
    if args.process:
        processor = BatchProcessor(config)
        success_count, failure_count, total_records = processor.process_directory(
            args.json_dir, args.max_files
        )
        
        print(f"\nBatch processing complete!")
        print(f"Successfully processed: {success_count} files")
        print(f"Total records: {total_records}")
        if failure_count > 0:
            print(f"Failed to process: {failure_count} files")
    
    if args.analyze:
        analyzer = PerformanceAnalyzer(config)
        analyzer.run_analysis()


if __name__ == "__main__":
    main()
