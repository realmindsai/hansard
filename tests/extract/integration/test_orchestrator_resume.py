"""Resume semantics: completed days are skipped on re-run."""
from datetime import date

from hansard.extract.client import HansardClient
from hansard.extract.orchestrator import extract_range
from hansard.extract.store import log_attempt_completed


def test_resume_skips_completed(tmp_path, conn):
    """If extraction_log marks a date completed, extract_range MUST skip it."""
    log_attempt_completed(conn, date(2099, 8, 14), speech_count=42, detail_fetched=42)
    client = HansardClient(cache_dir=tmp_path / "cache", offline=True, sleep_s=0)
    out = extract_range(client=client, conn=conn,
                        since=date(2099, 8, 14), until=date(2099, 8, 14))
    assert out == {}, f"completed day must not be re-extracted; got {out}"
