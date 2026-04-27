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

# Start fixture server on a free port; export FIXTURE_PORT and FIXTURE_PID.
start_fixture_server() {
    FIXTURE_PORT="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')"
    python3 "$FIXTURES/api_server.py" "$FIXTURE_PORT" "$FIXTURES" &
    FIXTURE_PID=$!
    export FIXTURE_PORT FIXTURE_PID
    # Wait up to 2s for the server to accept connections.
    for _ in $(seq 1 20); do
        if curl -fsS "http://127.0.0.1:$FIXTURE_PORT/api/search/debate?page=1" >/dev/null 2>&1; then
            return 0
        fi
        sleep 0.1
    done
    echo "fixture server failed to start" >&2
    return 1
}

stop_fixture_server() {
    [ -n "${FIXTURE_PID:-}" ] && kill "$FIXTURE_PID" 2>/dev/null || true
    wait "$FIXTURE_PID" 2>/dev/null || true
}
