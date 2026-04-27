# Common setup for download_hansard bats tests.

# Resolve repo root regardless of cwd.
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
export REPO_ROOT
export DH_DIR="$REPO_ROOT/download_hansard"
export FIXTURES="$REPO_ROOT/tests/download_hansard/fixtures"

# Source the helper under test.
load_integrity_checks() {
    # shellcheck disable=SC1091
    . "$DH_DIR/integrity_checks.sh"
}

# Make a temp working dir, export TEST_TMP, register cleanup.
mk_tmp() {
    TEST_TMP="$(mktemp -d -t hansard_test.XXXXXX)"
    export TEST_TMP
}
rm_tmp() {
    [ -n "${TEST_TMP:-}" ] && [ -d "$TEST_TMP" ] && rm -rf "$TEST_TMP"
}
