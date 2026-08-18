"""The fetch-portraits CLI must exit non-zero when the pass touched nothing.

scripts/refresh_corpus.sh runs this stage non-fatally: a non-zero exit is
logged and fires notify_failure (Slack), then the night's run continues. With
exit 0 on a skipped pass, a permanently broken members API would freeze
is_current for months without a single alert — the same silent-staleness
failure mode that let the whole corpus go 4.5 months out of date.

web.db.fetch_portraits.run is substituted here (it is our own function, not a
service): the real one makes the members-API call and opens Postgres, and this
test is about the CLI's exit code, nothing else.
"""
import click.testing

from hansard.cli.main import cli


def _invoke(monkeypatch, summary):
    import web.db.fetch_portraits as fp
    monkeypatch.setattr(fp, "run", lambda dest=None, **kw: summary)
    return click.testing.CliRunner().invoke(cli, ["fetch-portraits"])


def test_skipped_pass_exits_non_zero(monkeypatch):
    result = _invoke(monkeypatch, {"skipped": "api returned no member rows",
                                   "matched": 0, "downloaded": 0, "hits": 0})
    assert result.exit_code != 0
    assert "skipped" in result.output.lower()
    assert "is_current left untouched" in result.output


def test_successful_pass_exits_zero(monkeypatch):
    result = _invoke(monkeypatch, {"skipped": None, "matched": 190,
                                   "downloaded": 190, "hits": 200,
                                   "reset": 193, "recent_true": 2,
                                   "marked_false": 1})
    assert result.exit_code == 0
