# Sourced helper. Functions return 0 on valid, 1 otherwise.
# Do NOT set -e here; the file is sourced into long-running scripts.

is_valid_json() {
    local path="$1"
    [ -s "$path" ] || return 1
    jq empty "$path" >/dev/null 2>&1 || return 1
}

is_valid_pdf() {
    local path="$1"
    [ -s "$path" ] || return 1
    local magic
    magic="$(head -c 4 "$path" 2>/dev/null)"
    [ "$magic" = "%PDF" ]
}
