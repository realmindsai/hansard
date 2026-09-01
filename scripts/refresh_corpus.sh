#!/usr/bin/env bash
#
# Advance the searchable corpus: extract -> canonical speakers -> mine roles/
# interjections/portraits -> embed -> summarise.
#
# Why this exists (hansard-hw9): only the PDF mirror was scheduled. The three
# stages that actually build the searchable product were manual, so the corpus
# sat at 2026-04-02 while PDFs ran to 2026-08-14 — speeches.fetched_at spanned
# only 2026-04-28/29, i.e. one run, never repeated. The site served a four-month
# stale corpus and presented it as "Today".
#
# Ordering is load-bearing: embeddings must not run before the day's speeches are
# committed, and speaker identities must be rebuilt before the web app joins on
# speaker_key. mine-roles/mine-interjections/fetch-portraits read speakers/
# speaker_key too, so they follow rebuild-speakers; they don't touch chunks, so
# their position relative to embed doesn't matter.
#
# Idempotent. extract_range commits per day and resumes from extraction_log, so a
# failed or interrupted run is safe to repeat.

set -uo pipefail

REPO="${HANSARD_REPO:-/tank/code/hansard}"
cd "$REPO" || { echo "cannot cd to $REPO"; exit 1; }

# Look back a couple of weeks rather than only since the last stored date:
# Hansard publishes proofs and then corrects them, so recent days can change
# after we first read them. Re-reading is cheap (responses are cached on disk)
# and the upsert is keyed on date+position.
LOOKBACK_DAYS="${HANSARD_LOOKBACK_DAYS:-21}"
SINCE="$(date -d "-${LOOKBACK_DAYS} days" +%Y-%m-%d)"

export HANSARD_CACHE_DIR="${HANSARD_CACHE_DIR:-$REPO/hansard_cache}"
export HANSARD_PG_DSN="${HANSARD_PG_DSN:-host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev}"

BIN="$REPO/.venv/bin"
LOG_TAG="refresh_corpus"

# One ledger run per script invocation (refresh_runs, migration 006). The
# run_id ties journal lines, Slack alerts and ledger rows together, so
# `hansard status` can answer "did last night go green?" without journalctl.
RUN_ID="$(date -Is)"

# Slack webhook is optional; when unset the notify call is a no-op so a machine
# without it configured still runs the pipeline.
WEBHOOK="${HANSARD_SLACK_WEBHOOK_URL:-}"
if [[ -z "$WEBHOOK" && -f "$REPO/web/.env" ]]; then
  WEBHOOK="$(grep -E '^HANSARD_SLACK_WEBHOOK_URL=' "$REPO/web/.env" 2>/dev/null | cut -d= -f2- || true)"
fi

log() { echo "[$(date -Is)] $LOG_TAG: $*"; }

notify_failure() {
  local stage="$1" code="$2"
  log "FAILED at stage '$stage' (exit $code)"
  [[ -z "$WEBHOOK" ]] && return 0
  # Keep the payload small and never let a failed notification mask the real error.
  curl -fsS -m 10 -X POST -H 'Content-type: application/json' \
    --data "$(printf '{"text":":rotating_light: hansard corpus refresh failed at *%s* (exit %s) on %s — run %s"}' \
              "$stage" "$code" "$(hostname)" "$RUN_ID")" \
    "$WEBHOOK" >/dev/null 2>&1 || log "slack notification failed (ignored)"
}

# Ledger writes must never break the refresh itself — same discipline as the
# Slack webhook. log-stage upserts on (run_id, stage): the finish call fills
# exit_code/finished_at without clobbering the start call's started_at.
ledger_start() {
  "$BIN/hansard" log-stage "$RUN_ID" "$1" --started-at "$(date -Is)" \
    >/dev/null 2>&1 || log "ledger write failed for $1 start (ignored)"
}

ledger_finish() {
  "$BIN/hansard" log-stage "$RUN_ID" "$1" --started-at "$(date -Is)" \
      --finished-at "$(date -Is)" --exit-code "$2" \
    >/dev/null 2>&1 || log "ledger write failed for $1 finish (ignored)"
}

run_stage() {
  local stage="$1"; shift
  log "start $stage"
  ledger_start "$stage"
  if ! "$@"; then
    local code=$?
    ledger_finish "$stage" "$code"
    notify_failure "$stage" "$code"
    exit "$code"
  fi
  ledger_finish "$stage" 0
  log "done $stage"
}

# Same as run_stage but the pipeline continues on failure: these stages are
# member-profile/summary enhancements, not part of the searchable corpus.
run_stage_nonfatal() {
  local stage="$1"; shift
  log "start $stage"
  ledger_start "$stage"
  if "$@"; then
    ledger_finish "$stage" 0
    log "done $stage"
  else
    local code=$?
    ledger_finish "$stage" "$code"
    log "$stage failed (exit $code) — continuing, corpus is already searchable"
    notify_failure "$stage (non-fatal)" "$code"
  fi
}

log "refreshing from $SINCE (lookback ${LOOKBACK_DAYS}d)"

# 1. Speeches from the search API. Run from this host: the API IP-throttles on
#    burst, and a dev-box run has been rate-limited before.
run_stage extract "$BIN/hansard" extract --since "$SINCE" --end today

# 2. Canonical speaker identities + party timeline. Must precede any web read,
#    because the app joins speeches.speaker_key to speakers.name.
run_stage rebuild-speakers "$BIN/hansard" rebuild-speakers

# 2a-2c. Roles, interjections and portraits are derived from speakers/speaker_key,
# so they must follow rebuild-speakers. They don't touch chunks, so they can run
# before or after embed; kept here so all speaker-identity-dependent mining is
# grouped together. Each is non-fatal, same rationale as summaries below: these
# are member-profile enhancements, not part of the searchable corpus itself.
run_stage_nonfatal mine-roles "$BIN/hansard" mine-roles

run_stage_nonfatal mine-interjections "$BIN/hansard" mine-interjections

run_stage_nonfatal fetch-portraits "$BIN/hansard" fetch-portraits

# 3. Embeddings for speeches that do not have chunks yet.
run_stage embed "$BIN/python" -m web.db.embed \
  --where "NOT EXISTS (SELECT 1 FROM chunks c WHERE c.speech_id = speeches.id)"

# 4. Summaries + representative quotes for the new window. Non-fatal: a summary
#    is an enhancement, and an LLM outage should not hold back a searchable corpus.
run_stage_nonfatal generate-summaries "$BIN/hansard" generate-summaries --since "$SINCE"

# Report what the corpus now covers, so the log answers "is it current?". The
# synthetic 'report' ledger row marks the run as having reached the end — a
# run whose ledger lacks it died mid-flight.
ledger_start report
LATEST="$("$BIN/python" - <<'PY'
import os, psycopg2
with psycopg2.connect(os.environ["HANSARD_PG_DSN"]) as c, c.cursor() as cur:
    cur.execute("SELECT max(date), count(*) FROM speeches")
    d, n = cur.fetchone()
    print(f"{d} ({n} speeches)")
PY
)"
ledger_finish report 0
log "corpus now current to $LATEST"
