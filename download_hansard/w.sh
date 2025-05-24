#!/bin/bash

# Configuration
INPUT_FILE="pdf_urls.txt"
OUTPUT_DIR="hansard_pdfs"
CONCURRENT_DOWNLOADS=3  # Number of simultaneous downloads
RATE_LIMIT="50000k"      # Download speed limit per file

# # Check dependencies
# if ! command -v aria2c &> /dev/null; then
#     echo "Error: aria2c is not installed. Please install aria2 first."
#     echo "On Ubuntu/Debian: sudo apt install aria2"
#     echo "On macOS: brew install aria2"
#     exit 1
# fi

# Create output directory
mkdir -p "$OUTPUT_DIR"

# Create aria2c input file with more metadata
ARIA_INPUT="aria2_input.txt"

cat "$INPUT_FILE" | grep "^2" | while IFS="," read -r date category status url; do
    # Create filename
    filename="${date}_${category// /_}_${status}.pdf"
    # Add to aria2c input file
    echo "$url
  out=$OUTPUT_DIR/$filename
  dir=$OUTPUT_DIR" >> "$ARIA_INPUT"
done  

# Download using aria2c
echo "Starting downloads..."
aria2c \
    --input-file="$ARIA_INPUT" \
    --max-concurrent-downloads=$CONCURRENT_DOWNLOADS \
    --max-download-limit=$RATE_LIMIT \
    --max-tries=3 \
    --retry-wait=5 \
    --connect-timeout=60 \
    --timeout=60 \
    --auto-file-renaming=false \
    --continue=true \
    --console-log-level=warn \
    --summary-interval=15

echo "
Download complete! Files are in $OUTPUT_DIR/

To verify downloads:
1. Count downloaded files:
   ls -1 $OUTPUT_DIR | wc -l
   
2. Check for incomplete downloads:
   find $OUTPUT_DIR -size 0
   
3. Compare with expected count:
   wc -l < $ARIA_INPUT
"
