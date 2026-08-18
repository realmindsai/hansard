"""Cache for /ask answers (hansard-rv9).

The Ask page was a shell: a GET with ?q=... rendered no answer of its own and
fired a POST from an inline script on every load. A back-navigation is a page
load, so revisiting an answered question re-embedded the query, re-ran retrieval
and bought another LLM answer. Three consequences beyond the wait: the answer
could come back differently worded than the one just read, the rate limiter could
reject the involuntary repeat and replace a good answer with an error, and every
shared link cost a fresh generation for each person who opened it.

Caching server-side rather than in sessionStorage is deliberate. For a civic
record, two people following the same /ask?q=... link should see the same answer
with the same citations — an answer that changes between readers is not citable.

Answers are keyed on (normalised question, corpus fingerprint), so new speeches
retire the cache instead of serving an answer that predates the evidence.
"""
from __future__ import annotations

import re

from markupsafe import Markup, escape

_WHITESPACE = re.compile(r"\s+")
_CITATION = re.compile(r"\[(\d{1,3})\]")


def normalise_question(question: str | None, speaker_key: str | None = None) -> str:
    """Key form of a question: trimmed, whitespace-collapsed, casefolded.

    Deliberately conservative — punctuation is left alone. Stripping a trailing
    "?" would merge questions the user may have meant differently, and the cost
    of a cache miss is one generation, whereas a wrong hit shows someone an
    answer to a question they did not ask.

    When `speaker_key` is given, the question is scoped to one member — the
    same question asked unscoped and scoped to a member is a different answer
    (different retrieved excerpts), so it must not share a cache key. The
    scope is prefixed rather than appended so a scoped and unscoped key can
    never collide via string concatenation of the question text itself.

    The prefix is uppercase ("SPEAKER::") deliberately: `base` (and every
    unscoped key) is casefolded, so it can never contain an uppercase
    character. That makes an unscoped question forging a scoped key
    impossible — no user input can casefold to something starting with
    "SPEAKER::", whereas a lowercase "speaker:" prefix could be typed
    verbatim into an unscoped question and collide.
    """
    if not question:
        return ""
    base = _WHITESPACE.sub(" ", question).strip().casefold()
    if not base:
        return ""
    return f"SPEAKER::{speaker_key}|{base}" if speaker_key else base


def corpus_fingerprint_sql() -> str:
    """SQL returning a value that changes whenever the corpus changes.

    Cached answers must not outlive the evidence they were drawn from: after a
    refresh adds sitting days, an answer generated before them is stale and
    could omit exactly what the reader is asking about.
    """
    return "SELECT count(*)::text || ':' || coalesce(max(date), '') FROM speeches"


def render_answer_html(answer: str | None) -> Markup:
    """Render a cached answer: escape, linkify [N] citations, keep paragraphs.

    The answer is model output written over retrieved Hansard text, so it is
    untrusted input and is escaped before any markup is added. (The streaming
    client assigned it directly to innerHTML, which would render any HTML the
    model reproduced from the record.)
    """
    if not answer:
        return Markup("")
    safe = str(escape(answer))
    safe = _CITATION.sub(
        r'<sup><a href="#src-\1" class="vh-link">[\1]</a></sup>', safe
    )
    # Preserve the model's paragraphing without allowing arbitrary markup.
    safe = safe.replace("\n\n", "<br><br>").replace("\n", "<br>")
    return Markup(safe)


# --- storage -------------------------------------------------------------

_LOOKUP_SQL = """
SELECT answer, citations_html, created_at
FROM ask_answers
WHERE question_key = %s AND corpus_fingerprint = %s
"""

_STORE_SQL = """
INSERT INTO ask_answers (question_key, question, corpus_fingerprint, answer, citations_html)
VALUES (%(question_key)s, %(question)s, %(fingerprint)s, %(answer)s, %(citations_html)s)
ON CONFLICT (question_key, corpus_fingerprint) DO UPDATE
SET answer = EXCLUDED.answer,
    citations_html = EXCLUDED.citations_html,
    created_at = now()
"""


def corpus_fingerprint(conn) -> str:
    with conn.cursor() as cur:
        cur.execute(corpus_fingerprint_sql())
        return cur.fetchone()[0]


def lookup(conn, question: str, speaker_key: str | None = None) -> dict | None:
    """Return a cached answer for this question at the current corpus, or None.

    `speaker_key` must match whatever scope the answer was stored under
    (see `normalise_question`) — a member-scoped question and the same
    question asked unscoped are different answers.
    """
    key = normalise_question(question, speaker_key)
    if not key:
        return None
    with conn.cursor() as cur:
        cur.execute(_LOOKUP_SQL, [key, corpus_fingerprint(conn)])
        row = cur.fetchone()
    if not row:
        return None
    return {"answer": row[0], "citations_html": row[1], "created_at": row[2]}


def store(conn, question: str, answer: str, citations_html: str, speaker_key: str | None = None) -> None:
    """Persist an answer. Best-effort: caching must never break a response."""
    key = normalise_question(question, speaker_key)
    if not key or not answer:
        return
    with conn.cursor() as cur:
        cur.execute(_STORE_SQL, {
            "question_key": key,
            "question": question,
            "fingerprint": corpus_fingerprint(conn),
            "answer": answer,
            "citations_html": citations_html,
        })
    conn.commit()
