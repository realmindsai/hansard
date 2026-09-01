-- 006: refresh_runs — the refresh ledger.
--
-- Spec: docs/superpowers/specs/2026-09-01-agent-native-system-design.md (D3).
-- One row per (run, stage) of scripts/refresh_corpus.sh, upserted by
-- `hansard log-stage` at stage start (no exit yet) and stage finish. This is
-- what lets `hansard status`, `hansard doctor` (derived-freshness) and
-- /health answer "did last night go green?" without journalctl.
--
-- Apply as postgres (tables in this DB are postgres-owned — see the 001
-- header). After applying on totoro, re-run the tablespace shape audit
-- (CLAUDE.md "Storage"): ALTER DATABASE ... SET default_tablespace = nvme
-- should land this on nvme automatically, but verify.

BEGIN;

CREATE TABLE IF NOT EXISTS refresh_runs (
    run_id      TEXT NOT NULL,          -- one per script invocation, e.g. 2026-09-01T04:00:13+10:00
    stage       TEXT NOT NULL,          -- extract | rebuild-speakers | mine-roles | ...
    started_at  TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ,
    exit_code   INTEGER,
    detail      TEXT,
    PRIMARY KEY (run_id, stage)
);

GRANT SELECT, INSERT, UPDATE, DELETE ON refresh_runs TO hansard_svc;

COMMIT;
