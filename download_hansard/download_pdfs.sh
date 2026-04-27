#!/bin/bash
# Reads pdf_urls.txt, downloads only PDFs that are missing or fail
# integrity check, runs aria2c, then sweeps results to delete corrupt
# files for next-run pickup.

set -uo pipefail

URLS_FILE="${HANSARD_URLS_FILE:-pdf_urls.txt}"
PDFS_DIR="${HANSARD_PDFS_DIR:-hansard_pdfs}"
ARIA_INPUT="${HANSARD_ARIA_INPUT:-aria2_input.txt}"
ARIA_FLAGS_EXTRA="${HANSARD_ARIA_FLAGS:-}"
CONCURRENT_DOWNLOADS="${HANSARD_CONCURRENT:-3}"
RATE_LIMIT="${HANSARD_RATE_LIMIT:-50000k}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SCRIPT_DIR/integrity_checks.sh"

if ! command -v aria2c >/dev/null 2>&1; then
    echo "download_pdfs: aria2c is required" >&2
    exit 2
fi

mkdir -p "$PDFS_DIR"

# Truncate the aria2 input on every run.
: > "$ARIA_INPUT"

# Build aria2 input with only missing/invalid targets.
queued=0
skipped=0
purged=0
if [ -s "$URLS_FILE" ]; then
    while IFS=, read -r date category status url; do
        [ -z "$url" ] && continue
        filename="${date}_${category// /_}_${status}.pdf"
        target="$PDFS_DIR/$filename"
        if [ -e "$target" ]; then
            if is_valid_pdf "$target"; then
                skipped=$((skipped + 1))
                continue
            else
                rm -f "$target"
                purged=$((purged + 1))
            fi
        fi
        printf '%s\n  out=%s\n  dir=%s\n' "$url" "$filename" "$PDFS_DIR" >> "$ARIA_INPUT"
        queued=$((queued + 1))
    done < "$URLS_FILE"
fi

if [ "$queued" -eq 0 ]; then
    echo "download_pdfs: no PDFs to fetch (skipped=$skipped purged=$purged)"
    exit 0
fi

echo "download_pdfs: queued=$queued skipped=$skipped purged=$purged"

# shellcheck disable=SC2086
aria2c \
    --input-file="$ARIA_INPUT" \
    --max-concurrent-downloads="$CONCURRENT_DOWNLOADS" \
    --max-download-limit="$RATE_LIMIT" \
    --max-tries=3 \
    --retry-wait=5 \
    --connect-timeout=60 \
    --timeout=60 \
    --auto-file-renaming=false \
    --continue=true \
    --console-log-level=warn \
    --summary-interval=15 \
    $ARIA_FLAGS_EXTRA || true

# Post-sweep: delete anything that still fails integrity, log it.
sweep_corrupt=0
while IFS=, read -r date category status url; do
    [ -z "$url" ] && continue
    filename="${date}_${category// /_}_${status}.pdf"
    target="$PDFS_DIR/$filename"
    [ -e "$target" ] || continue
    if ! is_valid_pdf "$target"; then
        echo "download_pdfs: corrupt after fetch, deleting $target" >&2
        rm -f "$target"
        sweep_corrupt=$((sweep_corrupt + 1))
    fi
done < "$URLS_FILE"

echo "download_pdfs: complete (post_sweep_deleted=$sweep_corrupt)"
exit 0
