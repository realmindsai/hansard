#!/bin/bash
# Pure transform: hansard_pages/page_*.json -> pdf_urls.txt.
# Idempotent. Skips invalid JSON inputs with a logged warning.

set -uo pipefail

PAGES_DIR="${HANSARD_PAGES_DIR:-hansard_pages}"
URLS_FILE="${HANSARD_URLS_FILE:-pdf_urls.txt}"
API_BASE="${HANSARD_API_BASE:-https://www.parliament.vic.gov.au}"
# Strip trailing slash from API_BASE so concat with leading-slash hrefs is clean.
API_BASE="${API_BASE%/}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SCRIPT_DIR/integrity_checks.sh"

if ! command -v jq >/dev/null 2>&1; then
    echo "extract_pdf_urls: jq is required" >&2
    exit 2
fi

if [ ! -d "$PAGES_DIR" ]; then
    echo "extract_pdf_urls: pages dir $PAGES_DIR does not exist" >&2
    exit 1
fi

TMP="${URLS_FILE}.tmp"
: > "$TMP"

dropped_invalid=0
dropped_dateshape=0

for json_file in "$PAGES_DIR"/page_*.json; do
    [ -e "$json_file" ] || continue
    if ! is_valid_json "$json_file"; then
        echo "extract_pdf_urls: skipping invalid input $json_file" >&2
        dropped_invalid=$((dropped_invalid + 1))
        continue
    fi
    jq -r --arg base "$API_BASE" '
        .result.hits[]
        | select(.downloadButton.href != null)
        | (.date1[0:10]) + ","
          + .category + ","
          + .status + ","
          + ($base + .downloadButton.href)
    ' "$json_file" >> "$TMP"
done

# Date-prefix filter: keep only rows whose first column is YYYY-MM-DD.
# Single awk pass: print kept rows to FILTERED, count drops to stderr.
FILTERED="${TMP}.filtered"
dropped_dateshape="$(awk -F, -v out="$FILTERED" '
    $1 ~ /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/ { print > out; next }
    { drop++ }
    END { print drop+0 }
' "$TMP")"

# Sort and dedup, then atomically swap into place.
sort -u -o "$FILTERED" "$FILTERED"
mv "$FILTERED" "$URLS_FILE"
rm -f "$TMP"

total="$(wc -l < "$URLS_FILE" | tr -d ' ')"
echo "extract_pdf_urls: wrote $total urls (dropped invalid_json=$dropped_invalid, bad_date=$dropped_dateshape)"
