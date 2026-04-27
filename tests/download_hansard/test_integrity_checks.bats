#!/usr/bin/env bats

load 'helpers/setup'

setup() {
    mk_tmp
    load_integrity_checks
}

teardown() {
    rm_tmp
}

@test "is_valid_json: returns 0 for valid JSON" {
    echo '{"a":1}' > "$TEST_TMP/ok.json"
    run is_valid_json "$TEST_TMP/ok.json"
    [ "$status" -eq 0 ]
}

@test "is_valid_json: returns 1 for missing file" {
    run is_valid_json "$TEST_TMP/does_not_exist.json"
    [ "$status" -eq 1 ]
}

@test "is_valid_json: returns 1 for empty file" {
    : > "$TEST_TMP/empty.json"
    run is_valid_json "$TEST_TMP/empty.json"
    [ "$status" -eq 1 ]
}

@test "is_valid_json: returns 1 for HTML masquerading as JSON" {
    echo '<html>oops</html>' > "$TEST_TMP/bad.json"
    run is_valid_json "$TEST_TMP/bad.json"
    [ "$status" -eq 1 ]
}

@test "is_valid_pdf: returns 0 for fixture starting with %PDF-" {
    run is_valid_pdf "$FIXTURES/pdfs/sample.pdf"
    [ "$status" -eq 0 ]
}

@test "is_valid_pdf: returns 1 for missing file" {
    run is_valid_pdf "$TEST_TMP/no.pdf"
    [ "$status" -eq 1 ]
}

@test "is_valid_pdf: returns 1 for empty file" {
    : > "$TEST_TMP/empty.pdf"
    run is_valid_pdf "$TEST_TMP/empty.pdf"
    [ "$status" -eq 1 ]
}

@test "is_valid_pdf: returns 1 for HTML masquerading as PDF" {
    run is_valid_pdf "$FIXTURES/pdfs/sample_html_error.pdf"
    [ "$status" -eq 1 ]
}

@test "is_valid_pdf: returns 1 for wrong magic bytes" {
    printf 'XXXX rest of file' > "$TEST_TMP/wrong.pdf"
    run is_valid_pdf "$TEST_TMP/wrong.pdf"
    [ "$status" -eq 1 ]
}
