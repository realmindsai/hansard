#!/usr/bin/env python3
"""
Script to run hansard2db.py against all JSON files in the parliment_original_docling directory
and optionally analyze the LLM decisions
"""

import os
import glob
import subprocess
import sys
import sqlite3
import argparse
from pathlib import Path

def run_processing(db_file, json_dir, batch_size=50):
    """Process all JSON files with hansard2db.py"""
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

    # Count the number of JSON files
    num_files = len(json_files)
    print(f"Found {num_files} JSON files to process")

    # Process files in batches to avoid command line length limitations
    num_batches = (num_files + batch_size - 1) // batch_size
    success_count = 0
    failure_count = 0

    for i in range(num_batches):
        start_idx = i * batch_size
        end_idx = min((i + 1) * batch_size, num_files)
        batch_files = json_files[start_idx:end_idx]
        
        print(f"\nProcessing batch {i+1}/{num_batches} ({len(batch_files)} files)...")
        
        # Construct the command to run hansard2db.py with the batch of JSON files
        cmd = ["python", "hansard2db.py", "--db", db_file] + batch_files
        
        try:
            subprocess.run(cmd, check=True)
            success_count += len(batch_files)
            print(f"Successfully processed batch {i+1}")
        except subprocess.CalledProcessError as e:
            print(f"Error running hansard2db.py on batch {i+1}: {e}")
            failure_count += len(batch_files)

    print("\nProcessing complete!")
    print(f"Successfully processed: {success_count} files")
    if failure_count > 0:
        print(f"Failed to process: {failure_count} files")

def analyze_llm_decisions(db_file):
    """Analyze the LLM decisions to look for patterns"""
    print("\nAnalyzing LLM decisions...")
    
    # Connect to the database
    conn = sqlite3.connect(db_file)
    c = conn.cursor()
    
    # Get total count of decisions
    c.execute("SELECT COUNT(*) FROM llm_decisions")
    total = c.fetchone()[0]
    print(f"Total LLM decisions: {total}")
    
    # Get count of 'YES' and 'NO' decisions
    c.execute("SELECT is_speech, COUNT(*) FROM llm_decisions GROUP BY is_speech")
    for is_speech, count in c.fetchall():
        decision_type = "Continuation (YES)" if is_speech else "Header (NO)"
        percentage = (count / total) * 100 if total > 0 else 0
        print(f"{decision_type}: {count} ({percentage:.2f}%)")
    
    # Look at some examples of each type
    print("\nSample of continuation decisions (YES):")
    c.execute("SELECT last_text, current_text FROM llm_decisions WHERE is_speech = 1 LIMIT 5")
    for i, (last_text, current_text) in enumerate(c.fetchall(), 1):
        print(f"Example {i}:")
        print(f"  Previous: {last_text}")
        print(f"  Current: {current_text}")
        print()
    
    print("\nSample of header decisions (NO):")
    c.execute("SELECT last_text, current_text FROM llm_decisions WHERE is_speech = 0 LIMIT 5")
    for i, (last_text, current_text) in enumerate(c.fetchall(), 1):
        print(f"Example {i}:")
        print(f"  Previous: {last_text}")
        print(f"  Current: {current_text}")
        print()
    
    # Look for patterns in the text characteristics that might predict the decision
    print("\nAnalyzing text patterns:")
    
    # Check if uppercase text correlates with decisions
    c.execute("""
        SELECT 
            SUM(CASE WHEN current_text = upper(current_text) THEN 1 ELSE 0 END) as uppercase_count,
            COUNT(*) as total,
            is_speech
        FROM llm_decisions 
        GROUP BY is_speech
    """)
    for uppercase_count, total, is_speech in c.fetchall():
        decision_type = "Continuation (YES)" if is_speech else "Header (NO)"
        percentage = (uppercase_count / total) * 100 if total > 0 else 0
        print(f"{decision_type}: {uppercase_count} out of {total} ({percentage:.2f}%) are uppercase")
    
    # Check average length
    c.execute("""
        SELECT 
            AVG(length(current_text)) as avg_length,
            is_speech
        FROM llm_decisions 
        GROUP BY is_speech
    """)
    for avg_length, is_speech in c.fetchall():
        decision_type = "Continuation (YES)" if is_speech else "Header (NO)"
        print(f"{decision_type}: Average length is {avg_length:.2f} characters")
    
    # Check for common starting words in each category
    print("\nCommon starting words for headers (NO):")
    c.execute("""
        SELECT 
            SUBSTR(current_text, 1, INSTR(current_text || ' ', ' ')-1) as first_word,
            COUNT(*) as count
        FROM llm_decisions 
        WHERE is_speech = 0
        GROUP BY first_word
        ORDER BY count DESC
        LIMIT 10
    """)
    for first_word, count in c.fetchall():
        print(f"  '{first_word}': {count} occurrences")
    
    print("\nCommon starting words for continuations (YES):")
    c.execute("""
        SELECT 
            SUBSTR(current_text, 1, INSTR(current_text || ' ', ' ')-1) as first_word,
            COUNT(*) as count
        FROM llm_decisions 
        WHERE is_speech = 1
        GROUP BY first_word
        ORDER BY count DESC
        LIMIT 10
    """)
    for first_word, count in c.fetchall():
        print(f"  '{first_word}': {count} occurrences")
    
    conn.close()

def main():
    parser = argparse.ArgumentParser(
        description='Process Hansard JSON files and analyze LLM decisions'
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
        '--process',
        action='store_true',
        help='Process JSON files with hansard2db.py'
    )
    parser.add_argument(
        '--analyze',
        action='store_true',
        help='Analyze LLM decisions after processing'
    )
    
    args = parser.parse_args()
    
    # If no actions specified, default to both
    if not (args.process or args.analyze):
        args.process = True
        args.analyze = True
    
    if args.process:
        run_processing(args.db, args.json_dir, args.batch_size)
    
    if args.analyze:
        analyze_llm_decisions(args.db)

if __name__ == "__main__":
    main()
