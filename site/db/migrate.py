"""
Migrate SQLite texts table → Postgres speeches + speakers tables.

Usage:
    uv run python site/db/migrate.py [--sqlite-path PATH] [--batch-size N]

Defaults:
    --sqlite-path  parliament_hansard.db
    --batch-size   5000
"""

import os
import sqlite3
import sys
import time

import click
import psycopg2
import psycopg2.extras

POSTGRES_DSN = os.environ.get(
    "HANSARD_PG_DSN",
    "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev"
)

SQLITE_COLS = [
    "text",
    "current_speaker",
    "date",
    "section_header",
    "page_header",
    "filename",
    "page_no",
    "sequence_id",
    "label",
    "external_page",
]

INSERT_SPEECH_SQL = """
INSERT INTO speeches
    (text, speaker, date, section_header, page_header,
     filename, page_no, sequence_id, label, external_page)
VALUES %s
"""

BUILD_SPEAKERS_SQL = """
INSERT INTO speakers (name, first_seen, last_seen, speech_count)
SELECT
    lower(trim(speaker))  AS name,
    min(date)             AS first_seen,
    max(date)             AS last_seen,
    count(*)              AS speech_count
FROM speeches
WHERE speaker IS NOT NULL
  AND trim(speaker) <> ''
GROUP BY lower(trim(speaker))
ON CONFLICT (name) DO UPDATE
    SET first_seen   = EXCLUDED.first_seen,
        last_seen    = EXCLUDED.last_seen,
        speech_count = EXCLUDED.speech_count
"""


@click.command()
@click.option(
    "--sqlite-path",
    default="parliament_hansard.db",
    show_default=True,
    help="Path to the SQLite database.",
)
@click.option(
    "--batch-size",
    default=5000,
    show_default=True,
    type=int,
    help="Rows per INSERT batch.",
)
def migrate(sqlite_path: str, batch_size: int) -> None:
    """Migrate texts from SQLite to Postgres speeches + speakers."""

    start = time.monotonic()

    # ------------------------------------------------------------------
    # Connect
    # ------------------------------------------------------------------
    click.echo(f"Connecting to SQLite: {sqlite_path}")
    sqlite_conn = sqlite3.connect(sqlite_path)
    sqlite_conn.row_factory = sqlite3.Row

    click.echo("Connecting to Postgres …")
    pg_conn = psycopg2.connect(POSTGRES_DSN)
    pg_conn.autocommit = False
    pg_cur = pg_conn.cursor()

    try:
        # ------------------------------------------------------------------
        # TRUNCATE (cascade clears chunks too)
        # ------------------------------------------------------------------
        click.echo("Truncating speeches, speakers, chunks (CASCADE) …")
        pg_cur.execute("TRUNCATE TABLE speeches, speakers, chunks CASCADE")
        pg_conn.commit()

        # ------------------------------------------------------------------
        # Count source rows
        # ------------------------------------------------------------------
        total_rows: int = sqlite_conn.execute("SELECT count(*) FROM texts").fetchone()[0]
        click.echo(f"Source rows in SQLite texts: {total_rows:,}")

        # ------------------------------------------------------------------
        # Migrate in batches
        # ------------------------------------------------------------------
        col_list = ", ".join(SQLITE_COLS)
        select_sql = f"SELECT {col_list} FROM texts ORDER BY rowid"

        sqlite_cur = sqlite_conn.execute(select_sql)
        inserted = 0
        batch_num = 0

        while True:
            rows = sqlite_cur.fetchmany(batch_size)
            if not rows:
                break

            batch_num += 1
            # Map: current_speaker → speaker (second column)
            values = [
                (
                    row["text"],
                    row["current_speaker"],  # → speaker
                    row["date"],
                    row["section_header"],
                    row["page_header"],
                    row["filename"],
                    row["page_no"],
                    row["sequence_id"],
                    row["label"],
                    row["external_page"],
                )
                for row in rows
            ]

            psycopg2.extras.execute_values(pg_cur, INSERT_SPEECH_SQL, values)
            inserted += len(values)
            pg_conn.commit()

            pct = inserted / total_rows * 100
            click.echo(
                f"  batch {batch_num:4d} | inserted {inserted:>9,} / {total_rows:,} ({pct:.1f}%)"
            )

        click.echo(f"\nAll {inserted:,} speech rows migrated.")

        # ------------------------------------------------------------------
        # Build speakers
        # ------------------------------------------------------------------
        pg_cur.execute("SELECT count(*) FROM speeches WHERE speaker IS NULL OR trim(speaker) = ''")
        null_count = pg_cur.fetchone()[0]
        if null_count:
            click.echo(f"  Warning: {null_count:,} speeches have no speaker (excluded from speakers table)")

        click.echo("Building speakers table via INSERT … SELECT …")
        pg_cur.execute(BUILD_SPEAKERS_SQL)
        pg_conn.commit()

        # ------------------------------------------------------------------
        # Final counts
        # ------------------------------------------------------------------
        pg_cur.execute("SELECT count(*) FROM speeches")
        speeches_count: int = pg_cur.fetchone()[0]

        pg_cur.execute("SELECT count(*) FROM speakers")
        speakers_count: int = pg_cur.fetchone()[0]

        elapsed = time.monotonic() - start
        click.echo(f"\nFinal row counts:")
        click.echo(f"  speeches : {speeches_count:>9,}")
        click.echo(f"  speakers : {speakers_count:>9,}")
        click.echo(f"\nCompleted in {elapsed:.1f}s")

        pg_cur.close()
    except Exception:
        pg_conn.rollback()
        raise
    finally:
        sqlite_conn.close()
        pg_conn.close()


if __name__ == "__main__":
    migrate()
