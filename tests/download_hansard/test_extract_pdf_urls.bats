#!/usr/bin/env bats

load 'helpers/setup'

setup() {
    mk_tmp
}

teardown() {
    rm_tmp
}

# extract_pdf_urls.sh contract:
#   env: HANSARD_PAGES_DIR (default ./hansard_pages)
#        HANSARD_URLS_FILE (default ./pdf_urls.txt)
#        HANSARD_API_BASE  (default https://www.parliament.vic.gov.au)
#   cwd: any
#   exit: 0 always (skips invalid inputs with a logged warning)

@test "extract_pdf_urls: produces expected sorted unique URL list" {
    mkdir -p "$TEST_TMP/pages"
    cp "$FIXTURES/pages/page_0001.json" "$TEST_TMP/pages/"
    cp "$FIXTURES/pages/page_0002.json" "$TEST_TMP/pages/"

    HANSARD_PAGES_DIR="$TEST_TMP/pages" \
    HANSARD_URLS_FILE="$TEST_TMP/pdf_urls.txt" \
    HANSARD_API_BASE="http://example.test" \
        run "$DH_DIR/extract_pdf_urls.sh"
    [ "$status" -eq 0 ]
    [ -s "$TEST_TMP/pdf_urls.txt" ]
    # 3 hits across the two pages.
    run grep -c . "$TEST_TMP/pdf_urls.txt"
    [ "$output" = "3" ]
    # All rows have the expected CSV shape: YYYY-MM-DD,category,status,url
    run grep -cE '^[0-9]{4}-[0-9]{2}-[0-9]{2},[^,]+,[^,]+,http://example\.test/' \
        "$TEST_TMP/pdf_urls.txt"
    [ "$output" = "3" ]
}

@test "extract_pdf_urls: drops rows with non-date-prefixed dates" {
    mkdir -p "$TEST_TMP/pages"
    cat >"$TEST_TMP/pages/page_0001.json" <<'JSON'
{"result":{"totalCount":2,"hits":[
  {"date1":"2025-12-01T00:00:00Z","category":"Assembly","status":"Final",
   "downloadButton":{"href":"/pdfs/good.pdf"}},
  {"date1":"unknown","category":"Assembly","status":"Final",
   "downloadButton":{"href":"/pdfs/bad.pdf"}}
]}}
JSON
    HANSARD_PAGES_DIR="$TEST_TMP/pages" \
    HANSARD_URLS_FILE="$TEST_TMP/pdf_urls.txt" \
    HANSARD_API_BASE="http://example.test" \
        run "$DH_DIR/extract_pdf_urls.sh"
    [ "$status" -eq 0 ]
    run grep -c . "$TEST_TMP/pdf_urls.txt"
    [ "$output" = "1" ]
    run grep -c 'good.pdf' "$TEST_TMP/pdf_urls.txt"
    [ "$output" = "1" ]
}

@test "extract_pdf_urls: skips invalid JSON inputs without aborting" {
    mkdir -p "$TEST_TMP/pages"
    cp "$FIXTURES/pages/page_0001.json" "$TEST_TMP/pages/"
    echo '<html>oops</html>' > "$TEST_TMP/pages/page_0002.json"

    HANSARD_PAGES_DIR="$TEST_TMP/pages" \
    HANSARD_URLS_FILE="$TEST_TMP/pdf_urls.txt" \
    HANSARD_API_BASE="http://example.test" \
        run "$DH_DIR/extract_pdf_urls.sh"
    [ "$status" -eq 0 ]
    # 2 hits from the one valid page.
    run grep -c . "$TEST_TMP/pdf_urls.txt"
    [ "$output" = "2" ]
}

@test "extract_pdf_urls: atomic write leaves no .tmp behind" {
    mkdir -p "$TEST_TMP/pages"
    cp "$FIXTURES/pages/page_0001.json" "$TEST_TMP/pages/"

    HANSARD_PAGES_DIR="$TEST_TMP/pages" \
    HANSARD_URLS_FILE="$TEST_TMP/pdf_urls.txt" \
    HANSARD_API_BASE="http://example.test" \
        run "$DH_DIR/extract_pdf_urls.sh"
    [ "$status" -eq 0 ]
    [ ! -e "$TEST_TMP/pdf_urls.txt.tmp" ]
}
