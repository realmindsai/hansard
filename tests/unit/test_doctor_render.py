"""render_doctor / exit_code_for are pure functions of the run_checks dict."""
from hansard.doctor import CHECKS, exit_code_for, render_doctor


def _report(statuses):
    return {"checks": [
        {"name": f"check-{i}", "status": s, "detail": f"detail {i}"}
        for i, s in enumerate(statuses)]}


def test_all_six_spec_checks_are_registered():
    names = {name for name, _desc, _fn in CHECKS}
    assert names == {"speaker-join", "dash-parse", "interjection-attribution",
                     "tablespace", "chunk-integrity", "derived-freshness"}


def test_fail_renders_name_and_detail():
    out = render_doctor(_report(["pass", "fail"]))
    assert "check-1" in out and "detail 1" in out
    assert "FAIL" in out


def test_all_pass_renders_every_check_name():
    out = render_doctor(_report(["pass", "pass", "pass"]))
    for i in range(3):
        assert f"check-{i}" in out


def test_skipped_counts_as_neither_pass_nor_fail():
    out = render_doctor(_report(["pass", "skipped"]))
    assert "1 passed" in out
    assert "0 failed" in out
    assert "1 skipped" in out


def test_exit_code_mapping():
    assert exit_code_for(_report(["pass", "pass"])) == 0
    assert exit_code_for(_report(["pass", "skipped"])) == 0
    assert exit_code_for(_report(["pass", "fail"])) == 1
    assert exit_code_for(_report(["pass", "error"])) == 1  # can't-run is not a pass
