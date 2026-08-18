"""
Chunk speeches and store BGE embeddings in the chunks table.

Usage:
    uv run python web/db/embed.py [--limit N]

Defaults:
    --limit   None  (process all speeches)

Environment:
    HANSARD_PG_DSN  Postgres DSN (falls back to dev default)
"""

import json
import os
import re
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
    # Collapse whitespace before tokenising (hansard-klo). speeches.text now
    # carries the paragraph structure the source had, but chunking is
    # token-based: letting "\n\n" reach the encoder would shift every boundary
    # and invalidate all ~156k stored embeddings for a change that only affects
    # display. Retrieval is unharmed — chunks.tsv is generated from chunk_text
    # and to_tsvector ignores whitespace either way.
    text = re.sub(r"\s+", " ", text).strip()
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
@click.option(
    "--where",
    default=None,
    type=str,
    help="Optional SQL WHERE clause body, e.g. \"source_method = 'api'\". "
         "Internal CLI — no SQL injection guard.",
)
def embed(limit: int | None, where: str | None) -> None:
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
        where_clause = f"WHERE {where}" if where else ""
        limit_clause = f"LIMIT {limit}" if limit is not None else ""
        pg_cur.execute(
            f"""
            SELECT id, text, speaker, date, section_header, filename
            FROM speeches
            {where_clause}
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
        # Delete ALL chunks for the speech_ids we're about to re-embed,
        # ONCE up-front. Earlier versions of this script did the DELETE inside
        # the per-batch loop, which clobbered earlier batches' inserts whenever
        # a speech's chunks spanned multiple batches — long debates lost up to
        # 90% of their chunks. Doing it once here is correct.
        # ------------------------------------------------------------------
        all_speech_ids = sorted({c["speech_id"] for c in all_chunks})
        click.echo(f"Deleting existing chunks for {len(all_speech_ids):,} speech_ids …")
        # Delete in slabs to keep the IN list bounded.
        for slab_start in range(0, len(all_speech_ids), 1000):
            slab = all_speech_ids[slab_start: slab_start + 1000]
            pg_cur.execute("DELETE FROM chunks WHERE speech_id = ANY(%s)", (slab,))
        pg_conn.commit()

        # ------------------------------------------------------------------
        # Embed in batches of EMBED_BATCH; commit every COMMIT_EVERY batches
        # so a BGE failure loses at most COMMIT_EVERY * EMBED_BATCH chunks
        # of work rather than all of them. No DELETE inside the loop — see
        # the bug history above.
        # ------------------------------------------------------------------
        inserted = 0
        batch_num = 0
        total_batches = (total_chunks + EMBED_BATCH - 1) // EMBED_BATCH

        with httpx.Client() as client:
            for batch_start in range(0, total_chunks, EMBED_BATCH):
                batch = all_chunks[batch_start: batch_start + EMBED_BATCH]
                texts = [c["chunk_text"] for c in batch]

                # Raises on failure — no partial commit yet, so nothing is lost.
                embeddings = embed_batch(texts, client)

                rows = [
                    (
                        c["speech_id"],
                        c["chunk_index"],
                        c["chunk_text"],
                        f"[{','.join(str(v) for v in emb)}]",
                        json.dumps(c["metadata"], default=str),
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

                pct = inserted / total_chunks * 100
                elapsed = time.monotonic() - start
                click.echo(
                    f"  batch {batch_num:4d}/{total_batches} | inserted {inserted:>7,} / {total_chunks:,}"
                    f" ({pct:.1f}%) | {elapsed:.1f}s"
                )

                if batch_num % COMMIT_EVERY == 0:
                    pg_conn.commit()

        # Final commit for any remainder
        pg_conn.commit()

        elapsed = time.monotonic() - start
        click.echo(f"\nDone. Inserted {inserted:,} chunks in {elapsed:.1f}s.")

    except Exception:
        pg_conn.rollback()
        raise
    finally:
        pg_cur.close()
        pg_conn.close()


if __name__ == "__main__":
    embed()
