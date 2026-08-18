"""Restore paragraph structure to speeches.text from the cached detail HTML.

hansard-klo. The extract joined the source's real <p> elements with a single
space and then collapsed all whitespace, so the corpus holds 100,517 speeches
with zero newlines between them — the longest a single 322,876-character slab.
parser.py now preserves those breaks; this replays the fix over rows already
stored.

Nothing is fetched. The detail cache is complete (100,517 files, exactly 1:1
with speeches), so this re-parses local HTML and never touches the Vic
Parliament API — which also means it is safe to run from the dev box, unlike a
re-extraction.

Embeddings are NOT invalidated: web/db/embed.chunk_text collapses whitespace
before tokenising, so chunk boundaries and the stored vectors are unchanged.
chunks.tsv is a generated column and to_tsvector ignores whitespace, so keyword
search is unaffected too. This is a display-layer fix all the way down.

    uv run python scripts/backfill_paragraphs.py --dry-run
    uv run python scripts/backfill_paragraphs.py

Every row passes is_whitespace_only_change before it is written. A re-parse that
would alter a single word is refused and reported, never applied — this is a
verbatim record and a backfill that edits it is worse than the bug it fixes.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import click
import psycopg2

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from hansard.extract.parser import parse_detail_page  # noqa: E402

DEFAULT_CACHE = Path(
    os.environ.get("HANSARD_CACHE_DIR", "/tank/code/hansard/hansard_cache"))
DEFAULT_DSN = os.environ.get(
    "HANSARD_PG_DSN",
    "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev")

_CACHE_PATH = re.compile(r"detail/(\d{4}-\d{2}-\d{2})/(\d+)\.html$")


def cache_target(path: str | Path) -> tuple[str, int] | None:
    """Map a cached detail path to the (date, sequence_id) it belongs to.

    Cache keys are written as ``detail/<iso>/<sequence_id:03d>.html`` by
    orchestrator.py, and speeches are keyed on (date, sequence_id), so the
    filename is the join. Returns None for anything that is not a detail page.
    """
    match = _CACHE_PATH.search(str(path))
    if not match:
        return None
    return match.group(1), int(match.group(2))


def is_whitespace_only_change(old: str, new: str) -> bool:
    """True when `new` differs from `old` in whitespace alone.

    The fidelity gate for the whole backfill. Compares the two with every
    whitespace character removed — str.split() treats NBSP and other Unicode
    spaces as whitespace, so those normalise too. An empty re-parse is refused
    outright: a parser that returns nothing must never blank a stored speech.
    """
    if not new.strip():
        return False
    return "".join(new.split()) == "".join(old.split())


def iter_detail_files(cache_dir: Path):
    """Yield every cached detail page, oldest sitting day first."""
    root = Path(cache_dir) / "detail"
    for day in sorted(root.iterdir()) if root.is_dir() else []:
        if day.is_dir():
            yield from sorted(day.glob("*.html"))


@click.command()
@click.option("--cache-dir", default=str(DEFAULT_CACHE), show_default=True)
@click.option("--dsn", default=DEFAULT_DSN)
@click.option("--dry-run", is_flag=True, help="Report what would change; write nothing.")
@click.option("--limit", type=int, default=0, help="Stop after N files (for smoke runs).")
def main(cache_dir: str, dsn: str, dry_run: bool, limit: int) -> None:
    conn = psycopg2.connect(dsn)
    scanned = updated = unchanged = missing = refused = 0
    refusals: list[tuple[str, int]] = []

    with conn:
        with conn.cursor() as cur:
            for path in iter_detail_files(Path(cache_dir)):
                target = cache_target(path)
                if target is None:
                    continue
                date, sequence_id = target
                scanned += 1

                cur.execute(
                    "SELECT id, text FROM speeches WHERE date = %s AND sequence_id = %s",
                    [date, sequence_id])
                row = cur.fetchone()
                if row is None:
                    missing += 1
                    continue
                speech_id, stored = row

                body = parse_detail_page(
                    path.read_text("utf-8", errors="replace")).body_text
                if body == stored:
                    unchanged += 1
                elif not is_whitespace_only_change(stored, body):
                    refused += 1
                    refusals.append((date, sequence_id))
                elif not dry_run:
                    cur.execute("UPDATE speeches SET text = %s WHERE id = %s",
                                [body, speech_id])
                    updated += 1
                else:
                    updated += 1

                if scanned % 5000 == 0:
                    click.echo(f"  {scanned} scanned, {updated} to update, "
                               f"{refused} refused", err=True)
                if limit and scanned >= limit:
                    break

    verb = "would update" if dry_run else "updated"
    click.echo(f"scanned {scanned}; {verb} {updated}; unchanged {unchanged}; "
               f"no matching row {missing}; refused {refused}")
    if refusals:
        click.echo("REFUSED (re-parse altered more than whitespace):", err=True)
        for date, sequence_id in refusals[:20]:
            click.echo(f"  {date} seq {sequence_id}", err=True)
        if len(refusals) > 20:
            click.echo(f"  … and {len(refusals) - 20} more", err=True)
    conn.close()


if __name__ == "__main__":
    main()
