#!/bin/bash
# Idempotent end-to-end Hansard download orchestrator.
# Safe to re-run on cron or by hand. flock-guarded.
#
# Flags:
#   --full          force refetch of all listing pages
#   --allow-shrink  bypass the URL-count shrink guard
#
# State: filesystem under HANSARD_PAGES_DIR / HANSARD_PDFS_DIR.
# See docs/superpowers/specs/2026-04-27-idempotent-hansard-download-design.md

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

URLS_FILE="${HANSARD_URLS_FILE:-pdf_urls.txt}"
PREV_COUNT_FILE="${HANSARD_PREV_COUNT_FILE:-${URLS_FILE}.prev_count}"
LOCK_FILE="${HANSARD_LOCK_FILE:-/tmp/hansard_sync.lock}"

# Re-export every HANSARD_* tunable so child scripts inherit them.
# (Callers using `VAR=foo ./sync.sh` set vars on sync.sh only; without
# this re-export, fetch_listings/extract/download see the defaults.)
export HANSARD_API_BASE="${HANSARD_API_BASE:-https://www.parliament.vic.gov.au}"
export HANSARD_PAGES_DIR="${HANSARD_PAGES_DIR:-hansard_pages}"
export HANSARD_PAGE_SIZE="${HANSARD_PAGE_SIZE:-10}"
export HANSARD_TAIL_REFETCH="${HANSARD_TAIL_REFETCH:-20}"
export HANSARD_SLEEP="${HANSARD_SLEEP:-2}"
export HANSARD_URLS_FILE="$URLS_FILE"
export HANSARD_PDFS_DIR="${HANSARD_PDFS_DIR:-hansard_pdfs}"
export HANSARD_ARIA_INPUT="${HANSARD_ARIA_INPUT:-aria2_input.txt}"
export HANSARD_ARIA_FLAGS="${HANSARD_ARIA_FLAGS:-}"
export HANSARD_CONCURRENT="${HANSARD_CONCURRENT:-3}"
export HANSARD_RATE_LIMIT="${HANSARD_RATE_LIMIT:-50000k}"

full_refetch=0
allow_shrink=0
for arg in "$@"; do
    case "$arg" in
        --full) full_refetch=1 ;;
        --allow-shrink) allow_shrink=1 ;;
        *) echo "sync: unknown flag $arg" >&2; exit 2 ;;
    esac
done

# --- flock ------------------------------------------------------------------
exec 9>"$LOCK_FILE"
if ! flock -n 9; then
    echo "sync: another sync running (lock=$LOCK_FILE)"
    exit 0
fi

START_TS="$(date +%s)"

[ "$full_refetch" -eq 1 ] && export HANSARD_FULL_REFETCH=1

# --- Stage 1: fetch_listings ------------------------------------------------
echo "sync: stage=fetch_listings"
if ! "$SCRIPT_DIR/fetch_listings.sh"; then
    echo "sync: fetch_listings failed" >&2
    exit 1
fi

# --- Stage 2: extract_pdf_urls ---------------------------------------------
echo "sync: stage=extract_pdf_urls"
if ! "$SCRIPT_DIR/extract_pdf_urls.sh"; then
    echo "sync: extract_pdf_urls failed" >&2
    exit 1
fi

# --- Shrink guard -----------------------------------------------------------
new_count="$(awk 'END{print NR}' "$URLS_FILE" 2>/dev/null || echo 0)"
if [ -s "$PREV_COUNT_FILE" ]; then
    prev_count="$(tr -d ' \n' < "$PREV_COUNT_FILE")"
    if [ -n "$prev_count" ] && [ "$prev_count" -gt 0 ]; then
        threshold=$(( prev_count * 90 / 100 ))
        if [ "$new_count" -lt "$threshold" ] && [ "$allow_shrink" -ne 1 ]; then
            echo "sync: shrink guard tripped: new=$new_count prev=$prev_count threshold=$threshold" >&2
            echo "sync: re-run with --allow-shrink if this drop is intentional" >&2
            exit 1
        fi
    fi
fi

# --- Stage 3: download_pdfs -------------------------------------------------
echo "sync: stage=download_pdfs"
if ! "$SCRIPT_DIR/download_pdfs.sh"; then
    echo "sync: download_pdfs failed" >&2
    exit 1
fi

# --- Persist prev_count -----------------------------------------------------
echo "$new_count" > "$PREV_COUNT_FILE"

ELAPSED=$(( $(date +%s) - START_TS ))
echo "sync: complete urls=$new_count elapsed=${ELAPSED}s"
