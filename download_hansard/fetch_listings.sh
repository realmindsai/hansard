#!/bin/bash
# Fetches the Vic Parliament Hansard search-API listing pages.
# Idempotent: skips already-valid pages, refetches the tail to catch
# Proof->Final flips, and (with HANSARD_FULL_REFETCH=1) refetches all.

set -uo pipefail

API_BASE="${HANSARD_API_BASE:-https://www.parliament.vic.gov.au}"
PAGES_DIR="${HANSARD_PAGES_DIR:-hansard_pages}"
PAGE_SIZE="${HANSARD_PAGE_SIZE:-10}"
TAIL_REFETCH="${HANSARD_TAIL_REFETCH:-20}"
SLEEP_SECONDS="${HANSARD_SLEEP:-2}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SCRIPT_DIR/integrity_checks.sh"

if ! command -v jq >/dev/null 2>&1; then
    echo "fetch_listings: jq is required" >&2
    exit 2
fi

mkdir -p "$PAGES_DIR"

# --- Discover total ----------------------------------------------------------
discover_total_pages() {
    local probe response total
    probe="$(mktemp)"
    if ! curl -fsS "$API_BASE/api/search/debate?page=1&pageSize=$PAGE_SIZE" -o "$probe"; then
        rm -f "$probe"
        echo "fetch_listings: probe request failed" >&2
        return 1
    fi
    if ! jq empty "$probe" >/dev/null 2>&1; then
        rm -f "$probe"
        echo "fetch_listings: probe response not valid JSON" >&2
        return 1
    fi
    total="$(jq -r '.result.totalMatching // .result.totalCount // empty' "$probe")"
    rm -f "$probe"
    if [ -z "$total" ] || ! [[ "$total" =~ ^[0-9]+$ ]]; then
        echo "fetch_listings: could not read .result.totalMatching from probe" >&2
        return 1
    fi
    response=$(( (total + PAGE_SIZE - 1) / PAGE_SIZE ))
    echo "$response"
}

TOTAL_PAGES="$(discover_total_pages)" || exit 1
echo "fetch_listings: total_pages=$TOTAL_PAGES"

# --- Decide refetch set ------------------------------------------------------
# The Vic Parliament API is REVERSE-chronological: page 1 has the newest
# debates, page TOTAL has the oldest (1851). HANSARD_TAIL_REFETCH names the
# count of "most recent" pages we always refetch, which means pages 1..N --
# the head of the pagination, not the numerically-tail end.
if [ -n "${HANSARD_FULL_REFETCH:-}" ]; then
    REFETCH_END="$TOTAL_PAGES"
else
    REFETCH_END="$TAIL_REFETCH"
    [ "$REFETCH_END" -gt "$TOTAL_PAGES" ] && REFETCH_END="$TOTAL_PAGES"
fi

# --- Fetch loop --------------------------------------------------------------
fetch_one() {
    local page="$1"
    local padded out tmp
    padded="$(printf '%04d' "$page")"
    out="$PAGES_DIR/page_${padded}.json"
    tmp="${out}.tmp"

    if ! curl -fsS \
            "$API_BASE/api/search/debate?page=${page}&pageSize=$PAGE_SIZE" \
            -o "$tmp"; then
        rm -f "$tmp"
        echo "fetch_listings: page=$page download failed" >&2
        return 1
    fi
    if ! is_valid_json "$tmp"; then
        rm -f "$tmp"
        echo "fetch_listings: page=$page response invalid" >&2
        return 1
    fi
    mv "$tmp" "$out"
    return 0
}

failures=0
for ((page=1; page<=TOTAL_PAGES; page++)); do
    padded="$(printf '%04d' "$page")"
    out="$PAGES_DIR/page_${padded}.json"

    must_refetch=0
    if [ "$page" -le "$REFETCH_END" ]; then
        must_refetch=1
    fi

    if [ "$must_refetch" -eq 0 ] && is_valid_json "$out"; then
        continue
    fi

    if ! fetch_one "$page"; then
        # Don't increment failures for refetches that already had valid content.
        if ! is_valid_json "$out"; then
            failures=$((failures + 1))
        fi
    fi

    [ "$SLEEP_SECONDS" -gt 0 ] && sleep "$SLEEP_SECONDS"
done

if [ "$failures" -gt 0 ]; then
    echo "fetch_listings: $failures page(s) still missing/invalid" >&2
    exit 1
fi

echo "fetch_listings: complete"
