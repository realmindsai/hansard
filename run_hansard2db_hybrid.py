#!/usr/bin/env python3
"""
Script to run hansard2db_hybrid.py against all JSON files in the parliment_original_docling directory
and analyze the performance of the hybrid approach
"""

import os
import glob
import subprocess
import sys
import sqlite3
import argparse
import time
from pathlib import Path

def run_processing(db_file, json_dir, batch_size=50, no_hybrid=False, max_files=None, force=False):
    """Process JSON files with hansard2db_hybrid.py"""
    # Check if directory exists
    if not os.path.isdir(json_dir):
        print(f"Error: Directory {json_dir} does not exist")
        sys.exit(1)

    # Find all JSON files in the directory
    json_files = glob.glob(f"{json_dir}/*.json")

    # Check if any JSON files were found
    if not json_files:
        print(f"Error: No JSON files found in {json_dir}")
        sys.exit(1)

    # Get list of already processed files if not forcing reprocessing
    if not force:
        try:
            with sqlite3.connect(db_file) as conn:
                c = conn.cursor()
                # Check if processed_files table exists
                c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='processed_files'")
                if c.fetchone() is not None:
                    c.execute("SELECT filename FROM processed_files")
                    processed_files = set(row[0] for row in c.fetchall())
                    print(f"Found {len(processed_files)} already processed files")
                    
                    # Filter out already processed files
                    json_files = [f for f in json_files if Path(f).name not in processed_files]
                    print(f"Remaining files to process: {len(json_files)}")
                else:
                    processed_files = set()
        except Exception as e:
            print(f"Error checking processed files: {e}")
            processed_files = set()

    # Limit the number of files if specified
    if max_files and max_files > 0:
        json_files = json_files[:max_files]

    # Count the number of JSON files
    num_files = len(json_files)
    print(f"Found {num_files} JSON files to process")
    
    if num_files == 0:
        print("No files to process. All files may have been processed already.")
        return

    # Process files in batches to avoid command line length limitations
    num_batches = (num_files + batch_size - 1) // batch_size
    success_count = 0
    failure_count = 0
    
    # Track processing time
    start_time = time.time()

    for i in range(num_batches):
        start_idx = i * batch_size
        end_idx = min((i + 1) * batch_size, num_files)
        batch_files = json_files[start_idx:end_idx]
        
        print(f"\nProcessing batch {i+1}/{num_batches} ({len(batch_files)} files)...")
        
        # Construct the command to run hansard2db_hybrid.py with the batch of JSON files
        cmd = ["python", "hansard2db_hybrid.py", "--db", db_file]
        
        if no_hybrid:
            cmd.append("--no-hybrid")
            
        if force:
            cmd.append("--force")
            
        cmd.extend(batch_files)
        
        try:
            subprocess.run(cmd, check=True)
            success_count += len(batch_files)
            print(f"Successfully processed batch {i+1}")
        except subprocess.CalledProcessError as e:
            print(f"Error running hansard2db_hybrid.py on batch {i+1}: {e}")
            failure_count += len(batch_files)

    # Calculate total processing time
    total_time = time.time() - start_time
    
    print("\nProcessing complete!")
    print(f"Successfully processed: {success_count} files")
    if failure_count > 0:
        print(f"Failed to process: {failure_count} files")
    print(f"Total processing time: {total_time:.2f} seconds")

def list_processed_files(db_file):
    """List all processed files in the database"""
    with sqlite3.connect(db_file) as conn:
        c = conn.cursor()
        
        # Check if processed_files table exists
        c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='processed_files'")
        if c.fetchone() is None:
            print("\nNo processed_files tracking table found in the database.")
            
            # Count distinct filenames in texts table as fallback
            c.execute("SELECT DISTINCT filename FROM texts")
            files = c.fetchall()
            
            if not files:
                print("No files found in the texts table.")
                return
                
            print(f"Found {len(files)} distinct filenames in texts table:")
            for i, (filename,) in enumerate(files, 1):
                # Get record count for this file
                c.execute("SELECT COUNT(*) FROM texts WHERE filename = ?", (filename,))
                count = c.fetchone()[0]
                print(f"  {i}. {filename} - {count} records")
            return
        
        # Get list of processed files with stats
        c.execute("""
            SELECT filename, processed_date, record_count, processing_time 
            FROM processed_files 
            ORDER BY processed_date DESC
        """)
        
        files = c.fetchall()
        
        if not files:
            print("\nNo processed files tracked in the database.")
            return
            
        print(f"\nFound {len(files)} tracked processed files:")
        
        # Calculate totals
        total_records = sum(row[2] or 0 for row in files)
        total_time = sum(row[3] or 0 for row in files)
        
        for i, (filename, processed_date, record_count, processing_time) in enumerate(files, 1):
            processing_time_str = f"{processing_time:.2f}s" if processing_time else "N/A"
            print(f"  {i}. {filename} - {processed_date} - {record_count} records - {processing_time_str}")
            
        print(f"\nTotal records: {total_records}")
        print(f"Total processing time: {total_time:.2f} seconds ({total_time/60:.2f} minutes)")

def analyze_performance(db_file):
    """Analyze the performance of the hybrid approach"""
    print("\nAnalyzing hybrid approach performance...")
    
    # Connect to the database
    conn = sqlite3.connect(db_file)
    c = conn.cursor()
    
    # Check if the rule_based column exists
    c.execute("PRAGMA table_info(llm_decisions)")
    columns = [column[1] for column in c.fetchall()]
    has_rule_based = 'rule_based' in columns
    has_processing_time = 'processing_time' in columns
    
    # Get total decisions
    c.execute("SELECT COUNT(*) FROM llm_decisions")
    total_count = c.fetchone()[0]
    
    if total_count == 0:
        print("No decisions found in the database.")
        conn.close()
        return
    
    # Analysis with rule-based column
    if has_rule_based:
        # Get counts by rule-based vs LLM
        c.execute("SELECT COUNT(*) FROM llm_decisions WHERE rule_based = 1")
        rule_count = c.fetchone()[0]
        
        c.execute("SELECT COUNT(*) FROM llm_decisions WHERE rule_based = 0")
        llm_count = c.fetchone()[0]
        
        rule_percent = (rule_count / total_count) * 100 if total_count > 0 else 0
        llm_percent = (llm_count / total_count) * 100 if total_count > 0 else 0
        
        print(f"Total decisions: {total_count}")
        print(f"Rule-based decisions: {rule_count} ({rule_percent:.2f}%)")
        print(f"LLM decisions: {llm_count} ({llm_percent:.2f}%)")
        
        # Processing time analysis if available
        if has_processing_time:
            try:
                c.execute("SELECT AVG(processing_time) FROM llm_decisions WHERE rule_based = 1 AND processing_time IS NOT NULL")
                avg_rule_time = c.fetchone()[0] or 0
                
                c.execute("SELECT AVG(processing_time) FROM llm_decisions WHERE rule_based = 0 AND processing_time IS NOT NULL")
                avg_llm_time = c.fetchone()[0] or 0
                
                print(f"\nAverage processing time:")
                print(f"Rule-based decisions: {avg_rule_time:.6f} seconds")
                print(f"LLM decisions: {avg_llm_time:.2f} seconds")
                
                if avg_rule_time > 0 and avg_llm_time > 0:
                    speedup = avg_llm_time / avg_rule_time
                    print(f"Speedup factor: {speedup:.2f}x faster with rules")
                
                # Estimate time saved
                if avg_rule_time > 0 and avg_llm_time > 0:
                    time_saved = rule_count * (avg_llm_time - avg_rule_time)
                    print(f"Estimated time saved: {time_saved:.2f} seconds ({time_saved/60:.2f} minutes)")
            except Exception as e:
                print(f"Error analyzing processing time: {e}")
    else:
        print("Database doesn't have rule_based column. Basic analysis only.")
    
    # Basic analysis (works without rule_based column)
    c.execute("SELECT COUNT(*) FROM llm_decisions WHERE is_speech = 1")
    speech_count = c.fetchone()[0]
    
    c.execute("SELECT COUNT(*) FROM llm_decisions WHERE is_speech = 0")
    header_count = c.fetchone()[0]
    
    speech_percent = (speech_count / total_count) * 100 if total_count > 0 else 0
    header_percent = (header_count / total_count) * 100 if total_count > 0 else 0
    
    print(f"\nSpeech (YES) decisions: {speech_count} ({speech_percent:.2f}%)")
    print(f"Header (NO) decisions: {header_count} ({header_percent:.2f}%)")
    
    # Distribution by file
    print("\nDecision distribution by file (top 5):")
    c.execute("""
        SELECT t.filename, COUNT(*) as count 
        FROM llm_decisions l
        JOIN texts t ON l.last_text = t.text
        GROUP BY t.filename
        ORDER BY count DESC
        LIMIT 5
    """)
    
    for filename, count in c.fetchall():
        print(f"  {filename}: {count} decisions")
    
    # Show some example decisions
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
    
    conn.close()

def main():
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
    
    if args.list:
        list_processed_files(args.db)
    
    if args.process:
        run_processing(args.db, args.json_dir, args.batch_size, args.no_hybrid, args.max_files, args.force)
    
    if args.analyze:
        analyze_performance(args.db)

if __name__ == "__main__":
    main()
