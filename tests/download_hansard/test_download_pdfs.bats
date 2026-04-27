#!/usr/bin/env bats

load 'helpers/setup'

setup() {
    mk_tmp
    start_fixture_server
    cat > "$TEST_TMP/pdf_urls.txt" <<EOF
2025-12-01,Assembly,Final,http://127.0.0.1:$FIXTURE_PORT/pdfs/sample.pdf
EOF
}

teardown() {
    stop_fixture_server
    rm_tmp
}

@test "download_pdfs: empty input file -> no-op fast path" {
    : > "$TEST_TMP/pdf_urls.txt"
    HANSARD_URLS_FILE="$TEST_TMP/pdf_urls.txt" \
    HANSARD_PDFS_DIR="$TEST_TMP/pdfs" \
    HANSARD_ARIA_INPUT="$TEST_TMP/aria2_input.txt" \
    HANSARD_ARIA_FLAGS="--quiet" \
        run "$DH_DIR/download_pdfs.sh"
    [ "$status" -eq 0 ]
    [ ! -d "$TEST_TMP/pdfs" ] || [ -z "$(ls "$TEST_TMP/pdfs")" ]
}

@test "download_pdfs: downloads missing PDF on first run" {
    HANSARD_URLS_FILE="$TEST_TMP/pdf_urls.txt" \
    HANSARD_PDFS_DIR="$TEST_TMP/pdfs" \
    HANSARD_ARIA_INPUT="$TEST_TMP/aria2_input.txt" \
    HANSARD_ARIA_FLAGS="--quiet" \
        run "$DH_DIR/download_pdfs.sh"
    [ "$status" -eq 0 ]
    [ -s "$TEST_TMP/pdfs/2025-12-01_Assembly_Final.pdf" ]
}

@test "download_pdfs: skips already-valid PDFs on second run" {
    mkdir -p "$TEST_TMP/pdfs"
    cp "$FIXTURES/pdfs/sample.pdf" "$TEST_TMP/pdfs/2025-12-01_Assembly_Final.pdf"
    touch -t 202001010000 "$TEST_TMP/pdfs/2025-12-01_Assembly_Final.pdf"
    OLD_MTIME="$(stat -f %m "$TEST_TMP/pdfs/2025-12-01_Assembly_Final.pdf" 2>/dev/null \
        || stat -c %Y "$TEST_TMP/pdfs/2025-12-01_Assembly_Final.pdf")"

    HANSARD_URLS_FILE="$TEST_TMP/pdf_urls.txt" \
    HANSARD_PDFS_DIR="$TEST_TMP/pdfs" \
    HANSARD_ARIA_INPUT="$TEST_TMP/aria2_input.txt" \
    HANSARD_ARIA_FLAGS="--quiet" \
        run "$DH_DIR/download_pdfs.sh"
    [ "$status" -eq 0 ]
    NEW_MTIME="$(stat -f %m "$TEST_TMP/pdfs/2025-12-01_Assembly_Final.pdf" 2>/dev/null \
        || stat -c %Y "$TEST_TMP/pdfs/2025-12-01_Assembly_Final.pdf")"
    [ "$NEW_MTIME" = "$OLD_MTIME" ]
}

@test "download_pdfs: aria2_input.txt is truncated each run, never grows" {
    HANSARD_URLS_FILE="$TEST_TMP/pdf_urls.txt" \
    HANSARD_PDFS_DIR="$TEST_TMP/pdfs" \
    HANSARD_ARIA_INPUT="$TEST_TMP/aria2_input.txt" \
    HANSARD_ARIA_FLAGS="--quiet" \
        run "$DH_DIR/download_pdfs.sh"
    [ "$status" -eq 0 ]
    LINES_AFTER_RUN1="$(awk 'END{print NR}' "$TEST_TMP/aria2_input.txt" 2>/dev/null)"

    HANSARD_URLS_FILE="$TEST_TMP/pdf_urls.txt" \
    HANSARD_PDFS_DIR="$TEST_TMP/pdfs" \
    HANSARD_ARIA_INPUT="$TEST_TMP/aria2_input.txt" \
    HANSARD_ARIA_FLAGS="--quiet" \
        run "$DH_DIR/download_pdfs.sh"
    [ "$status" -eq 0 ]
    LINES_AFTER_RUN2="$(awk 'END{print NR}' "$TEST_TMP/aria2_input.txt" 2>/dev/null)"

    [ "$LINES_AFTER_RUN2" -lt "$LINES_AFTER_RUN1" ] || [ "$LINES_AFTER_RUN2" -eq 0 ]
}

@test "download_pdfs: corrupted existing PDF is deleted and re-fetched" {
    mkdir -p "$TEST_TMP/pdfs"
    echo '<html>oops</html>' > "$TEST_TMP/pdfs/2025-12-01_Assembly_Final.pdf"

    HANSARD_URLS_FILE="$TEST_TMP/pdf_urls.txt" \
    HANSARD_PDFS_DIR="$TEST_TMP/pdfs" \
    HANSARD_ARIA_INPUT="$TEST_TMP/aria2_input.txt" \
    HANSARD_ARIA_FLAGS="--quiet" \
        run "$DH_DIR/download_pdfs.sh"
    [ "$status" -eq 0 ]
    run head -c 4 "$TEST_TMP/pdfs/2025-12-01_Assembly_Final.pdf"
    [ "$output" = "%PDF" ]
}
