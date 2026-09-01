"""hansard doctor — data invariants as executable checks.

Spec: docs/superpowers/specs/2026-09-01-agent-native-system-design.md (D2).
Each check replaces a piece of prose lore (named in its description) so the
lesson lives here, once, and CLAUDE.md shrinks to a pointer. Doctor judges
data, which changes nightly without a test run; surface-behaviour invariants
(coverage envelope, no passed/defeated claims) stay in the test suite.

Statuses: pass | fail | skipped (precondition absent, e.g. sparse table on a
scratch DB) | error (the check itself died — not a pass, so it exits 1).
Read-only throughout.
"""
from __future__ import annotations

from .status import TABLESPACE_SQL

# interjection-attribution thresholds. Anonymous "Members interjecting" rows
# make BOTH houses' unattributed shares legitimately nonzero, so the absolute
# rate proves nothing; only a systematic gap between houses signals that
# interjector_key resolution is failing on one house's naming style (the
# Council's "Hon. X"). Below MIN_ROWS per house the share is too noisy to judge.
COUNCIL_GAP_MAX = 0.25
MIN_ROWS = 500


def _check_speaker_join(cur):
    """Every speeches.speaker_key must exist in speakers.name (CLAUDE.md
    'two schema facts': the app joins speaker_key = speakers.name)."""
    cur.execute("""
        SELECT count(*) FROM speeches s
        LEFT JOIN speakers sp ON sp.name = s.speaker_key
        WHERE sp.name IS NULL AND s.speaker_key IS NOT NULL AND s.speaker_key <> ''
    """)
    orphans = cur.fetchone()[0]
    if orphans:
        return "fail", (f"{orphans} speeches have a speaker_key with no speakers row "
                        "— run `hansard rebuild-speakers`")
    return "pass", "every speaker_key resolves to a speakers row"


def _check_dash_parse(cur):
    """No electorate may still hold role text (members-pages rollout step 8).

    Role text leaks in as an en/em dash or a SPACED hyphen ("Electorate —
    Minister for X"). A bare hyphen inside a compound place name is
    legitimate — "South-West Coast", "North-Eastern Metropolitan" — so the
    rollout doc's original '[–—-]' predicate was over-broad: running it as a
    check (first doctor run, 2026-09-01) flagged 12 real electorates and
    zero leaks.
    """
    predicate = "electorate ~ '[–—]' OR electorate ~ ' - '"
    cur.execute(f"SELECT count(*) FROM speakers WHERE {predicate}")
    n = cur.fetchone()[0]
    if n:
        cur.execute(f"SELECT name, electorate FROM speakers WHERE {predicate} LIMIT 3")
        sample = "; ".join(f"{a}: {b!r}" for a, b in cur.fetchall())
        return "fail", f"{n} electorates contain a dash (role text leaked in): {sample}"
    return "pass", "no electorate carries dash-separated role text"


def _check_interjection_attribution(cur):
    """Council vs Assembly unattributed gap (members-pages rollout step 8)."""
    cur.execute("""
        SELECT CASE WHEN lower(s.house) LIKE '%council%' THEN 'council'
                    WHEN lower(s.house) LIKE '%assembly%' THEN 'assembly' END AS h,
               count(*) FILTER (WHERE i.interjector_key IS NULL) AS unattributed,
               count(*) AS total
        FROM interjections i JOIN speeches s ON s.id = i.speech_id
        GROUP BY 1
    """)
    shares = {}
    for house, unattributed, total in cur.fetchall():
        if house:
            shares[house] = (unattributed / total if total else 0.0, total)
    if ("council" not in shares or "assembly" not in shares
            or shares["council"][1] < MIN_ROWS or shares["assembly"][1] < MIN_ROWS):
        have = {h: t for h, (_r, t) in shares.items()}
        return "skipped", (f"needs ≥{MIN_ROWS} interjections in each house "
                           f"to judge; have {have or 'none'}")
    gap = shares["council"][0] - shares["assembly"][0]
    detail = (f"unattributed share — council {shares['council'][0]:.0%}, "
              f"assembly {shares['assembly'][0]:.0%} (gap {gap:+.0%})")
    if gap > COUNCIL_GAP_MAX:
        return "fail", detail + " — Council resolution looks systematically broken"
    return "pass", detail


def _check_tablespace(cur):
    """One row, nvme, nothing on the spinning mirror (CLAUDE.md 'Storage')."""
    cur.execute(TABLESPACE_SQL)
    rows = cur.fetchall()
    shape = ", ".join(f"{loc}: {n}" for loc, n in rows)
    if len(rows) == 1 and rows[0][0] == "nvme":
        return "pass", shape
    return "fail", (f"expected exactly one row on nvme, got: {shape or 'nothing'} "
                    "— a migration/reindex/restore put relations back on the HDD mirror")


def _check_chunk_integrity(cur):
    """No chunk may reference a missing speech."""
    cur.execute("""
        SELECT count(*) FROM chunks c
        LEFT JOIN speeches s ON s.id = c.speech_id
        WHERE s.id IS NULL
    """)
    n = cur.fetchone()[0]
    if n:
        return "fail", f"{n} chunks reference a speech id that no longer exists"
    return "pass", "every chunk resolves to a speech"


def _check_derived_freshness(cur):
    """Last successful rebuild-speakers must postdate the last successful
    extract (the refresh-ordering rule, judged from the refresh_runs ledger)."""
    cur.execute("""
        SELECT stage, max(finished_at) FROM refresh_runs
        WHERE exit_code = 0 AND stage IN ('extract', 'rebuild-speakers')
        GROUP BY stage
    """)
    ts = dict(cur.fetchall())
    if "extract" not in ts and "rebuild-speakers" not in ts:
        return "skipped", "ledger has no successful extract or rebuild-speakers yet"
    if "extract" not in ts:
        return "pass", "no extract in the ledger — nothing to be stale against"
    if "rebuild-speakers" not in ts:
        return "fail", ("ledger has a successful extract but no successful "
                        "rebuild-speakers — speaker identities are stale")
    if ts["rebuild-speakers"] >= ts["extract"]:
        return "pass", f"rebuild-speakers ({ts['rebuild-speakers']}) ≥ extract ({ts['extract']})"
    return "fail", (f"rebuild-speakers ({ts['rebuild-speakers']}) predates the last "
                    f"extract ({ts['extract']}) — run `hansard rebuild-speakers`")


CHECKS = [
    ("speaker-join", "speeches.speaker_key ⊆ speakers.name", _check_speaker_join),
    ("dash-parse", "no dash-polluted electorates", _check_dash_parse),
    ("interjection-attribution", "council/assembly unattributed gap", _check_interjection_attribution),
    ("tablespace", "all public relations on nvme", _check_tablespace),
    ("chunk-integrity", "chunks reference live speeches", _check_chunk_integrity),
    ("derived-freshness", "rebuild-speakers postdates extract", _check_derived_freshness),
]


def run_checks(conn) -> dict:
    checks = []
    for name, _desc, fn in CHECKS:
        try:
            with conn.cursor() as cur:
                status, detail = fn(cur)
        except Exception as exc:  # noqa: BLE001 — an undead check must not kill the run
            conn.rollback()
            status, detail = "error", f"check could not run: {type(exc).__name__}: {exc}"
        checks.append({"name": name, "status": status, "detail": detail})
    return {"checks": checks}


def exit_code_for(report: dict) -> int:
    """1 iff anything failed or errored; skipped is not a failure."""
    return 1 if any(c["status"] in ("fail", "error") for c in report["checks"]) else 0


def render_doctor(report: dict) -> str:
    lines = ["Victorian Hansard — doctor", ""]
    counts = {"pass": 0, "fail": 0, "skipped": 0, "error": 0}
    for c in report["checks"]:
        counts[c["status"]] = counts.get(c["status"], 0) + 1
        lines.append(f"{c['status'].upper():7s} {c['name']} — {c['detail']}")
    lines += ["", f"{counts['pass']} passed, {counts['fail']} failed, "
                  f"{counts['skipped']} skipped"
                  + (f", {counts['error']} errored" if counts["error"] else "")]
    return "\n".join(lines)
