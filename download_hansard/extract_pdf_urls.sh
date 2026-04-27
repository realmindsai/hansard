#!/bin/bash

# Directory containing JSON files
JSON_DIR="hansard_pages"
# Output file for URLs
OUTPUT_FILE="pdf_urls.txt"
# Base URL to prepend to relative paths
BASE_URL="https://www.parliament.vic.gov.au"

# Check if jq is installed
if ! command -v jq &> /dev/null; then
    echo "Error: jq is not installed. Please install it first."
    exit 1
fi

# Create or clear the output file
> "$OUTPUT_FILE"

echo "Extracting PDF URLs from JSON files..."

# Process each JSON file
for json_file in "$JSON_DIR"/page_*.json; do
    if [ -f "$json_file" ]; then
        # Extract PDF URLs and prepend base URL
        jq -r '.result.hits[] | select(.downloadButton.href != null) | 
            .date1[0:10] + "," + 
            .category + "," + 
            .status + "," + 
            (.downloadButton.href | sub("^/"; "'"$BASE_URL"'/"))' "$json_file" >> "$OUTPUT_FILE"
    fi
done

# Sort and remove any duplicates
sort -u -o "$OUTPUT_FILE" "$OUTPUT_FILE"

# Count total URLs
total_urls=$(wc -l < "$OUTPUT_FILE")
echo "Extracted $total_urls unique PDF URLs"

# Create a wget-compatible download script
WGET_SCRIPT="download_pdfs.sh"
echo '#!/bin/bash' > "$WGET_SCRIPT"
echo 'mkdir -p hansard_pdfs' >> "$WGET_SCRIPT"
echo 'while IFS="," read -r date category status url; do' >> "$WGET_SCRIPT"
echo '    # Create sanitized filename' >> "$WGET_SCRIPT"
echo '    filename="hansard_pdfs/${date}_${category// /_}_${status}.pdf"' >> "$WGET_SCRIPT"
echo '    echo "Downloading $filename..."' >> "$WGET_SCRIPT"
echo '    wget -q --show-progress "$url" -O "$filename"' >> "$WGET_SCRIPT"
echo '    sleep 1  # Be nice to the server' >> "$WGET_SCRIPT"
echo 'done < "'"$OUTPUT_FILE"'"' >> "$WGET_SCRIPT"

chmod +x "$WGET_SCRIPT"

echo "
Created two files:
1. $OUTPUT_FILE - Contains list of PDFs with date, category, status, and URL
2. $WGET_SCRIPT - Script to download the PDFs

To download the PDFs, run:
./$WGET_SCRIPT

Format of $OUTPUT_FILE is:
DATE,CATEGORY,STATUS,URL

Example usage with other tools:

# View all Final status documents:
grep 'Final' $OUTPUT_FILE

# Count PDFs by category:
cut -d',' -f2 $OUTPUT_FILE | sort | uniq -c

# Get URLs only:
cut -d',' -f4 $OUTPUT_FILE
"
