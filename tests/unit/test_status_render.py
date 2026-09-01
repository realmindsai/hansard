"""render_status is a pure function of the collect_status dict — no DB here."""
import json

from hansard.status import render_status


def _report(refresh=None, fresh=True):
    return {
        "record": {
            "speech_count": 100517,
            "coverage_start": "2018-12-19", "coverage_end": "2026-08-29",
            "max_fetched_at": "2026-08-31 04:12:00+10:00",
            "extraction_log": {"done": 354, "pending": 0, "errored": 2},
        },
        "derived": {
            "chunk_backlog": 12,
            "speakers": 193, "roles": 400, "interjections": 9000,
            "summary_coverage_pct": 87.3,
            "stage_freshness": {
                "rebuild-speakers": {"last_success": "2026-09-01 04:12:00+10:00",
                                     "fresh": fresh},
            },
        },
        "refresh": refresh,
        "storage": {"tablespaces": [{"loc": "nvme", "relations": 38}]},
    }


def test_all_four_sections_present():
    out = render_status(_report())
    for header in ("Record (L1)", "Derived (L2)", "Refresh", "Storage"):
        assert header in out


def test_empty_ledger_renders_no_refresh_recorded():
    out = render_status(_report(refresh=None))
    assert "no refresh recorded" in out


def test_failed_stage_renders_its_exit_code():
    refresh = {"run_id": "2026-09-01T04:00:00+10:00", "stages": [
        {"stage": "extract", "started_at": "t0", "finished_at": "t1", "exit_code": 0},
        {"stage": "mine-roles", "started_at": "t0", "finished_at": "t1", "exit_code": 7},
    ]}
    out = render_status(_report(refresh=refresh))
    assert "exit 7" in out
    assert "2026-09-01T04:00:00+10:00" in out


def test_stale_derived_stage_is_called_out():
    out = render_status(_report(fresh=False))
    assert "STALE" in out


def test_report_is_json_safe_and_renderer_needs_no_datetimes():
    """collect_status stringifies everything; the dict must survive JSON round-trip
    and render identically afterwards (so --json and human view cannot diverge)."""
    report = _report()
    round_tripped = json.loads(json.dumps(report))
    assert round_tripped == report
    assert render_status(round_tripped) == render_status(report)
