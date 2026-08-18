"""Fetch member portraits + is_current + pov_url from the Vic Parliament API.

Task 7 of the members-pages plan (spec: 2026-08-18-members-pages-design.md).

Mirrors web/db/scrape_electorates.py's API base URL, paging, and
name-matching strategy: GET /api/search/members?member-status=current,
paginated at 100 hits/page, matched by lowercasing the `title` field. That
module's CSV-fallback philosophy is deliberately NOT carried over here —
portraits have no fallback source; absence just means the UI shows a
monogram instead of a photo.

Field-name caveat: the members API response has NOT been inspected live
during development (network calls are out of scope until rollout — see the
task brief). `_IMAGE_FIELD_CANDIDATES` and `_POV_URL_FIELD_CANDIDATES` below
are best-guess field names inferred from the shape scrape_electorates.py
already documents (`title`, `memberships`) plus common patterns for a
search-hit API (image/photo/thumbnail, url/link/profileUrl). Every extractor
tolerates all candidates being absent — the caller must re-verify against a
live response at rollout and add the real field name here if none of the
guesses match.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from urllib.parse import urljoin

import httpx

from hansard.names import canonical_key
from web.db.scrape_electorates import VIC_MEMBERS_API, fetch_members_json

logger = logging.getLogger(__name__)

DEFAULT_DEST = Path(__file__).resolve().parents[2] / "web" / "app" / "static" / "portraits"

# Candidate keys for the member's photo URL, tried in order. Verified against
# a live response 2026-08-18: the real field is `image`, an OBJECT whose `src`
# is a site-relative path carrying a 120px crop query.
_IMAGE_FIELD_CANDIDATES = ("image", "imageUrl", "photo", "photoUrl", "thumbnail", "thumbnailUrl")

# Candidate keys for the member's own Parliament profile ("PoV") page URL.
# Verified live 2026-08-18: `url`, site-relative (e.g. "/members/aiv-puglielli/").
_POV_URL_FIELD_CANDIDATES = ("url", "pageUrl", "link", "profileUrl", "href")

# Both fields come back site-relative; the API host is the site host.
_SITE_BASE = "https://www.parliament.vic.gov.au"


def _absolutise(url: str) -> str:
    if url.startswith(("http://", "https://")):
        return url
    return urljoin(_SITE_BASE, url)

_RECENT_SITTING_DAYS_SQL = "SELECT DISTINCT date FROM speeches ORDER BY date DESC LIMIT 6"


def match_member(api_row: dict, known_keys: set[str]) -> str | None:
    """Return the canonical speakers.name key for an API hit, or None.

    Builds the candidate name from the row's `title` field (same field
    scrape_electorates.parse_members_json reads), canonicalises it the same
    way speakers.name is built, and returns it only when it's an existing
    speaker — fetch-portraits never invents new speaker rows.
    """
    raw_name = (api_row.get("title") or "").strip()
    if not raw_name:
        return None
    key = canonical_key(raw_name)
    if not key or key not in known_keys:
        return None
    return key


def portrait_path(dest: Path, key: str) -> Path:
    """Return the on-disk path for a speaker's portrait.

    Keys are casefolded display names (spaces preserved, e.g.
    "anthony carbines"); they're only ever referenced URL-encoded from
    templates, so no slugification happens here.
    """
    return dest / f"{key}.jpg"


def portrait_tmp_path(dest_path: Path) -> Path:
    """The scratch path a portrait is downloaded to before being renamed.

    Same directory as the final file, because os.replace is only atomic within
    one filesystem, and deliberately NOT ending in .jpg so a leftover scratch
    file from a killed run is never served as somebody's portrait.
    """
    return dest_path.with_name(dest_path.name + ".part")


def _extract_first_present(row: dict, candidates: tuple[str, ...]) -> str | None:
    for field in candidates:
        value = row.get(field)
        # The live API's `image` field is an object; its `src` holds the path.
        if isinstance(value, dict):
            value = value.get("src") or value.get("url")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def extract_image_url(api_row: dict) -> str | None:
    """Return the member's photo URL if the row has one, else None (absolute)."""
    url = _extract_first_present(api_row, _IMAGE_FIELD_CANDIDATES)
    if url is None:
        return None
    # The API hands out a 120px crop; the profile renders 72px CSS pixels, so
    # ask for 240 to stay sharp on 2x displays. Leave any other query alone.
    url = url.replace("width=120&height=120", "width=240&height=240")
    return _absolutise(url)


def extract_pov_url(api_row: dict) -> str | None:
    """Return the member's Parliament profile ("PoV") URL if present, else None (absolute)."""
    url = _extract_first_present(api_row, _POV_URL_FIELD_CANDIDATES)
    return _absolutise(url) if url else None


def download_portrait(url: str, dest_path: Path, *, timeout: float = 30.0) -> bool:
    """Download `url` to `dest_path`. Returns True on success.

    Never hotlinks — the file is fetched once and served from our own static
    dir thereafter. Idempotent: skips the request entirely if the file
    already exists. Per-request failures (timeout, 404, connection error) are
    logged and treated as non-fatal, matching generate_summaries.py's
    log-and-continue style — one member's broken photo URL must not abort
    the run for everyone else.
    """
    if dest_path.exists():
        return True
    try:
        resp = httpx.get(url, timeout=timeout, follow_redirects=True)
        resp.raise_for_status()
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        # Write-then-rename, never write-in-place: this function treats an
        # existing file as "already done", so a run killed mid-write would
        # otherwise leave a truncated JPEG that no later run ever repairs.
        tmp_path = portrait_tmp_path(dest_path)
        tmp_path.write_bytes(resp.content)
        os.replace(tmp_path, dest_path)
        return True
    except Exception as e:  # noqa: BLE001 - deliberately broad, see docstring
        logger.warning("portrait download failed for %s: %s", url, e)
        try:
            portrait_tmp_path(dest_path).unlink(missing_ok=True)
        except OSError:
            pass
        return False


def fetch_known_keys(conn) -> set[str]:
    with conn.cursor() as cur:
        cur.execute("SELECT name FROM speakers")
        return {row[0] for row in cur.fetchall()}


def reset_is_current(conn) -> int:
    """Clear every speakers.is_current before the pass re-derives it.

    Without this the flag only ever ratchets to TRUE: a member who retires is
    no longer returned by the members API (member-status=current) and stops
    speaking, so nothing in the pass would ever touch their row again and they
    would show as "current" forever. Resetting first makes the whole column a
    pure function of THIS run — TRUE from an API match (apply_member) or the
    recency fallback (set_is_current_fallback), FALSE otherwise — so a retired
    member decays to former on the next run.

    Runs after the members-API fetch has already succeeded (run() raises before
    reaching here if it didn't), so a dead API can't blank the column.

    Returns the number of rows reset.
    """
    with conn.cursor() as cur:
        cur.execute("UPDATE speakers SET is_current = NULL")
        return cur.rowcount


def apply_member(conn, key: str, *, portrait: bool, pov_url: str | None) -> None:
    """Write one matched member's portrait/pov_url/is_current=TRUE."""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE speakers
            SET portrait = portrait OR %(portrait)s,
                pov_url = COALESCE(%(pov_url)s, pov_url),
                is_current = TRUE
            WHERE name = %(key)s
            """,
            {"portrait": portrait, "pov_url": pov_url, "key": key},
        )


def set_is_current_fallback(conn) -> tuple[int, int]:
    """Resolve is_current for speakers the API pass didn't touch (still NULL).

    Default is FALSE, except members who spoke within the corpus's last 6
    distinct sitting days — a fallback for members the API matching missed
    (name-spelling drift, API outage, etc.) who are plainly still active.
    Kept as its own function/SQL, separate from the API-matching loop, so the
    two policies (API-confirmed vs recency-fallback) stay independently
    reviewable.

    Returns (n_recent_true, n_remaining_false).
    """
    with conn.cursor() as cur:
        cur.execute(_RECENT_SITTING_DAYS_SQL)
        recent_days = [row[0] for row in cur.fetchall()]

        if recent_days:
            cur.execute(
                """
                UPDATE speakers SET is_current = TRUE
                WHERE is_current IS NULL
                  AND name IN (
                      SELECT DISTINCT speaker_key FROM speeches
                      WHERE date = ANY(%s) AND speaker_key IS NOT NULL
                  )
                """,
                [recent_days],
            )
            n_true = cur.rowcount
        else:
            n_true = 0

        cur.execute("UPDATE speakers SET is_current = FALSE WHERE is_current IS NULL")
        n_false = cur.rowcount

    return n_true, n_false


def resolve_members(hits: list[dict], known_keys: set[str], dest: Path, *,
                    download=download_portrait) -> list[dict]:
    """Phase 1, held OUTSIDE any transaction: match rows and fetch photos.

    Returns one dict per matched member — {key, portrait, pov_url} — ready to
    be written by phase 2. The photo downloads live here, and only here,
    because each one costs up to `download_portrait`'s 30 s timeout and there
    are ~200 of them: doing them inside the transaction would hold write locks
    on every speakers row for up to an hour. This repo has been bitten by long
    lock holders on `speakers` before (see web/app/db.py's rollback-before-
    return comment, and store.py's DELETE-vs-TRUNCATE choice).

    Nothing here touches the DB, so a failure mid-way leaves no state behind —
    the files already written are idempotent and the next run reuses them.
    """
    resolved: list[dict] = []
    for row in hits:
        key = match_member(row, known_keys)
        if key is None:
            continue

        image_url = extract_image_url(row)
        pov_url = extract_pov_url(row)

        portrait_ok = False
        if image_url:
            portrait_ok = download(image_url, portrait_path(dest, key))
        else:
            logger.info("no image field for matched member %r; skipping download", key)

        resolved.append({"key": key, "portrait": portrait_ok,
                         "pov_url": pov_url})
    return resolved


def write_pass(conn, resolved: list[dict], *, apply=apply_member) -> tuple[int, int, int]:
    """Phase 2: the whole is_current answer in ONE short transaction.

    The NULL-reset, the per-member updates and the recency fallback are three
    halves of a single fact — "who is current, as of this run" — so committing
    them separately means a crash in the middle leaves the whole column NULL
    (every member reading as "former") until the next successful run, plus a
    transient window where the live site says so. Any exception rolls the lot
    back and re-raises, leaving the previous run's answer intact.

    No network happens in here, so the write locks are held for milliseconds.

    *apply* is injectable so a mid-transaction failure can be exercised.
    Returns (n_reset, n_recent_true, n_marked_false).
    """
    try:
        n_reset = reset_is_current(conn)
        for member in resolved:
            apply(conn, member["key"], portrait=member["portrait"],
                  pov_url=member["pov_url"])
        n_true, n_false = set_is_current_fallback(conn)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return n_reset, n_true, n_false


def apply_pass(conn, hits: list[dict], dest: Path, *,
               download=download_portrait, apply=apply_member) -> dict:
    """Re-derive is_current/portrait/pov_url for every speaker.

    Two phases: everything slow (matching, ~200 photo downloads) happens with
    no transaction open, then one short transaction writes the result
    atomically. See resolve_members and write_pass.

    Refuses to touch is_current at all when the API produced no usable members
    — see the two guards below. Returns a summary dict; `skipped` is set (and
    is_current is untouched) when a guard fired.
    """
    if not hits:
        logger.error(
            "members API returned ZERO member rows — leaving is_current "
            "untouched. An empty 200 is indistinguishable from 'nobody is a "
            "current member', and acting on it would mark the entire "
            "Parliament former.")
        return {"skipped": "api returned no member rows", "matched": 0,
                "downloaded": 0, "hits": 0}

    known_keys = fetch_known_keys(conn)
    # That SELECT opened an implicit read transaction; end it before the
    # downloads start, or the connection sits "idle in transaction" (holding
    # its snapshot and pinning the vacuum horizon) for the length of the fetch.
    conn.rollback()

    resolved = resolve_members(hits, known_keys, dest, download=download)
    downloaded = sum(1 for m in resolved if m["portrait"])

    if not resolved:
        # The API answered, but nothing in it lines up with a speaker we know.
        # That is a payload-shape change (a renamed `title` field, a different
        # endpoint) far more often than it is a Parliament with no members —
        # and the recency fallback would happily mark everyone who has not
        # spoken in the last 6 sitting days FALSE on the strength of it.
        logger.error(
            "members API returned %d rows but matched ZERO known speakers "
            "— leaving is_current untouched. Check the response shape "
            "against match_member()'s `title` field before re-running.",
            len(hits))
        return {"skipped": "api matched no known speakers", "matched": 0,
                "downloaded": downloaded, "hits": len(hits)}

    n_reset, n_true, n_false = write_pass(conn, resolved, apply=apply)

    return {"skipped": None, "matched": len(resolved), "downloaded": downloaded,
            "hits": len(hits), "reset": n_reset, "recent_true": n_true,
            "marked_false": n_false}


def run(dest: Path | None = None, *, url: str = VIC_MEMBERS_API) -> dict:
    """Fetch current members, download portraits, and update speakers.

    Non-fatal on any single member's missing image field or download error —
    logs and continues, per the task brief's generate-summaries style. The
    only network calls are the members-API fetch and the per-member photo
    download; neither runs during tests. All DB state lands in one short
    transaction after the downloads finish (see apply_pass).

    Returns the summary dict; the caller is expected to treat a set `skipped`
    as a failure, because a pass that touched nothing looks identical to a
    successful one in the logs.
    """
    from web.app.db import get_conn

    dest = dest or DEFAULT_DEST
    dest.mkdir(parents=True, exist_ok=True)

    try:
        hits = fetch_members_json(url)
    except Exception as e:
        logger.error("members API fetch failed: %s", e)
        raise

    with get_conn() as conn:
        summary = apply_pass(conn, hits, dest)

    if summary["skipped"]:
        print(f"SKIPPED: {summary['skipped']} "
              f"({summary['hits']} API rows, {summary['matched']} matched). "
              "is_current left exactly as the previous run set it.")
        return summary

    print(f"Matched {summary['matched']}/{summary['hits']} API members; "
          f"downloaded {summary['downloaded']} portraits")
    print(f"is_current reset: {summary['reset']} rows cleared before re-deriving")
    print(f"is_current fallback: {summary['recent_true']} recent-sitting TRUE, "
          f"{summary['marked_false']} FALSE")
    return summary
