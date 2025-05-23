#!/bin/bash

# Script to run hansard2db.py against all JSON files in the parliment_original_docling directory

# Set the path to the database file
DB_FILE="/Users/dewoller/code/hansard/parliament_hansard.db"

# Get the directory of JSON files
JSON_DIR="/Users/dewoller/code/hansard/parliment_original_docling"

# Check if directory exists
if [ ! -d "$JSON_DIR" ]; then
  echo "Error: Directory $JSON_DIR does not exist"
  exit 1
fi

# Find all JSON files in the directory
JSON_FILES=$(find "$JSON_DIR" -name "*.json")

# Check if any JSON files were found
if [ -z "$JSON_FILES" ]; then
  echo "Error: No JSON files found in $JSON_DIR"
  exit 1
fi

# Count the number of JSON files
NUM_FILES=$(echo "$JSON_FILES" | wc -l)
echo "Found $NUM_FILES JSON files to process"

# Run hansard2db.py with all JSON files
echo "Running hansard2db.py against all JSON files..."
python hansard2db.py --db "$DB_FILE" $JSON_FILES

echo "Processing complete!"
