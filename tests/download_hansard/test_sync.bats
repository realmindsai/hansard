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

run_sync() {
    HANSARD_API_BASE="http://127.0.0.1:$FIXTURE_PORT" \
    HANSARD_PAGES_DIR="$TEST_TMP/pages" \
    HANSARD_URLS_FILE="$TEST_TMP/pdf_urls.txt" \
    HANSARD_PDFS_DIR="$TEST_TMP/pdfs" \
    HANSARD_ARIA_INPUT="$TEST_TMP/aria2_input.txt" \
    HANSARD_PREV_COUNT_FILE="$TEST_TMP/pdf_urls.txt.prev_count" \
    HANSARD_LOCK_FILE="$TEST_TMP/sync.lock" \
    HANSARD_SLEEP=0 \
    HANSARD_ARIA_FLAGS="--quiet" \
        "$DH_DIR/sync.sh" "$@"
}

@test "sync: empty start -> downloads everything" {
    run run_sync
    [ "$status" -eq 0 ]
    [ -s "$TEST_TMP/pages/page_0001.json" ]
    [ -s "$TEST_TMP/pages/page_0002.json" ]
    [ -s "$TEST_TMP/pages/page_0003.json" ]
    run ls "$TEST_TMP/pdfs"
    [ "$status" -eq 0 ]
    [ "$(echo "$output" | awk 'END{print NR}')" -ge 1 ]
    [ -s "$TEST_TMP/pdf_urls.txt.prev_count" ]
}

@test "sync: idempotent re-run with no fixture changes -> zero new PDFs" {
    run run_sync
    [ "$status" -eq 0 ]
    BEFORE="$(stat -f %m "$TEST_TMP/pdfs"/*.pdf 2>/dev/null | sort | head -n1 \
        || stat -c %Y "$TEST_TMP/pdfs"/*.pdf | sort | head -n1)"

    run run_sync
    [ "$status" -eq 0 ]
    AFTER="$(stat -f %m "$TEST_TMP/pdfs"/*.pdf 2>/dev/null | sort | head -n1 \
        || stat -c %Y "$TEST_TMP/pdfs"/*.pdf | sort | head -n1)"
    [ "$BEFORE" = "$AFTER" ]
}

@test "sync: corrupted PDF on disk is re-downloaded" {
    run run_sync
    [ "$status" -eq 0 ]
    target="$(ls "$TEST_TMP/pdfs"/*.pdf | head -n1)"
    echo '<html>broken</html>' > "$target"

    run run_sync
    [ "$status" -eq 0 ]
    run head -c 4 "$target"
    [ "$output" = "%PDF" ]
}

@test "sync: --full forces refetch of all pages" {
    run run_sync
    [ "$status" -eq 0 ]
    OLD_MTIME="$(stat -f %m "$TEST_TMP/pages/page_0001.json" 2>/dev/null \
        || stat -c %Y "$TEST_TMP/pages/page_0001.json")"

    sleep 1
    run run_sync --full
    [ "$status" -eq 0 ]
    NEW_MTIME="$(stat -f %m "$TEST_TMP/pages/page_0001.json" 2>/dev/null \
        || stat -c %Y "$TEST_TMP/pages/page_0001.json")"
    [ "$NEW_MTIME" -gt "$OLD_MTIME" ]
}

@test "sync: flock -- second invocation while first holds lock exits 0" {
    (
        flock -x 9
        sleep 1.5
    ) 9>"$TEST_TMP/sync.lock" &
    LOCKER=$!
    sleep 0.2

    run run_sync
    [ "$status" -eq 0 ]
    echo "$output" | grep -q "another sync running"

    wait "$LOCKER" 2>/dev/null || true
}

@test "sync: shrink guard trips when URL count drops below 90%" {
    mkdir -p "$TEST_TMP/pages" "$TEST_TMP/pdfs"
    echo "100" > "$TEST_TMP/pdf_urls.txt.prev_count"

    run run_sync
    [ "$status" -ne 0 ]
    echo "$output" | grep -qi "shrink"
}

@test "sync: --allow-shrink bypasses shrink guard" {
    mkdir -p "$TEST_TMP/pages" "$TEST_TMP/pdfs"
    echo "100" > "$TEST_TMP/pdf_urls.txt.prev_count"

    run run_sync --allow-shrink
    [ "$status" -eq 0 ]
}
