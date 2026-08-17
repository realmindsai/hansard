"""
Batch job: generate summary + representative_quote for speeches using Claude Haiku.

Usage:
    hansard generate-summaries [--batch-size N] [--rate-limit N] [--dry-run]

Restartable: queries WHERE summary IS NULL ORDER BY date DESC,
so killing and resuming is safe.
"""
import json
import re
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


# Ask the API to constrain the response shape rather than relying on the prompt.
# Without this the model returns its JSON inside a ```json fence, json.loads
# rejects it, and the job logs "unparseable" for every paid call while writing
# nothing (which is exactly what happened on the first scheduled run).
SUMMARY_SCHEMA = {
    "format": {
        "type": "json_schema",
        "schema": {
            "type": "object",
            "properties": {
                "summary": {"type": "string"},
                "representative_quote": {"type": "string"},
            },
            "required": ["summary", "representative_quote"],
            "additionalProperties": False,
        },
    }
}


def _json_candidates(content: str):
    """Yield progressively more forgiving readings of a model response."""
    text = content.strip()
    yield text
    # ```json ... ``` or a bare ``` ... ``` fence
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        yield fenced.group(1).strip()
    # First {...} block, for a response with surrounding prose
    braced = re.search(r"\{.*\}", text, re.DOTALL)
    if braced:
        yield braced.group(0)


def parse_response(content: str) -> dict | None:
    """Parse the model's JSON response. Returns None on any parse failure.

    Tolerates a markdown fence and surrounding prose: the request asks for
    structured output, but a parser that only accepted bare JSON silently
    discarded every response the one time that guarantee was missing.
    """
    if not content:
        return None
    for candidate in _json_candidates(content):
        try:
            data = json.loads(candidate)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(data, dict) and "summary" in data and "representative_quote" in data:
            return {"summary": data["summary"],
                    "representative_quote": data["representative_quote"]}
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
                        output_config=SUMMARY_SCHEMA,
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
