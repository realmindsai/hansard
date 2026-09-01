"""hansard <subcommand> CLI."""
from __future__ import annotations

import logging
import os
import sys
from datetime import date, datetime
from pathlib import Path

import click

from hansard.extract.client import HansardClient, TokenBucket
from hansard.extract.orchestrator import extract_one_day, extract_range
from hansard.extract.store import open_db


def _parse_date(s: str) -> date:
    if s == "today":
        return date.today()
    return datetime.strptime(s, "%Y-%m-%d").date()


@click.group()
@click.option("--cache-dir", default=lambda: os.environ.get("HANSARD_CACHE_DIR", "/tank/hansard_cache"),
              show_default=True, type=click.Path(path_type=Path))
@click.option("--rate", default=5.0, show_default=True, help="HTTP requests per second cap.")
@click.option("--workers", default=5, show_default=True, help="Concurrent detail fetches.")
@click.option("--verbose", "-v", is_flag=True)
@click.pass_context
def cli(ctx, cache_dir, rate, workers, verbose):
    """Hansard pipeline CLI."""
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    ctx.ensure_object(dict)
    ctx.obj["cache_dir"] = cache_dir
    ctx.obj["rate"] = rate
    ctx.obj["workers"] = workers


@cli.command()
@click.option("--since", required=True, callback=lambda c, p, v: _parse_date(v))
@click.option("--end", default="today", callback=lambda c, p, v: _parse_date(v))
@click.option("--batch-size", default=100, show_default=True)
@click.option("--dry-run-no-write", is_flag=True, help="Enumerate + parse but skip Postgres writes.")
@click.pass_context
def extract(ctx, since, end, batch_size, dry_run_no_write):
    """Extract speeches from the API into Postgres for the given date range."""
    min_parse_rate = float(os.environ.get("HANSARD_MIN_PARSE_RATE", "0.8"))

    halve_signal = {"halved": False}
    def on_throttle():
        if not halve_signal["halved"]:
            halve_signal["halved"] = True
            click.echo("WARNING: 429 received — halving worker count for the rest of the run", err=True)
            ctx.obj["workers"] = max(1, ctx.obj["workers"] // 2)

    client = HansardClient(
        cache_dir=ctx.obj["cache_dir"],
        rate=TokenBucket(rate_per_sec=ctx.obj["rate"]),
        on_throttle=on_throttle,
    )

    if dry_run_no_write:
        from hansard.extract.dry_run import NoopConn
        click.echo("dry-run: enumerating + parsing, NO Postgres writes")
        conn = NoopConn()
        out = extract_range(
            client=client, conn=conn, since=since, until=end,
            batch_size=batch_size, detail_workers=ctx.obj["workers"],
            min_parse_rate=min_parse_rate,
        )
        total_speeches = sum(out.values())
        click.echo(f"dry-run done: {len(out)} days enumerated, {total_speeches} speeches parsed (none written)")
        sys.exit(0)

    with open_db() as conn:
        out = extract_range(
            client=client, conn=conn, since=since, until=end,
            batch_size=batch_size, detail_workers=ctx.obj["workers"],
            min_parse_rate=min_parse_rate,
        )
        # Caller-owned commit per the store contract.
        conn.commit()
    total_speeches = sum(out.values())
    click.echo(f"done: {len(out)} days extracted, {total_speeches} speeches")


@cli.command("reset-day")
@click.argument("sitting_date", type=str)
@click.pass_context
def reset_day(ctx, sitting_date: str):
    """Invalidate cache and extraction_log entry for one day so it re-extracts.

    Note: chunks deletes cascade via the chunks_speech_id_fkey ON DELETE CASCADE.
    """
    d = _parse_date(sitting_date)
    client = HansardClient(cache_dir=ctx.obj["cache_dir"], offline=True)
    client.invalidate_date(d)
    with open_db() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM extraction_log WHERE sitting_date = %s", (d,))
            cur.execute("DELETE FROM speeches WHERE date = %s AND source_method = 'api'", (d,))
        conn.commit()
    click.echo(f"reset {d}: cache + extraction_log + speeches cleared")


@cli.command()
@click.pass_context
def verify(ctx):
    """Print extraction-log summary: counts by completion status."""
    with open_db() as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT
                count(*) FILTER (WHERE completed = true) AS done,
                count(*) FILTER (WHERE completed = false) AS pending,
                sum(speech_count) FILTER (WHERE completed = true) AS total_speeches
            FROM extraction_log
        """)
        done, pending, total_speeches = cur.fetchone()
    click.echo(f"completed days: {done}")
    click.echo(f"pending days:   {pending}")
    click.echo(f"total speeches: {total_speeches or 0}")


@cli.command("scrape-electorates")
@click.option("--dry-run", is_flag=True)
def scrape_electorates_cmd(dry_run):
    """Fetch electorate data from Parliament of Victoria and update speakers table."""
    import sys
    from pathlib import Path
    # web/ is not an installed package — add repo root so the import resolves
    # whether invoked via `uv run hansard` or the installed entrypoint.
    repo_root = str(Path(__file__).resolve().parents[3])
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    from web.db.scrape_electorates import run
    run(dry_run=dry_run)


@cli.command("generate-summaries")
@click.option("--batch-size", default=100, show_default=True)
@click.option("--rate-limit", default=10.0, show_default=True,
              help="Max API requests per second")
@click.option("--since", default=None, help="Only process speeches on or after this date (YYYY-MM-DD)")
@click.option("--dry-run", is_flag=True)
def generate_summaries_cmd(batch_size, rate_limit, since, dry_run):
    """Generate AI summary + representative_quote for speeches using Claude Haiku."""
    import sys
    from pathlib import Path
    repo_root = str(Path(__file__).resolve().parents[3])
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    from web.db.generate_summaries import run
    run(batch_size=batch_size, rate_limit=rate_limit, since=since, dry_run=dry_run)


@cli.command("rebuild-speakers")
@click.pass_context
def rebuild_speakers_cmd(ctx):
    """Recompute speeches.speaker_key, then rebuild speakers + speaker_parties.

    Run after any extraction. Merges spelling variants of one member onto a
    canonical identity and rewrites the party timeline (see hansard.names).
    """
    import psycopg2
    from psycopg2.extras import execute_values
    from hansard.names import canonical_key
    from hansard.extract.store import rebuild_speakers

    dsn = os.environ.get(
        "HANSARD_PG_DSN",
        "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev",
    )
    conn = psycopg2.connect(dsn)
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT DISTINCT trim(speaker) FROM speeches
                WHERE speaker IS NOT NULL AND trim(speaker) <> ''
            """)
            raw_names = [r[0] for r in cur.fetchall()]

            # One UPDATE joined against a VALUES list, not one statement per
            # spelling: trim(speaker) is not indexed, so ~200 separate UPDATEs
            # meant ~200 sequential scans of 100k rows. This runs nightly.
            if raw_names:
                mapping = [(raw, canonical_key(raw)) for raw in raw_names]
                execute_values(
                    cur,
                    """
                    UPDATE speeches s SET speaker_key = m.key
                    FROM (VALUES %s) AS m(raw, key)
                    WHERE trim(s.speaker) = m.raw
                      AND s.speaker_key IS DISTINCT FROM m.key
                    """,
                    mapping,
                )
                updated = cur.rowcount
            else:
                updated = 0
        click.echo(f"speaker_key: {len(raw_names)} spellings, {updated} speech rows updated")

        n = rebuild_speakers(conn)
        conn.commit()
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM speaker_parties")
            n_parties = cur.fetchone()[0]
        click.echo(f"speakers: {n} canonical members, {n_parties} party-timeline rows")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@cli.command("mine-roles")
def mine_roles_cmd():
    """Rebuild speaker_roles + clean electorates from speech preambles.

    Run after rebuild-speakers — depends on speeches.speaker_key already
    being populated by that command's canonical_key sweep.
    """
    import psycopg2
    from hansard.extract.store import rebuild_roles

    dsn = os.environ.get(
        "HANSARD_PG_DSN",
        "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev",
    )
    conn = psycopg2.connect(dsn)
    try:
        n = rebuild_roles(conn)
        conn.commit()
        click.echo(f"speaker_roles rebuilt: {n} rows")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@cli.command("fetch-portraits")
@click.option("--dest", default=None, type=click.Path(path_type=Path),
              help="Directory to write portrait JPGs into (default web/app/static/portraits/).")
def fetch_portraits_cmd(dest):
    """Fetch current-member portraits, is_current, and pov_url from the Parliament API.

    Run after rebuild-speakers — matching depends on speakers.name existing.
    Never hotlinks; per-member failures (missing image field, download error)
    are logged and skipped, not fatal to the run.
    """
    import sys
    from pathlib import Path as _Path
    repo_root = str(_Path(__file__).resolve().parents[3])
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    from web.db.fetch_portraits import run
    summary = run(dest=dest)
    if summary and summary.get("skipped"):
        # Exit non-zero so the refresh script's notify_failure fires. The
        # stage is already non-fatal there, so this surfaces as a Slack alert
        # without killing the night's run — the alternative is a permanently
        # broken members API silently freezing is_current for months.
        raise click.ClickException(
            f"fetch-portraits skipped: {summary['skipped']} — is_current left "
            "untouched; check the members API response shape")


@cli.command()
@click.option("--json", "as_json", is_flag=True, help="Emit the report as one JSON object.")
def status(as_json):
    """Report whole-system state in layer order: record, derived, refresh, storage.

    Reports, never judges (exit 0 = reported, 2 = DB unreachable; never 1 —
    invariant judgement is `hansard doctor`'s job). Check this before
    journalctl: it answers "is the corpus current, is anything backlogged,
    did last night's refresh go green" in one call.
    """
    import json as _json
    import psycopg2
    from hansard.status import collect_status, render_status

    try:
        with open_db() as conn:
            report = collect_status(conn)
    except psycopg2.Error as exc:
        click.echo(f"status: cannot report — {str(exc).strip()}", err=True)
        sys.exit(2)
    click.echo(_json.dumps(report, indent=2) if as_json else render_status(report))


@cli.command()
@click.option("--json", "as_json", is_flag=True, help="Emit the report as one JSON object.")
def doctor(as_json):
    """Run the data-invariant checks; exit 0 all pass, 1 violation, 2 no DB.

    Each check is the executable form of a rule that used to live as prose
    (see src/hansard/doctor.py). Read-only. A skipped check (precondition
    absent, e.g. sparse scratch DB) is not a failure.
    """
    import json as _json
    import psycopg2
    from hansard.doctor import exit_code_for, render_doctor, run_checks

    try:
        with open_db() as conn:
            report = run_checks(conn)
    except psycopg2.Error as exc:
        click.echo(f"doctor: cannot check — {str(exc).strip()}", err=True)
        sys.exit(2)
    click.echo(_json.dumps(report, indent=2) if as_json else render_doctor(report))
    sys.exit(exit_code_for(report))


def log_stage_upsert(conn, run_id: str, stage: str, started_at: str,
                     finished_at: str | None = None, exit_code: int | None = None,
                     detail: str | None = None) -> None:
    """Upsert one (run, stage) ledger row; caller owns commit.

    Called twice per stage by scripts/refresh_corpus.sh — at start (no exit
    yet) and at finish. The second call fills finished_at/exit_code/detail
    but never clobbers the original started_at.
    """
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO refresh_runs (run_id, stage, started_at, finished_at, exit_code, detail)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (run_id, stage) DO UPDATE SET
                finished_at = COALESCE(EXCLUDED.finished_at, refresh_runs.finished_at),
                exit_code   = COALESCE(EXCLUDED.exit_code,   refresh_runs.exit_code),
                detail      = COALESCE(EXCLUDED.detail,      refresh_runs.detail)
        """, (run_id, stage, started_at, finished_at, exit_code, detail))


@cli.command("log-stage")
@click.argument("run_id")
@click.argument("stage")
@click.option("--started-at", required=True, help="ISO timestamp (stage start).")
@click.option("--finished-at", default=None, help="ISO timestamp (stage end).")
@click.option("--exit-code", default=None, type=int)
@click.option("--detail", default=None)
def log_stage_cmd(run_id, stage, started_at, finished_at, exit_code, detail):
    """Record one refresh stage in the refresh_runs ledger (upsert).

    The refresh script wraps every call in `|| log ...` — a ledger write
    failing must never break the refresh itself.
    """
    with open_db() as conn:
        log_stage_upsert(conn, run_id, stage, started_at,
                         finished_at=finished_at, exit_code=exit_code,
                         detail=detail)
        conn.commit()
    click.echo(f"logged {run_id} / {stage}"
               + (f" exit={exit_code}" if exit_code is not None else " (started)"))


@cli.command("mine-interjections")
def mine_interjections_cmd():
    """Rebuild interjections by mining speech text.

    Run after rebuild-speakers — depends on speeches.speaker_key already
    being populated by that command's canonical_key sweep.
    """
    import psycopg2
    from hansard.extract.store import rebuild_interjections

    dsn = os.environ.get(
        "HANSARD_PG_DSN",
        "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev",
    )
    conn = psycopg2.connect(dsn)
    try:
        n = rebuild_interjections(conn)
        conn.commit()
        click.echo(f"interjections rebuilt: {n} rows")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    cli()
