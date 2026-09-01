"""Ledger, status and doctor against real Postgres (skipped if HANSARD_PG_DSN unset).

Spec: docs/superpowers/specs/2026-09-01-agent-native-system-design.md.
The log-stage tests go through the real CLI (which commits), so cleanup is
explicit on run_id LIKE 'test-%' rather than relying on the rollback fixture.
"""
import os

import pytest
from click.testing import CliRunner

from hansard.extract.store import open_db

HAS_PG = "HANSARD_PG_DSN" in os.environ

pytestmark = pytest.mark.skipif(
    not HAS_PG, reason="HANSARD_PG_DSN not set — skipping Postgres-backed tests")

RUN_ID = "test-2026-09-01T00:00:00+10:00"
T0 = "2026-09-01T04:00:00+10:00"
T1 = "2026-09-01T04:05:00+10:00"


@pytest.fixture
def clean_ledger():
    """Delete test- rows before and after; the CLI commits for real."""
    def wipe():
        with open_db() as c:
            with c.cursor() as cur:
                cur.execute("DELETE FROM refresh_runs WHERE run_id LIKE 'test-%'")
            c.commit()
    wipe()
    yield
    wipe()


def _rows(run_id):
    with open_db() as c, c.cursor() as cur:
        cur.execute("""
            SELECT stage, started_at, finished_at, exit_code, detail
            FROM refresh_runs WHERE run_id = %s ORDER BY stage
        """, (run_id,))
        return cur.fetchall()


def test_log_stage_start_then_finish_is_one_row(clean_ledger):
    from hansard.cli.main import cli
    runner = CliRunner()
    res = runner.invoke(cli, ["log-stage", RUN_ID, "extract", "--started-at", T0])
    assert res.exit_code == 0, res.output
    res = runner.invoke(cli, ["log-stage", RUN_ID, "extract",
                              "--started-at", T1,  # must NOT clobber the original
                              "--finished-at", T1, "--exit-code", "7",
                              "--detail", "boom"])
    assert res.exit_code == 0, res.output

    rows = _rows(RUN_ID)
    assert len(rows) == 1
    stage, started, finished, code, detail = rows[0]
    assert stage == "extract"
    assert started.isoformat().startswith("2026-09-01T04:00")  # first call's value kept
    assert finished is not None
    assert code == 7
    assert detail == "boom"


def test_collect_status_matches_direct_sql(clean_ledger):
    from hansard.status import collect_status
    with open_db() as c:
        report = collect_status(c)
        with c.cursor() as cur:
            cur.execute("SELECT min(date), max(date), count(*) FROM speeches WHERE date <> ''")
            lo, hi, _ = cur.fetchone()
            cur.execute("""
                SELECT count(*) FROM speeches s
                WHERE NOT EXISTS (SELECT 1 FROM chunks ch WHERE ch.speech_id = s.id)
            """)
            backlog = cur.fetchone()[0]
    assert report["record"]["coverage_start"] == str(lo)
    assert report["record"]["coverage_end"] == str(hi)
    assert report["derived"]["chunk_backlog"] == backlog
    # JSON-safe end to end against real DB types (dates, Decimals).
    import json
    json.dumps(report)


def test_status_cli_exits_2_when_db_unreachable(monkeypatch):
    from hansard.cli.main import cli
    monkeypatch.setenv("HANSARD_PG_DSN",
                       "host=127.0.0.1 port=9 dbname=x user=x password=x connect_timeout=2")
    res = CliRunner().invoke(cli, ["status"])
    assert res.exit_code == 2
    assert "Traceback" not in res.output


def test_doctor_runs_all_checks_without_raising(clean_ledger):
    from hansard.doctor import run_checks
    with open_db() as c:
        report = run_checks(c)
    assert len(report["checks"]) == 6
    assert all(ch["status"] in ("pass", "fail", "skipped", "error")
               for ch in report["checks"])
    # No check may die on the real schema; a genuine violation is a fail,
    # never an error.
    assert not [ch for ch in report["checks"] if ch["status"] == "error"], report


def test_doctor_data_integrity_checks_pass_on_production():
    """speaker-join and chunk-integrity are true today. If this fails it is a
    real finding — stop and investigate, don't loosen the test."""
    from hansard.doctor import run_checks
    with open_db() as c:
        report = run_checks(c)
    by_name = {ch["name"]: ch for ch in report["checks"]}
    assert by_name["speaker-join"]["status"] == "pass", by_name["speaker-join"]
    assert by_name["chunk-integrity"]["status"] == "pass", by_name["chunk-integrity"]


def test_log_stage_finish_twice_is_idempotent(clean_ledger):
    from hansard.cli.main import cli
    runner = CliRunner()
    for _ in range(2):
        res = runner.invoke(cli, ["log-stage", RUN_ID, "embed",
                                  "--started-at", T0, "--finished-at", T1,
                                  "--exit-code", "0"])
        assert res.exit_code == 0, res.output
    rows = _rows(RUN_ID)
    assert len(rows) == 1
    assert rows[0][3] == 0
