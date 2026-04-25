#!/bin/bash

# Calculate total pages based on total items and page size
TOTAL_ITEMS=4167
PAGE_SIZE=10
TOTAL_PAGES=$(( (TOTAL_ITEMS + PAGE_SIZE - 1) / PAGE_SIZE ))

# Create output directory if it doesn't exist
OUTPUT_DIR="hansard_pages"
mkdir -p "$OUTPUT_DIR"

echo "Starting download of $TOTAL_PAGES pages..."

for ((page=1; page<=TOTAL_PAGES; page++)); do
    # Construct output filename with padding to ensure proper sorting
    padded_page=$(printf "%04d" $page)
    output_file="$OUTPUT_DIR/page_${padded_page}.json"
    
    # Skip if file already exists (allows for resuming interrupted downloads)
    if [ -f "$output_file" ]; then
        echo "Page $page already exists, skipping..."
        continue
		fi
    
    echo "Downloading page $page of $TOTAL_PAGES..."
    
    # Download the page
    
curl "https://www.parliament.vic.gov.au/api/search/debate?page=${page}&pageSize=10"   -H 'accept: */*'   -H 'accept-language: en-US,en;q=0.9'   -H 'cookie: ASP.NET_SessionId=2wmyizif0vphwr4wphtmwgjy; ARRAffinity=58c9a510b8796acfbe8b7061b65e8369f081906785bdfa96964558f069f8744c; ARRAffinitySameSite=58c9a510b8796acfbe8b7061b65e8369f081906785bdfa96964558f069f8744c'   -H 'dnt: 1'   -H 'priority: u=1, i'   -H 'referer: https://www.parliament.vic.gov.au/parliamentary-activity/hansard/hansard-debate'   -H 'sec-ch-ua: "Not?A_Brand";v="99", "Chromium";v="130"'   -H 'sec-ch-ua-mobile: ?0'   -H 'sec-ch-ua-platform: "macOS"'   -H 'sec-fetch-dest: empty'   -H 'sec-fetch-mode: cors'   -H 'sec-fetch-site: same-origin'   -H 'user-agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36' -o "$output_file"
    
    # Check if download was successful
    if [ $? -ne 0 ]; then
        echo "Error downloading page $page"
        exit 1
    fi
    
    # Verify the file contains valid JSON and has content
    if ! jq empty "$output_file" 2>/dev/null || [ ! -s "$output_file" ]; then
        echo "Error: Invalid or empty JSON received for page $page"
        rm "$output_file"
        exit 1
    fi
    
    # Add a small delay to avoid overwhelming the server
    sleep 2
    
    # Show progress
    echo "Progress: $page/$TOTAL_PAGES ($(( page * 100 / TOTAL_PAGES ))%)"
done

echo "Download complete! Files saved in $OUTPUT_DIR/"

# Optional: Verify all files were downloaded
actual_files=$(ls -1 "$OUTPUT_DIR" | wc -l)
if [ "$actual_files" -eq "$TOTAL_PAGES" ]; then
    echo "Successfully downloaded all $TOTAL_PAGES pages"
else
    echo "Warning: Expected $TOTAL_PAGES files but found $actual_files"
fi
