#!/bin/bash
mkdir -p hansard_pdfs
while IFS="," read -r date category status url; do
    # Create sanitized filename
    filename="hansard_pdfs/${date}_${category// /_}_${status}.pdf"
    echo "Downloading $filename..."
    wget -q --show-progress "$url" -O "$filename"
    sleep 1  # Be nice to the server
done < "pdf_urls.txt"
