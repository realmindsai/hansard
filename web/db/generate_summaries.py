"""
Batch job: generate summary + representative_quote for speeches using Claude Haiku.

Usage:
    hansard generate-summaries [--batch-size N] [--rate-limit N] [--dry-run]

Restartable: queries WHERE summary IS NULL ORDER BY date DESC,
so killing and resuming is safe.
"""
import json
import time
import os
import anthropic
from pathlib import Path
import psycopg2.extras

MODEL = "claude-haiku-4-5-20251001"

PROMPT_TEMPLATE = """\
You are processing a Victorian Parliament speech.

Return JSON with exactly two keys:
- "summary": a 2-sentence plain-English summary of what the MP argued
- "representative_quote": the single most quotable verbatim sentence from the speech

Speech text:
<text>{speech_text}</text>"""


def parse_response(content: str) -> dict | None:
    """Parse Claude's JSON response. Returns None on any parse failure."""
    try:
        data = json.loads(content)
        if "summary" in data and "representative_quote" in data:
            return {"summary": data["summary"],
                    "representative_quote": data["representative_quote"]}
        return None
    except (json.JSONDecodeError, TypeError):
        return None


def fetch_batch(conn, batch_size: int = 100, since: str | None = None) -> list[dict]:
    """Fetch next batch of speeches without a summary, most-recent first."""
    since_clause = f"AND date >= '{since}'" if since else ""
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(f"""
            SELECT id, speaker, text, date
            FROM speeches
            WHERE summary IS NULL AND text IS NOT NULL AND LENGTH(text) > 100
            {since_clause}
            ORDER BY date DESC
            LIMIT %s
        """, [batch_size])
        return [dict(r) for r in cur.fetchall()]


def fetch_total_remaining(conn, since: str | None = None) -> int:
    since_clause = f"AND date >= '{since}'" if since else ""
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT COUNT(*) FROM speeches WHERE summary IS NULL AND text IS NOT NULL {since_clause}"
        )
        return cur.fetchone()[0]


def write_back(conn, speech_id: int, summary: str, quote: str) -> None:
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE speeches SET summary = %s, representative_quote = %s
            WHERE id = %s
        """, [summary, quote, speech_id])
    conn.commit()


# The `llm` keystore is where this host actually holds the Anthropic key (the web
# app reads it through the llm library). It is not exported to the environment,
# so a bare anthropic.Anthropic() fails under systemd with "Could not resolve
# authentication method". Resolve from the environment first, then fall back to
# that keystore, so the scheduled refresh works without copying the secret into
# a unit file.
_LLM_KEYSTORE = Path.home() / ".config/io.datasette.llm/keys.json"


def resolve_anthropic_key(keystore: Path | None = None) -> str | None:
    """Return the Anthropic API key from the environment or the llm keystore."""
    env = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
    if env:
        return env
    path = Path(keystore) if keystore is not None else _LLM_KEYSTORE
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    key = (data.get("anthropic") or "").strip() if isinstance(data, dict) else ""
    return key or None


def run(batch_size: int = 100, rate_limit: float = 10.0,
        dry_run: bool = False, since: str | None = None) -> None:
    from web.app.db import get_conn

    key = resolve_anthropic_key()
    if not key:
        raise SystemExit(
            "No Anthropic API key. Set ANTHROPIC_API_KEY or add an 'anthropic' "
            f"entry to {_LLM_KEYSTORE}."
        )
    client = anthropic.Anthropic(api_key=key)
    delay = 1.0 / rate_limit

    with get_conn() as conn:
        total = fetch_total_remaining(conn, since=since)
        scope = f" (since {since})" if since else ""
        print(f"Speeches remaining{scope}: {total}")

        if dry_run:
            batch = fetch_batch(conn, batch_size=min(batch_size, 10), since=since)
            for speech in batch:
                print(f"[dry-run] Would process speech {speech['id']} "
                      f"({speech['date']}, {speech['speaker']})")
            print(f"[dry-run] Would process {total} speeches total")
            return

        processed = 0
        while True:
            batch = fetch_batch(conn, batch_size, since=since)
            if not batch:
                break
            for speech in batch:
                prompt = PROMPT_TEMPLATE.format(speech_text=speech["text"][:4000])
                try:
                    message = client.messages.create(
                        model=MODEL,
                        max_tokens=512,
                        messages=[{"role": "user", "content": prompt}],
                    )
                    content = message.content[0].text
                    parsed = parse_response(content)
                    if parsed:
                        write_back(conn, speech["id"],
                                   parsed["summary"],
                                   parsed["representative_quote"])
                    else:
                        print(f"  WARN: unparseable response for speech {speech['id']}")
                except Exception as e:
                    print(f"  ERROR: speech {speech['id']}: {e}")

                processed += 1
                if processed % 100 == 0:
                    print(f"processed {processed}/{total} speeches")
                time.sleep(delay)

    print(f"Done. Processed {processed} speeches.")
