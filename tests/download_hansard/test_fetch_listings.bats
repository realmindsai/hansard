#!/usr/bin/env bats

load 'helpers/setup'

setup() {
    mk_tmp
    start_fixture_server
}

teardown() {
    stop_fixture_server
    rm_tmp
}

# fetch_listings.sh contract:
#   env: HANSARD_API_BASE (default https://www.parliament.vic.gov.au)
#        HANSARD_PAGES_DIR (default ./hansard_pages)
#        HANSARD_TAIL_REFETCH (default 20)
#        HANSARD_FULL_REFETCH (if set & non-empty, refetch all)
#        HANSARD_SLEEP (default 2; tests override to 0)
#   cwd: any
#   exit: 0 on success, non-zero if any page in the requested set is
#         still missing/invalid after retry.

@test "fetch_listings: discovers total from API and downloads all pages on empty start" {
    HANSARD_API_BASE="http://127.0.0.1:$FIXTURE_PORT" \
    HANSARD_PAGES_DIR="$TEST_TMP/pages" \
    HANSARD_SLEEP=0 \
        run "$DH_DIR/fetch_listings.sh"
    [ "$status" -eq 0 ]
    # totalCount=25, pageSize=10 -> 3 pages
    [ -s "$TEST_TMP/pages/page_0001.json" ]
    [ -s "$TEST_TMP/pages/page_0002.json" ]
    [ -s "$TEST_TMP/pages/page_0003.json" ]
}

@test "fetch_listings: skip-if-valid leaves existing valid pages alone" {
    mkdir -p "$TEST_TMP/pages"
    cp "$FIXTURES/pages/page_0001.json" "$TEST_TMP/pages/page_0001.json"
    cp "$FIXTURES/pages/page_0002.json" "$TEST_TMP/pages/page_0002.json"
    # Mark them with a sentinel mtime well in the past.
    touch -t 202001010000 "$TEST_TMP/pages/page_0001.json"
    touch -t 202001010000 "$TEST_TMP/pages/page_0002.json"
    OLD_MTIME="$(stat -f %m "$TEST_TMP/pages/page_0001.json" 2>/dev/null || stat -c %Y "$TEST_TMP/pages/page_0001.json")"

    # Tail refetch is 20, so with totalCount=25 (3 pages) tail is pages 1..3 -- all
    # of them. Force tail=0 to test pure skip-if-valid behavior on older pages.
    HANSARD_API_BASE="http://127.0.0.1:$FIXTURE_PORT" \
    HANSARD_PAGES_DIR="$TEST_TMP/pages" \
    HANSARD_TAIL_REFETCH=0 \
    HANSARD_SLEEP=0 \
        run "$DH_DIR/fetch_listings.sh"
    [ "$status" -eq 0 ]
    NEW_MTIME="$(stat -f %m "$TEST_TMP/pages/page_0001.json" 2>/dev/null || stat -c %Y "$TEST_TMP/pages/page_0001.json")"
    [ "$NEW_MTIME" = "$OLD_MTIME" ]
}

@test "fetch_listings: corrupted existing page is re-fetched" {
    mkdir -p "$TEST_TMP/pages"
    echo '<html>oops</html>' > "$TEST_TMP/pages/page_0001.json"

    HANSARD_API_BASE="http://127.0.0.1:$FIXTURE_PORT" \
    HANSARD_PAGES_DIR="$TEST_TMP/pages" \
    HANSARD_TAIL_REFETCH=0 \
    HANSARD_SLEEP=0 \
        run "$DH_DIR/fetch_listings.sh"
    [ "$status" -eq 0 ]
    run jq -r '.result.totalCount' "$TEST_TMP/pages/page_0001.json"
    [ "$status" -eq 0 ]
    [ "$output" = "25" ]
}

@test "fetch_listings: tail refetch overwrites existing valid recent pages" {
    mkdir -p "$TEST_TMP/pages"
    # Pre-seed pages 1-3 with stale-but-valid content.
    for n in 1 2 3; do
        printf '{"result":{"totalCount":25,"hits":[{"stale":true}]}}' \
            > "$TEST_TMP/pages/page_000${n}.json"
    done

    HANSARD_API_BASE="http://127.0.0.1:$FIXTURE_PORT" \
    HANSARD_PAGES_DIR="$TEST_TMP/pages" \
    HANSARD_TAIL_REFETCH=20 \
    HANSARD_SLEEP=0 \
        run "$DH_DIR/fetch_listings.sh"
    [ "$status" -eq 0 ]
    # After refetch, the stale marker should be gone (real fixtures don't have it).
    run jq -e '.result.hits[0].stale // false' "$TEST_TMP/pages/page_0001.json"
    [ "$output" = "false" ]
}

@test "fetch_listings: refetch targets the lowest-numbered (newest) pages, not highest" {
    # Reverse-chronological pagination: page 1 = newest, last page = oldest.
    # With HANSARD_TAIL_REFETCH=1 and TOTAL_PAGES=3, only page 1 should be
    # refetched. Pre-seed all 3 pages with distinct stale markers; verify only
    # page 1 loses its marker.
    mkdir -p "$TEST_TMP/pages"
    for n in 1 2 3; do
        printf '{"result":{"totalCount":25,"hits":[{"stale_page":%d}]}}' "$n" \
            > "$TEST_TMP/pages/page_000${n}.json"
    done

    HANSARD_API_BASE="http://127.0.0.1:$FIXTURE_PORT" \
    HANSARD_PAGES_DIR="$TEST_TMP/pages" \
    HANSARD_TAIL_REFETCH=1 \
    HANSARD_SLEEP=0 \
        run "$DH_DIR/fetch_listings.sh"
    [ "$status" -eq 0 ]

    # Page 1: refetched -> stale marker gone.
    run jq -r '.result.hits[0].stale_page // "absent"' "$TEST_TMP/pages/page_0001.json"
    [ "$output" = "absent" ]

    # Pages 2 and 3: untouched -> stale markers still present.
    run jq -r '.result.hits[0].stale_page' "$TEST_TMP/pages/page_0002.json"
    [ "$output" = "2" ]
    run jq -r '.result.hits[0].stale_page' "$TEST_TMP/pages/page_0003.json"
    [ "$output" = "3" ]
}

@test "fetch_listings: atomic write leaves no .tmp files behind" {
    HANSARD_API_BASE="http://127.0.0.1:$FIXTURE_PORT" \
    HANSARD_PAGES_DIR="$TEST_TMP/pages" \
    HANSARD_SLEEP=0 \
        run "$DH_DIR/fetch_listings.sh"
    [ "$status" -eq 0 ]
    run find "$TEST_TMP/pages" -name '*.tmp'
    [ -z "$output" ]
}
