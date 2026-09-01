"""hansard status — the whole system's state in one call.

Spec: docs/superpowers/specs/2026-09-01-agent-native-system-design.md (D1).

Two functions, deliberately split: collect_status(conn) assembles one JSON-safe
dict (every timestamp already stringified), and render_status(report) is a pure
function of that dict — so `--json` and the human table can never disagree.

Status reports; it never judges (that is doctor's job). A degraded number is
rendered as-is; a missing one as an em dash — never invented (same rule as
web/app/corpus.py's _EMPTY).
"""
from __future__ import annotations

# The stages whose freshness relative to the last successful extract matters:
# each is a derived (L2) rebuild that must postdate the record it derives from.
DERIVED_STAGES = ("rebuild-speakers", "mine-roles", "mine-interjections", "embed")

# The CLAUDE.md "Storage" audit, executed rather than pasted. Expected shape:
# one row, loc = nvme, nothing under pg_default(HDD).
TABLESPACE_SQL = """
SELECT COALESCE(ts.spcname,'pg_default(HDD)') AS loc, count(*) AS relations
FROM pg_class c LEFT JOIN pg_tablespace ts ON c.reltablespace = ts.oid
WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r','i')
GROUP BY 1 ORDER BY 1
"""


def _s(v) -> str | None:
    """Stringify a timestamp/date (or pass None through) so the dict is JSON-safe."""
    return None if v is None else str(v)


def collect_status(conn) -> dict:
    """Assemble the four-section system report, in layer order."""
    with conn.cursor() as cur:
        # --- Record (L1) -------------------------------------------------
        cur.execute("""
            SELECT count(*),
                   min(date) FILTER (WHERE date <> ''),
                   max(date) FILTER (WHERE date <> ''),
                   max(fetched_at)
            FROM speeches
        """)
        n_speeches, cov_start, cov_end, max_fetched = cur.fetchone()
        cur.execute("""
            SELECT count(*) FILTER (WHERE completed),
                   count(*) FILTER (WHERE NOT completed),
                   count(*) FILTER (WHERE last_error IS NOT NULL)
            FROM extraction_log
        """)
        done, pending, errored = cur.fetchone()

        # --- Derived (L2) ------------------------------------------------
        cur.execute("""
            SELECT count(*) FROM speeches s
            WHERE NOT EXISTS (SELECT 1 FROM chunks c WHERE c.speech_id = s.id)
        """)
        chunk_backlog = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM speakers")
        n_speakers = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM speaker_roles")
        n_roles = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM interjections")
        n_interjections = cur.fetchone()[0]
        cur.execute("""
            SELECT round(100.0 * count(*) FILTER (WHERE summary IS NOT NULL AND summary <> '')
                   / greatest(count(*), 1), 1)
            FROM speeches
        """)
        summary_pct = cur.fetchone()[0]

        # --- Refresh ledger ----------------------------------------------
        cur.execute("""
            SELECT stage, max(finished_at) FROM refresh_runs
            WHERE exit_code = 0 GROUP BY stage
        """)
        last_success = dict(cur.fetchall())
        last_extract = last_success.get("extract")
        freshness = {}
        for stage in DERIVED_STAGES:
            ts = last_success.get(stage)
            fresh = None if (ts is None or last_extract is None) else ts >= last_extract
            freshness[stage] = {"last_success": _s(ts), "fresh": fresh}

        cur.execute("SELECT run_id FROM refresh_runs ORDER BY started_at DESC LIMIT 1")
        row = cur.fetchone()
        refresh = None
        if row:
            run_id = row[0]
            cur.execute("""
                SELECT stage, started_at, finished_at, exit_code
                FROM refresh_runs WHERE run_id = %s ORDER BY started_at
            """, (run_id,))
            refresh = {"run_id": run_id, "stages": [
                {"stage": st, "started_at": _s(t0), "finished_at": _s(t1),
                 "exit_code": code}
                for st, t0, t1, code in cur.fetchall()]}

        # --- Storage -------------------------------------------------------
        cur.execute(TABLESPACE_SQL)
        tablespaces = [{"loc": loc, "relations": n} for loc, n in cur.fetchall()]

    return {
        "record": {
            "speech_count": n_speeches,
            "coverage_start": _s(cov_start), "coverage_end": _s(cov_end),
            "max_fetched_at": _s(max_fetched),
            "extraction_log": {"done": done, "pending": pending, "errored": errored},
        },
        "derived": {
            "chunk_backlog": chunk_backlog,
            "speakers": n_speakers, "roles": n_roles,
            "interjections": n_interjections,
            "summary_coverage_pct": float(summary_pct) if summary_pct is not None else None,
            "stage_freshness": freshness,
        },
        "refresh": refresh,
        "storage": {"tablespaces": tablespaces},
    }


def _dash(v) -> str:
    return "—" if v is None else str(v)


def render_status(report: dict) -> str:
    """Human rendering — a pure function of the collect_status dict."""
    rec = report["record"]
    der = report["derived"]
    ref = report["refresh"]
    sto = report["storage"]

    n = rec.get("speech_count")
    lines = [
        "Victorian Hansard — system status",
        "",
        "Record (L1)",
        f"  {n:,} speeches, {_dash(rec.get('coverage_start'))} – "
        f"{_dash(rec.get('coverage_end'))}" if n is not None else
        f"  speeches: — ({_dash(rec.get('coverage_start'))} – {_dash(rec.get('coverage_end'))})",
        f"  last fetched: {_dash(rec.get('max_fetched_at'))}",
        f"  extraction_log: {rec['extraction_log']['done']} done, "
        f"{rec['extraction_log']['pending']} pending, "
        f"{rec['extraction_log']['errored']} errored",
        "",
        "Derived (L2)",
        f"  embed backlog: {_dash(der.get('chunk_backlog'))} speeches without chunks",
        f"  speakers: {_dash(der.get('speakers'))} · roles: {_dash(der.get('roles'))} · "
        f"interjections: {_dash(der.get('interjections'))} · "
        f"summaries: {_dash(der.get('summary_coverage_pct'))}%",
    ]
    for stage, f in der.get("stage_freshness", {}).items():
        mark = {True: "fresh", False: "STALE (predates last extract)", None: "no run recorded"}[f["fresh"]]
        lines.append(f"  {stage}: last success {_dash(f['last_success'])} — {mark}")
    lines += ["", "Refresh"]
    if ref is None:
        lines.append("  no refresh recorded")
    else:
        lines.append(f"  last run: {ref['run_id']}")
        for st in ref["stages"]:
            code = st.get("exit_code")
            outcome = "running/incomplete" if code is None else f"exit {code}"
            lines.append(f"    {st['stage']}: {outcome} "
                         f"({_dash(st.get('started_at'))} → {_dash(st.get('finished_at'))})")
    lines += ["", "Storage"]
    for t in sto.get("tablespaces", []):
        lines.append(f"  {t['loc']}: {t['relations']} relations")
    if not sto.get("tablespaces"):
        lines.append("  —")
    return "\n".join(lines)
