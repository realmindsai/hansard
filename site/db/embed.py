"""
Chunk speeches and store BGE embeddings in the chunks table.

Usage:
    uv run python site/db/embed.py [--limit N]

Defaults:
    --limit   None  (process all speeches)

Environment:
    HANSARD_PG_DSN  Postgres DSN (falls back to dev default)
"""

import json
import os
import time

import click
import httpx
import psycopg2
import psycopg2.extras
import tiktoken

POSTGRES_DSN = os.environ.get(
    "HANSARD_PG_DSN",
    "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev",
)

EMBED_URL = "http://localhost:8080/v1/embeddings"
EMBED_MODEL = "bge-large-en-v1.5"
EMBED_BATCH = 32
COMMIT_EVERY = 10  # batches


def chunk_text(text: str, enc) -> list[str]:
    tokens = enc.encode(text)
    chunks, start = [], 0
    while start < len(tokens):
        end = min(start + 512, len(tokens))
        chunks.append(enc.decode(tokens[start:end]))
        if end == len(tokens):
            break
        start = end - 50
    return chunks or [text]


def embed_batch(texts: list[str], client: httpx.Client) -> list[list[float]]:
    """Call the BGE embedding endpoint and return a list of embedding vectors."""
    response = client.post(
        EMBED_URL,
        json={"model": EMBED_MODEL, "input": texts},
        timeout=60.0,
    )
    response.raise_for_status()
    data = response.json()
    # OpenAI-compatible response: data["data"] is list of {"embedding": [...]}
    return [item["embedding"] for item in data["data"]]


@click.command()
@click.option(
    "--limit",
    default=None,
    type=int,
    show_default=True,
    help="Number of speeches to process (default: all).",
)
def embed(limit: int | None) -> None:
    """Chunk speeches and store BGE embeddings in the chunks table."""

    start = time.monotonic()

    click.echo("Connecting to Postgres …")
    pg_conn = psycopg2.connect(POSTGRES_DSN)
    pg_conn.autocommit = False
    pg_cur = pg_conn.cursor()

    try:
        # ------------------------------------------------------------------
        # Load speeches
        # ------------------------------------------------------------------
        limit_clause = f"LIMIT {limit}" if limit is not None else ""
        pg_cur.execute(
            f"""
            SELECT id, text, speaker, date, section_header, filename
            FROM speeches
            ORDER BY id
            {limit_clause}
            """
        )
        speeches = pg_cur.fetchall()
        click.echo(f"Fetched {len(speeches):,} speeches to embed.")

        if not speeches:
            click.echo("Nothing to do — speeches table is empty.")
            return

        # ------------------------------------------------------------------
        # Delete existing chunks for these speech_ids (idempotent)
        # ------------------------------------------------------------------
        speech_ids = [row[0] for row in speeches]
        click.echo(f"Deleting existing chunks for {len(speech_ids):,} speech IDs …")
        pg_cur.execute(
            "DELETE FROM chunks WHERE speech_id = ANY(%s)",
            (speech_ids,),
        )
        pg_conn.commit()

        # ------------------------------------------------------------------
        # Chunk all speeches
        # ------------------------------------------------------------------
        enc = tiktoken.get_encoding("cl100k_base")
        click.echo("Chunking speeches …")

        all_chunks: list[dict] = []
        for speech_id, text, speaker, date, section_header, filename in speeches:
            if not text or not text.strip():
                continue
            for idx, chunk in enumerate(chunk_text(text, enc)):
                all_chunks.append(
                    {
                        "speech_id": speech_id,
                        "chunk_index": idx,
                        "chunk_text": chunk,
                        "metadata": {
                            "speaker": speaker,
                            "date": date,
                            "section_header": section_header,
                            "filename": filename,
                        },
                    }
                )

        total_chunks = len(all_chunks)
        click.echo(f"Total chunks to embed: {total_chunks:,}")

        if not total_chunks:
            click.echo("No chunks produced — all speeches may have been empty.")
            return

        # ------------------------------------------------------------------
        # Embed in batches of EMBED_BATCH, insert, commit every COMMIT_EVERY
        # ------------------------------------------------------------------
        inserted = 0
        batch_num = 0

        with httpx.Client() as client:
            for batch_start in range(0, total_chunks, EMBED_BATCH):
                batch = all_chunks[batch_start: batch_start + EMBED_BATCH]
                texts = [c["chunk_text"] for c in batch]

                embeddings = embed_batch(texts, client)

                rows = [
                    (
                        c["speech_id"],
                        c["chunk_index"],
                        c["chunk_text"],
                        f"[{','.join(str(v) for v in emb)}]",
                        json.dumps(c["metadata"]),
                    )
                    for c, emb in zip(batch, embeddings)
                ]

                psycopg2.extras.execute_values(
                    pg_cur,
                    """
                    INSERT INTO chunks (speech_id, chunk_index, chunk_text, embedding, metadata)
                    VALUES %s
                    """,
                    rows,
                )
                inserted += len(rows)
                batch_num += 1

                if batch_num % COMMIT_EVERY == 0:
                    pg_conn.commit()
                    pct = inserted / total_chunks * 100
                    elapsed = time.monotonic() - start
                    click.echo(
                        f"  batch {batch_num:4d} | inserted {inserted:>7,} / {total_chunks:,}"
                        f" ({pct:.1f}%) | {elapsed:.1f}s"
                    )

        # Final commit for any remainder
        pg_conn.commit()

        elapsed = time.monotonic() - start
        click.echo(f"\nDone. Inserted {inserted:,} chunks in {elapsed:.1f}s.")
        pg_cur.close()

    except Exception:
        pg_conn.rollback()
        raise
    finally:
        pg_conn.close()


if __name__ == "__main__":
    embed()
