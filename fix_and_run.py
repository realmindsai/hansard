#!/usr/bin/env python3
"""
Script to run the hybrid approach with the fixed database setup
"""

import os
import subprocess
import argparse
import sys

def main():
    parser = argparse.ArgumentParser(
        description='Run the hybrid approach with database fixes'
    )
    parser.add_argument(
        '--db',
        default='/Users/dewoller/code/hansard/parliament_hansard.db',
        help='Database file path'
    )
    parser.add_argument(
        '--max-files',
        type=int,
        default=5,
        help='Maximum number of files to process'
    )
    
    args = parser.parse_args()
    
    # 1. First update the database schema
    print("Step 1: Updating database schema...")
    with open('/Users/dewoller/code/hansard/updated_setup_database.py', 'r') as f:
        setup_database_code = f.read()
    
    with open('/Users/dewoller/code/hansard/hansard2db_hybrid.py', 'r') as f:
        original_code = f.read()
    
    # Replace the setup_database method
    modified_code = original_code.replace(
        "def setup_database(self):",
        setup_database_code.strip()
    )
    
    with open('/Users/dewoller/code/hansard/hansard2db_hybrid_fixed.py', 'w') as f:
        f.write(modified_code)
    
    # Make the script executable
    os.chmod('/Users/dewoller/code/hansard/hansard2db_hybrid_fixed.py', 0o755)
    
    # 2. Update the analysis function
    print("Step 2: Updating analysis function...")
    with open('/Users/dewoller/code/hansard/updated_analyze_performance.py', 'r') as f:
        analyze_performance_code = f.read()
    
    with open('/Users/dewoller/code/hansard/run_hansard2db_hybrid.py', 'r') as f:
        runner_code = f.read()
    
    # Replace the analyze_performance function
    modified_runner_code = runner_code.replace(
        "def analyze_performance(db_file):",
        analyze_performance_code.strip()
    )
    
    with open('/Users/dewoller/code/hansard/run_hansard2db_hybrid_fixed.py', 'w') as f:
        f.write(modified_runner_code)
    
    # Make the script executable
    os.chmod('/Users/dewoller/code/hansard/run_hansard2db_hybrid_fixed.py', 0o755)
    
    # 3. Run the fixed script with the specified options
    print("Step 3: Running the fixed hybrid approach...")
    cmd = [
        "python", 
        "/Users/dewoller/code/hansard/run_hansard2db_hybrid_fixed.py",
        "--db", args.db,
        "--max-files", str(args.max_files),
        "--process",
        "--analyze"
    ]
    
    try:
        subprocess.run(cmd, check=True)
        print("Successfully ran the fixed hybrid approach!")
    except subprocess.CalledProcessError as e:
        print(f"Error running the fixed hybrid approach: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
