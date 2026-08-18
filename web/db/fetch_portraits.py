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

import httpx

from hansard.names import canonical_key
from web.db.scrape_electorates import VIC_MEMBERS_API, fetch_members_json

logger = logging.getLogger(__name__)

DEFAULT_DEST = Path(__file__).resolve().parents[2] / "web" / "app" / "static" / "portraits"

# Candidate keys for the member's photo URL, tried in order. See module
# docstring — unverified against a live response.
_IMAGE_FIELD_CANDIDATES = ("image", "imageUrl", "photo", "photoUrl", "thumbnail", "thumbnailUrl")

# Candidate keys for the member's own Parliament profile ("PoV") page URL.
_POV_URL_FIELD_CANDIDATES = ("url", "pageUrl", "link", "profileUrl", "href")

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
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def extract_image_url(api_row: dict) -> str | None:
    """Return the member's photo URL if the row has one, else None."""
    return _extract_first_present(api_row, _IMAGE_FIELD_CANDIDATES)


def extract_pov_url(api_row: dict) -> str | None:
    """Return the member's Parliament profile ("PoV") URL if present, else None."""
    return _extract_first_present(api_row, _POV_URL_FIELD_CANDIDATES)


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


def apply_pass(conn, hits: list[dict], dest: Path, *, download=download_portrait) -> dict:
    """Re-derive is_current/portrait/pov_url for every speaker, atomically.

    ONE transaction, ONE commit at the end. The NULL-reset, the per-member
    updates and the recency fallback are three halves of a single fact — "who
    is current, as of this run" — so committing them separately means a crash
    in the middle leaves the whole column NULL (i.e. every member reads as
    "former") until the next successful run, plus a transient window where the
    live site says the same thing. Any exception rolls the lot back and
    re-raises, so the previous run's answer survives intact.

    The photo downloads deliberately stay OUTSIDE that guarantee: they are
    idempotent file writes (download_portrait skips a path that already
    exists), so a half-finished set of files costs nothing and the next run
    finishes it.

    Refuses to touch is_current at all when the API produced no usable members
    — see the two guards below. Returns a summary dict; `skipped` is set (and
    is_current is untouched) when a guard fired.

    *download* is injectable so the atomicity path can be exercised without
    the network; the default is the real downloader.
    """
    if not hits:
        logger.error(
            "members API returned ZERO member rows — leaving is_current "
            "untouched. An empty 200 is indistinguishable from 'nobody is a "
            "current member', and acting on it would mark the entire "
            "Parliament former.")
        return {"skipped": "api returned no member rows", "matched": 0,
                "downloaded": 0, "hits": 0}

    try:
        n_reset = reset_is_current(conn)
        known_keys = fetch_known_keys(conn)

        matched = 0
        downloaded = 0
        for row in hits:
            key = match_member(row, known_keys)
            if key is None:
                continue
            matched += 1

            image_url = extract_image_url(row)
            pov_url = extract_pov_url(row)

            portrait_ok = False
            if image_url:
                path = portrait_path(dest, key)
                portrait_ok = download(image_url, path)
                if portrait_ok:
                    downloaded += 1
            else:
                logger.info("no image field for matched member %r; skipping download", key)

            apply_member(conn, key, portrait=portrait_ok, pov_url=pov_url)

        if matched == 0:
            # The API answered, but nothing in it lines up with a speaker we
            # know. That is a payload-shape change (a renamed `title` field,
            # a different endpoint) far more often than it is a Parliament
            # with no members — and the recency fallback would happily mark
            # everyone who has not spoken in the last 6 sitting days FALSE on
            # the strength of it.
            conn.rollback()
            logger.error(
                "members API returned %d rows but matched ZERO known speakers "
                "— leaving is_current untouched. Check the response shape "
                "against match_member()'s `title` field before re-running.",
                len(hits))
            return {"skipped": "api matched no known speakers", "matched": 0,
                    "downloaded": downloaded, "hits": len(hits)}

        n_true, n_false = set_is_current_fallback(conn)
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    return {"skipped": None, "matched": matched, "downloaded": downloaded,
            "hits": len(hits), "reset": n_reset, "recent_true": n_true,
            "marked_false": n_false}


def run(dest: Path | None = None, *, url: str = VIC_MEMBERS_API) -> None:
    """Fetch current members, download portraits, and update speakers.

    Non-fatal on any single member's missing image field or download error —
    logs and continues, per the task brief's generate-summaries style. The
    only network calls are the members-API fetch and the per-member photo
    download; neither runs during tests. All DB state lands in one
    transaction (see apply_pass).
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
        return

    print(f"Matched {summary['matched']}/{summary['hits']} API members; "
          f"downloaded {summary['downloaded']} portraits")
    print(f"is_current reset: {summary['reset']} rows cleared before re-deriving")
    print(f"is_current fallback: {summary['recent_true']} recent-sitting TRUE, "
          f"{summary['marked_false']} FALSE")
