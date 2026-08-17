# Members Pages Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rebuild the members surface as a filterable, paginated index (`/members`) and a rich member profile (`/members/<key>`) backed by two new mining pipelines (roles, interjections), an honest per-sitting-day metric, and a correctly scoped Ask.

**Architecture:** Pure parsing logic lives in `src/hansard/` (unit-testable, no DB); batch rebuild functions in `src/hansard/extract/store.py` (DELETE+reinsert, caller owns commit); CLI commands in `src/hansard/cli/main.py`; all page data flows through `web/app/queries.py` so HTML, `?format=md|json`, and MCP stay in lockstep.

**Tech Stack:** FastAPI + Jinja2 + htmx (no build step), psycopg2, Postgres on totoro :5433.

**Spec:** `docs/superpowers/specs/2026-08-18-members-pages-design.md`

## Global Constraints

- `speeches.text` is NEVER modified — verbatim is a corpus principle.
- Join speeches↔speakers ONLY on `speeches.speaker_key = speakers.name`.
- Never apply Jinja `| title` to names; `display_name` is verbatim.
- No page may claim a bill passed/defeated.
- Every SQL sort/group expression comes from a whitelisted dict — never interpolate user input.
- DB-dependent tests must skip cleanly when `HANSARD_PG_DSN` is unset (existing pattern in `tests/extract/conftest.py`).
- Repo `.gitignore` blocks `*.py`, `*.md`, `*.sql` etc — use `git add -f` for every new file.
- Commits end with `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>`.
- Test commands: `uv run pytest tests/unit/ -q` (no DB), `uv run pytest tests/web/ -q` (needs DB via tunnel).
- Do NOT apply migrations to totoro or deploy — rollout is a separate, human-gated step.

---

### Task 1: Migration 005 — new tables and speaker columns

**Files:**
- Create: `web/db/migrations/005_members_pages.sql`

**Interfaces:**
- Produces tables `speaker_roles`, `interjections`, `speaker_year_counts`; columns `speakers.is_current`, `speakers.house_sitting_days`, `speakers.portrait`, `speakers.pov_url`. All later tasks assume these exist.

- [ ] **Step 1: Write the migration (idempotent — every statement `IF NOT EXISTS` / `ADD COLUMN IF NOT EXISTS`)**

```sql
-- 005_members_pages.sql
-- Members index + profile redesign (spec: 2026-08-18-members-pages-design.md).
-- Run as postgres (tables in this DB are postgres-owned, see 001 header):
--   sudo -n -u postgres psql -p 5433 -d hansard -f 005_members_pages.sql
-- AFTER running: re-audit tablespaces (CLAUDE.md "Storage" section) — expect
-- every public relation on nvme.

ALTER TABLE speakers ADD COLUMN IF NOT EXISTS is_current BOOLEAN;
ALTER TABLE speakers ADD COLUMN IF NOT EXISTS house_sitting_days INTEGER;
ALTER TABLE speakers ADD COLUMN IF NOT EXISTS portrait BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE speakers ADD COLUMN IF NOT EXISTS pov_url TEXT;

-- Observed role ranges: first/last speech delivered while holding the title.
CREATE TABLE IF NOT EXISTS speaker_roles (
    speaker_key  TEXT NOT NULL,
    role         TEXT NOT NULL,
    first_seen   TEXT NOT NULL,
    last_seen    TEXT NOT NULL,
    speech_count INTEGER NOT NULL,
    PRIMARY KEY (speaker_key, role)
);

-- One row per recorded interjection. interjector_key NULL = anonymous
-- ("Members interjecting") or unresolved name; kept for audit, excluded
-- from network aggregates.
CREATE TABLE IF NOT EXISTS interjections (
    id              BIGSERIAL PRIMARY KEY,
    speech_id       BIGINT NOT NULL REFERENCES speeches (id) ON DELETE CASCADE,
    target_key      TEXT NOT NULL,
    interjector_key TEXT,
    interjector_raw TEXT NOT NULL,
    date            TEXT NOT NULL,
    section_header  TEXT
);
CREATE INDEX IF NOT EXISTS idx_interjections_target ON interjections (target_key);
CREATE INDEX IF NOT EXISTS idx_interjections_interjector ON interjections (interjector_key);
CREATE INDEX IF NOT EXISTS idx_interjections_speech ON interjections (speech_id);

-- Precomputed per-year speech counts; replaces the per-request GROUP BY
-- over all speeches that the homepage sparklines used to run.
CREATE TABLE IF NOT EXISTS speaker_year_counts (
    speaker_key TEXT NOT NULL,
    year        INTEGER NOT NULL,
    n           INTEGER NOT NULL,
    PRIMARY KEY (speaker_key, year)
);

GRANT SELECT, INSERT, UPDATE, DELETE ON speaker_roles, interjections, speaker_year_counts TO hansard_svc;
GRANT USAGE, SELECT ON SEQUENCE interjections_id_seq TO hansard_svc;
```

- [ ] **Step 2: Sanity-check the SQL parses** — `psql --set ON_ERROR_STOP=1 -f` against a DB if the tunnel is up; otherwise eyeball + move on (idempotency is by construction).
- [ ] **Step 3: Commit** — `git add -f web/db/migrations/005_members_pages.sql && git commit -m "feat(db): members-pages tables and speaker columns (005)"`

---

### Task 2: Role/electorate preamble parsing (`src/hansard/roles.py`)

**Files:**
- Create: `src/hansard/roles.py`
- Test: `tests/unit/test_roles.py`

**Interfaces:**
- Produces: `parse_preamble(text: str) -> Preamble | None` where `Preamble` is a dataclass with `electorate: str | None`, `roles: list[str]`. Also `merge_roles(rows: Iterable[dict]) -> tuple[list[dict], dict[str, str]]` — rows have keys `speaker_key, text, date`; returns (`speaker_roles` rows with keys `speaker_key, role, first_seen, last_seen, speech_count`, and a `{speaker_key: clean_electorate}` map using the most recent observed electorate).

- [ ] **Step 1: Write failing tests** (`tests/unit/test_roles.py`)

```python
from hansard.roles import parse_preamble, merge_roles

def test_electorate_and_roles():
    p = parse_preamble("Anthony CARBINES (Ivanhoe – Leader of the House, "
                       "Minister for Police) (09:39): I move —")
    assert p.electorate == "Ivanhoe"
    assert p.roles == ["Leader of the House", "Minister for Police"]

def test_electorate_only():
    p = parse_preamble("Bev McARTHUR (Western Victoria) (10:02): Thank you.")
    assert p.electorate == "Western Victoria"
    assert p.roles == []

def test_em_dash_variant():
    p = parse_preamble("Jacinta ALLAN (Bendigo East — Premier) (14:00): …")
    assert p.electorate == "Bendigo East"
    assert p.roles == ["Premier"]

def test_time_only_parenthetical_is_not_electorate():
    # The SPEAKER has no electorate parenthetical; the first paren is the time.
    assert parse_preamble("The SPEAKER (09:32): Order!") is None

def test_no_preamble():
    assert parse_preamble("I rise to speak on the bill.") is None

def test_merge_roles_ranges_and_clean_electorate():
    rows = [
        {"speaker_key": "anthony carbines", "date": "2023-02-01",
         "text": "Anthony CARBINES (Ivanhoe – Minister for Police) (09:00): A."},
        {"speaker_key": "anthony carbines", "date": "2024-06-01",
         "text": "Anthony CARBINES (Ivanhoe – Minister for Police) (09:00): B."},
        {"speaker_key": "anthony carbines", "date": "2022-01-01",
         "text": "Anthony CARBINES (Ivanhoe) (09:00): C."},
    ]
    roles, electorates = merge_roles(rows)
    assert roles == [{"speaker_key": "anthony carbines",
                      "role": "Minister for Police",
                      "first_seen": "2023-02-01", "last_seen": "2024-06-01",
                      "speech_count": 2}]
    assert electorates == {"anthony carbines": "Ivanhoe"}
```

- [ ] **Step 2: Run** `uv run pytest tests/unit/test_roles.py -q` — expect ImportError.
- [ ] **Step 3: Implement `src/hansard/roles.py`**

```python
"""Mine electorate + role titles from Hansard speech preambles.

Every API speech opens with "Name (Electorate – Role1, Role2) (HH:MM):".
The parenthetical is the only structured record of ministries/roles in the
corpus, so role timelines are OBSERVED ranges (first/last speech delivered
while holding the title), not appointment dates. Pure functions only — the
DB pass lives in extract/store.py.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# Dash variants Hansard uses between electorate and roles.
_DASH_SPLIT = re.compile(r"\s*[–—-]\s+")
_TIME_ONLY = re.compile(r"^\d{1,2}:\d{2}$")
_PREAMBLE = re.compile(
    r"^\s*(?P<name>[A-Z][^(:\n]{0,80}?)\s*\((?P<paren>[^)]{1,200})\)"
)


@dataclass
class Preamble:
    electorate: str | None
    roles: list[str] = field(default_factory=list)


def parse_preamble(text: str | None) -> Preamble | None:
    if not text:
        return None
    m = _PREAMBLE.match(text)
    if not m:
        return None
    paren = m.group("paren").strip()
    if not paren or _TIME_ONLY.match(paren):
        return None
    parts = _DASH_SPLIT.split(paren, maxsplit=1)
    electorate = parts[0].strip() or None
    roles: list[str] = []
    if len(parts) == 2:
        roles = [r.strip() for r in parts[1].split(",") if r.strip()]
    return Preamble(electorate=electorate, roles=roles)


def merge_roles(rows) -> tuple[list[dict], dict[str, str]]:
    """Fold per-speech preambles into role ranges + latest clean electorate."""
    ranges: dict[tuple[str, str], dict] = {}
    latest_elec: dict[str, tuple[str, str]] = {}  # key -> (date, electorate)
    for r in rows or []:
        key, date = r.get("speaker_key"), r.get("date") or ""
        if not key:
            continue
        p = parse_preamble(r.get("text"))
        if p is None:
            continue
        if p.electorate and (key not in latest_elec or date >= latest_elec[key][0]):
            latest_elec[key] = (date, p.electorate)
        for role in p.roles:
            entry = ranges.setdefault((key, role), {
                "speaker_key": key, "role": role,
                "first_seen": date, "last_seen": date, "speech_count": 0,
            })
            entry["speech_count"] += 1
            entry["first_seen"] = min(entry["first_seen"], date)
            entry["last_seen"] = max(entry["last_seen"], date)
    roles = [ranges[k] for k in sorted(ranges)]
    electorates = {k: v[1] for k, v in latest_elec.items()}
    return roles, electorates
```

- [ ] **Step 4: Run tests to green.** If a test exposes a real Hansard shape the regex misses, fix the regex, not the test.
- [ ] **Step 5: Commit** — `git add -f src/hansard/roles.py tests/unit/test_roles.py && git commit -m "feat: parse roles and clean electorates from speech preambles"`

---

### Task 3: Interjection extraction (`src/hansard/interject.py`)

**Files:**
- Create: `src/hansard/interject.py`
- Test: `tests/unit/test_interject.py`

**Interfaces:**
- Produces: `extract_interjections(text: str) -> list[str | None]` — one entry per recorded interjection; a name string for named ones, `None` for anonymous. Callers resolve names to keys with `hansard.names.canonical_key`.

- [ ] **Step 1: Write failing tests**

```python
from hansard.interject import extract_interjections

def test_named_interjection():
    text = "We have seen – Lily D'Ambrosio interjected. Emma KEALY: Oh, here we go."
    assert extract_interjections(text) == ["Lily D'Ambrosio"]

def test_anonymous_forms():
    assert extract_interjections("with ministers – Members interjecting. The "
                                 "SPEAKER: Order!") == [None]
    assert extract_interjections("A member interjected.") == [None]
    assert extract_interjections("Honourable members interjecting —") == [None]

def test_speaker_calls_to_order_are_not_interjections():
    assert extract_interjections("The SPEAKER: Order! The member will resume.") == []
    assert extract_interjections("The PRESIDENT: Order!") == []

def test_multiple_and_curly_apostrophe():
    text = ("Kim O’Keeffe interjected. Later, Members interjecting. "
            "Then Danny O'Brien interjected again.")
    assert extract_interjections(text) == ["Kim O’Keeffe", None, "Danny O'Brien"]

def test_no_interjections():
    assert extract_interjections("A quiet speech about roads.") == []
```

- [ ] **Step 2: Run** — expect ImportError.
- [ ] **Step 3: Implement**

```python
"""Extract recorded interjections from verbatim speech text.

Hansard embeds interjections inline in the interrupted member's speech:
"… – Lily D'Ambrosio interjected. …" (named) or "Members interjecting."
(anonymous). This module only READS text — attribution and word counts are
never altered (verbatim principle). Presiding-officer calls to order
("The SPEAKER: Order!") are procedure, not interjections, and are excluded.
"""
from __future__ import annotations

import re

# Anonymous first so "Members interjecting"/"A member interjected" never
# get half-captured as a name.
_ANON = re.compile(
    r"\b(?:Members?|Honourable members|An? (?:honourable )?member|"
    r"Opposition members?|Government members?)\s+interject(?:ed|ing)\b",
    re.IGNORECASE,
)
# A name: 2+ capitalised words (apostrophes, hyphens, dots allowed), tight
# bound so surrounding prose isn't swallowed.
_NAMED = re.compile(
    r"(?<![\w'’-])((?:[A-Z][\w'’.\-]*\s+){1,4}[A-Z][\w'’.\-]*)\s+interjected\b"
)
_ANON_PLACEHOLDER = "\x00ANON\x00"


def extract_interjections(text: str | None) -> list[str | None]:
    if not text or "interject" not in text.lower():
        return []
    masked = _ANON.sub(_ANON_PLACEHOLDER, text)
    events: list[tuple[int, str | None]] = []
    for i, chunk in enumerate(masked.split(_ANON_PLACEHOLDER)):
        for m in _NAMED.finditer(chunk):
            events.append((i * 10**9 + m.start(), m.group(1).strip()))
        if i > 0:
            events.append((i * 10**9 - 1, None))
    return [name for _, name in sorted(events)]
```

- [ ] **Step 4: Run tests to green.** The ordering trick (position-keyed merge of anonymous split points and named matches) must keep document order — `test_multiple_and_curly_apostrophe` guards it.
- [ ] **Step 5: Commit** — `git add -f src/hansard/interject.py tests/unit/test_interject.py && git commit -m "feat: extract named and anonymous interjections from speech text"`

---

### Task 4: Honest per-sitting-day metric + per-year counts (`names.merge_speakers`, `store.rebuild_speakers`)

**Files:**
- Modify: `src/hansard/names.py` (merge_speakers, ~line 126)
- Modify: `src/hansard/extract/store.py` (rebuild_speakers, ~line 211)
- Test: `tests/unit/test_names.py` (extend), `tests/extract/test_store.py` (extend, DB-gated)

**Interfaces:**
- Consumes: `speakers.house_sitting_days` column (Task 1), `speaker_year_counts` table (Task 1).
- Produces: `merge_speakers(rows, sitting_rows=None, house_day_rows=None)` — new optional `house_day_rows: Iterable[(house: str, date: str)]`. Speaker dicts gain `house_sitting_days: int | None`, and `speeches_per_sitting_day` becomes `speech_count / house_sitting_days` when computable. `rebuild_speakers` also rewrites `speaker_year_counts`.

- [ ] **Step 1: Write failing unit tests** (append to `tests/unit/test_names.py`)

```python
def test_house_sitting_day_denominator():
    rows = [{"speaker": "Quiet Member", "party": "ALP", "n": 4,
             "first_seen": "2023-01-01", "last_seen": "2023-03-01",
             "electorate": "X", "house": "Legislative Assembly"}]
    sitting = [("Quiet Member", "2023-01-01"), ("Quiet Member", "2023-03-01")]
    # Assembly sat 8 days in the window; the member spoke on 2 of them.
    house_days = [("Legislative Assembly", f"2023-0{m}-0{d}")
                  for m in (1, 2) for d in (1, 2, 3, 4)] + \
                 [("Legislative Assembly", "2023-03-01"),
                  ("Legislative Council", "2023-01-15")]
    speakers, _ = merge_speakers(rows, sitting_rows=sitting,
                                 house_day_rows=house_days)
    s = speakers[0]
    # Window 2023-01-01..2023-03-01 contains all 9 Assembly days; Council
    # days don't count for an Assembly member.
    assert s["house_sitting_days"] == 9
    assert s["speeches_per_sitting_day"] == round(4 / 9, 2)  # < 1.0 now possible
    assert s["sitting_days"] == 2  # unchanged meaning: days spoken

def test_rate_none_without_house_days():
    rows = [{"speaker": "A B", "party": None, "n": 1, "first_seen": "2023-01-01",
             "last_seen": "2023-01-01", "electorate": None, "house": None}]
    speakers, _ = merge_speakers(rows)
    assert speakers[0]["house_sitting_days"] is None
    assert speakers[0]["speeches_per_sitting_day"] is None
```

- [ ] **Step 2: Run** — expect TypeError (unexpected kwarg) / KeyError.
- [ ] **Step 3: Implement in `names.py`** — add the parameter and, in the final loop, replace the current rate computation:

```python
# Build once, before the speakers loop:
house_days: dict[str, list[str]] = {}
if house_day_rows is not None:
    for house, day in house_day_rows:
        if house and day:
            house_days.setdefault(house, []).append(day)
    for dates in house_days.values():
        dates.sort()

# Inside the per-speaker loop (replacing the old `rate` block):
import bisect  # module-level import in the real file
hsd = None
if house_days and p["houses"] and p["first_seen"] and p["last_seen"]:
    window: set[str] = set()
    for h in p["houses"]:
        dates = house_days.get(h, [])
        lo = bisect.bisect_left(dates, p["first_seen"])
        hi = bisect.bisect_right(dates, p["last_seen"])
        window.update(dates[lo:hi])
    hsd = len(window) or None
rate = round(p["speech_count"] / hsd, 2) if hsd else None
```

Emit `"house_sitting_days": hsd` in the speaker dict alongside the existing keys. Update the docstring: the rate's denominator is house sitting days in the member's window; `sitting_days` stays "days spoken".

- [ ] **Step 4: Run unit tests to green.**
- [ ] **Step 5: Wire `store.rebuild_speakers`** — add two SQL constants and feed them through:

```python
_HOUSE_DAYS_SQL = """
SELECT nullif(trim(coalesce(house, '')), '') AS house, date
FROM speeches
WHERE source_method = 'api' AND date IS NOT NULL AND date <> ''
GROUP BY 1, 2;
"""

_YEAR_COUNTS_SQL = """
SELECT trim(speaker) AS speaker, left(date, 4)::int AS year, count(*) AS n
FROM speeches
WHERE source_method = 'api' AND speaker IS NOT NULL AND trim(speaker) <> ''
  AND date IS NOT NULL AND date <> ''
GROUP BY 1, 2;
"""
```

In `rebuild_speakers`: execute `_HOUSE_DAYS_SQL`, pass rows as `house_day_rows=`; add `house_sitting_days` to `_INSERT_SPEAKER_SQL`'s column and value lists. Then fold `_YEAR_COUNTS_SQL` rows onto `canonical_key` in Python (`{(key, year): n_sum}`), `DELETE FROM speaker_year_counts;` and re-insert. **Preserve columns not rebuilt here**: `is_current`, `portrait`, `pov_url` are owned by fetch-portraits (Task 7) and would be lost by DELETE+reinsert — before the DELETE, `SELECT name, is_current, portrait, pov_url FROM speakers` into a dict and merge those values into the re-inserted rows.
- [ ] **Step 6: Extend `tests/extract/test_store.py`** (DB-gated) — after a `rebuild_speakers` run on inserted fixture speeches spanning two houses, assert `house_sitting_days` is populated and `speaker_year_counts` has the expected `(key, year, n)` rows, and that a pre-set `is_current=TRUE` survives a rebuild.
- [ ] **Step 7: Run** `uv run pytest tests/unit/ -q` (green) and `tests/extract/` if the tunnel is up.
- [ ] **Step 8: Commit** — `git commit -m "feat: house-sitting-day denominator and precomputed year counts"`

---

### Task 5: `hansard mine-roles` (store + CLI)

**Files:**
- Modify: `src/hansard/extract/store.py` (append), `src/hansard/cli/main.py` (append command)
- Test: `tests/extract/test_store.py` (extend, DB-gated)

**Interfaces:**
- Consumes: `merge_roles` (Task 2), `speaker_roles` table (Task 1).
- Produces: `store.rebuild_roles(conn) -> int` (row count; no commit — caller owns transaction, same contract as `rebuild_speakers`). CLI `hansard mine-roles`.

- [ ] **Step 1: Write DB-gated test** — insert two fixture speeches with role preambles, run `rebuild_roles`, assert `speaker_roles` rows and that `speakers.electorate` was rewritten to the clean value.
- [ ] **Step 2: Implement `rebuild_roles`**

```python
_ROLE_SOURCE_SQL = """
SELECT speaker_key, date, left(text, 300) AS text
FROM speeches
WHERE source_method = 'api' AND speaker_key IS NOT NULL AND speaker_key <> ''
  AND date IS NOT NULL AND date <> '';
"""

def rebuild_roles(conn) -> int:
    """Wipe and rebuild speaker_roles from speech preambles; also rewrite
    speakers.electorate with the mined clean value. No commit."""
    from hansard.roles import merge_roles
    with conn.cursor() as cur:
        cur.execute(_ROLE_SOURCE_SQL)
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        roles, electorates = merge_roles(rows)
        cur.execute("DELETE FROM speaker_roles;")
        for r in roles:
            cur.execute("""
                INSERT INTO speaker_roles
                    (speaker_key, role, first_seen, last_seen, speech_count)
                VALUES (%(speaker_key)s, %(role)s, %(first_seen)s,
                        %(last_seen)s, %(speech_count)s)
            """, r)
        for key, elec in electorates.items():
            cur.execute("UPDATE speakers SET electorate = %s WHERE name = %s",
                        [elec, key])
    return len(roles)
```

(`left(text, 300)` because the preamble is at the head of the speech — do not drag 94k full texts over the wire.)
- [ ] **Step 3: Add the CLI command** in `src/hansard/cli/main.py`, following the exact shape of the existing `rebuild-speakers` command (open conn from DSN, call, commit, echo count):

```python
@cli.command("mine-roles")
def mine_roles_cmd():
    """Rebuild speaker_roles + clean electorates from speech preambles."""
    conn = _connect()
    try:
        n = store.rebuild_roles(conn)
        conn.commit()
        click.echo(f"speaker_roles rebuilt: {n} rows")
    finally:
        conn.close()
```

(Match the module's actual connection helper / decorator idioms — read the neighbouring `rebuild-speakers` command first and mirror it exactly.)
- [ ] **Step 4: Run tests; commit** — `git commit -m "feat: hansard mine-roles pipeline stage"`

---

### Task 6: `hansard mine-interjections` (store + CLI)

**Files:**
- Modify: `src/hansard/extract/store.py`, `src/hansard/cli/main.py`
- Test: `tests/extract/test_store.py` (extend, DB-gated)

**Interfaces:**
- Consumes: `extract_interjections` (Task 3), `canonical_key`, `interjections` table (Task 1).
- Produces: `store.rebuild_interjections(conn) -> int`; CLI `hansard mine-interjections`.

- [ ] **Step 1: Write DB-gated test** — fixture speeches containing one named interjection (by a speaker who exists in `speakers`), one unresolvable name, one anonymous; assert 3 rows, with `interjector_key` set / NULL / NULL respectively and `target_key` = the speech owner's key.
- [ ] **Step 2: Implement**

```python
def rebuild_interjections(conn) -> int:
    """Wipe and rebuild interjections by mining speech text. No commit.

    Only speeches whose text mentions 'interject' are fetched — <5%% of the
    corpus — so the full-text transfer stays small.
    """
    from hansard.interject import extract_interjections
    from hansard.names import canonical_key
    with conn.cursor() as cur:
        cur.execute("SELECT name FROM speakers;")
        known = {r[0] for r in cur.fetchall()}
        cur.execute("""
            SELECT id, speaker_key, date, section_header, text
            FROM speeches
            WHERE source_method = 'api' AND speaker_key IS NOT NULL
              AND text ILIKE '%%interject%%';
        """)
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        cur.execute("DELETE FROM interjections;")
        n = 0
        for row in rows:
            for name in extract_interjections(row["text"]):
                key = canonical_key(name) if name else None
                cur.execute("""
                    INSERT INTO interjections
                        (speech_id, target_key, interjector_key,
                         interjector_raw, date, section_header)
                    VALUES (%s, %s, %s, %s, %s, %s)
                """, [row["id"], row["speaker_key"],
                      key if key in known else None,
                      name or "Members interjecting",
                      row["date"] or "", row["section_header"]])
                n += 1
    return n
```

- [ ] **Step 3: CLI command `mine-interjections`**, same shape as Task 5's.
- [ ] **Step 4: Run tests; commit** — `git commit -m "feat: hansard mine-interjections pipeline stage"`

---

### Task 7: `hansard fetch-portraits` — portraits, `is_current`, `pov_url`

**Files:**
- Create: `web/db/fetch_portraits.py`
- Modify: `src/hansard/cli/main.py`
- Test: `tests/unit/test_fetch_portraits.py` (pure matching logic), manual run at rollout for the network part

**Interfaces:**
- Consumes: Parliament members API (same one `web/db/scrape_electorates.py` uses — read that file first and reuse its request/pagination approach and any auth headers), `speakers.is_current/portrait/pov_url` (Task 1).
- Produces: CLI `hansard fetch-portraits [--dest DIR]` writing `web/app/static/portraits/<speaker_key>.jpg`, setting `speakers.portrait = TRUE`, `speakers.pov_url`, and `speakers.is_current` (TRUE for API current members, FALSE otherwise, with the spoke-recently fallback below).

- [ ] **Step 1: Read `web/db/scrape_electorates.py`** end to end. Mirror its API base URL, paging, and name-matching strategy (`lower(full name) = speakers.name`); keep its CSV-fallback philosophy out — portraits have no fallback, absence just means monogram.
- [ ] **Step 2: Unit-test the pure pieces** — a `match_member(api_row: dict, known_keys: set[str]) -> str | None` helper that builds the candidate name from the API row and returns the canonical key when it's in `known_keys` (use `hansard.names.canonical_key`); and `portrait_path(dest: Path, key: str) -> Path` producing `dest / f"{key}.jpg"` with spaces preserved (keys are casefolded names — filenames like `anthony carbines.jpg` are fine; they're only ever referenced URL-encoded from templates).
- [ ] **Step 3: Implement the command**:
  - Query the members API with `member-status=current`; for each matched member: download the photo URL if the API row has one (inspect the row for the image field — verify against a live response at rollout; the code must tolerate its absence), skip download when the file already exists (idempotence), set `portrait`, `pov_url` (the member's PoV profile URL from the API row), `is_current = TRUE`.
  - Then set `is_current = FALSE` where still NULL, EXCEPT members whose `last_seen` is within the corpus's last 6 distinct sitting days (`SELECT DISTINCT date FROM speeches ORDER BY date DESC LIMIT 6`) — those get TRUE (fallback for API misses).
  - Never hotlink; timeouts and per-request failures log and continue (non-fatal, like generate-summaries).
- [ ] **Step 4: Run unit tests; commit** — `git commit -m "feat: hansard fetch-portraits — portraits, is_current, pov_url"`

---

### Task 8: Query layer — extended profile, interactions, notable, section filter

**Files:**
- Modify: `web/app/queries.py`
- Test: `tests/web/test_queries_members.py` (DB-gated, create)

**Interfaces:**
- Consumes: tables from Tasks 1/5/6.
- Produces (all on `speaker_profile(conn, key, year=None)`'s returned dict):
  - `roles: list[{role, first_seen, last_seen, speech_count}]` (ordered by first_seen)
  - `interactions: {"gives": [...], "receives": [...]}` — each entry `{other_key, display_name, party, n}`, top 8 by n, resolved names only
  - `monthly: list[{bucket: 'YYYY-MM', n}]`
  - `notable: {"first": row|None, "last": row|None, "longest": row|None, "most_interjected": row|None}` — each row `{id, date, section_header, activity_type, n_interjections?}`
  - identity now includes `is_current, house_sitting_days, portrait, pov_url, speeches_per_sitting_day` (add to `_SPEAKER_COLS`; drop dead `formal_name` from the select)
- `list_speeches(...)` gains `section: str | None = None` (exact `section_header =` filter) and `newest_first: bool = False`.

- [ ] **Step 1: Write DB-gated tests** asserting each new key's shape against fixture data (insert fixture speeches + run the Task 4–6 rebuilds in the test setup, following `tests/extract/test_store.py`'s fixtures pattern).
- [ ] **Step 2: Implement.** Additions inside `speaker_profile` after the existing queries:

```python
        cur.execute("""
            SELECT role, first_seen, last_seen, speech_count
            FROM speaker_roles WHERE speaker_key = %(key)s
            ORDER BY first_seen
        """, params)
        profile["roles"] = [dict(r) for r in cur.fetchall()]

        cur.execute("""
            SELECT i.target_key AS other_key,
                   coalesce(sp.display_name, i.target_key) AS display_name,
                   sp.party, count(*) AS n
            FROM interjections i
            LEFT JOIN speakers sp ON sp.name = i.target_key
            WHERE i.interjector_key = %(key)s
            GROUP BY 1, 2, 3 ORDER BY n DESC LIMIT 8
        """, params)
        gives = [dict(r) for r in cur.fetchall()]
        cur.execute("""
            SELECT i.interjector_key AS other_key,
                   coalesce(sp.display_name, i.interjector_key) AS display_name,
                   sp.party, count(*) AS n
            FROM interjections i
            LEFT JOIN speakers sp ON sp.name = i.interjector_key
            WHERE i.target_key = %(key)s AND i.interjector_key IS NOT NULL
            GROUP BY 1, 2, 3 ORDER BY n DESC LIMIT 8
        """, params)
        profile["interactions"] = {"gives": gives,
                                   "receives": [dict(r) for r in cur.fetchall()]}

        cur.execute(f"""
            SELECT left(date, 7) AS bucket, count(*) AS n FROM speeches
            WHERE speaker_key = %(key)s AND date IS NOT NULL AND date <> ''
            GROUP BY 1 ORDER BY 1
        """, params)
        profile["monthly"] = [dict(r) for r in cur.fetchall()]

        notable_base = ("SELECT id, date, section_header, activity_type "
                        "FROM speeches WHERE speaker_key = %(key)s "
                        "AND date IS NOT NULL AND date <> ''")
        notable = {}
        for label, order in (("first", "date, sequence_id"),
                             ("last", "date DESC, sequence_id DESC"),
                             ("longest", "length(text) DESC")):
            cur.execute(f"{notable_base} ORDER BY {order} LIMIT 1", params)
            row = cur.fetchone()
            notable[label] = dict(row) if row else None
        cur.execute("""
            SELECT s.id, s.date, s.section_header, s.activity_type,
                   count(*) AS n_interjections
            FROM interjections i JOIN speeches s ON s.id = i.speech_id
            WHERE i.target_key = %(key)s
            GROUP BY 1, 2, 3, 4 ORDER BY n_interjections DESC LIMIT 1
        """, params)
        row = cur.fetchone()
        notable["most_interjected"] = dict(row) if row else None
        profile["notable"] = notable
```

`_SPEAKER_COLS` becomes:
```python
_SPEAKER_COLS = """name, display_name, party, electorate, houses,
                   first_seen, last_seen, speech_count, sitting_days,
                   speeches_per_sitting_day, house_sitting_days,
                   is_current, portrait, pov_url"""
```
`list_speeches`: add `section` to the WHERE-builder (`section_header = %(section)s`) and switch ORDER BY to `date DESC, sequence_id DESC` when `newest_first`.
- [ ] **Step 3: Run** `tests/web/` DB-gated tests + the whole `tests/unit/` suite (imports of `formal_name` may exist in aiformat — grep and fix callers in the same commit).
- [ ] **Step 4: Commit** — `git commit -m "feat: speaker_profile roles/interactions/monthly/notable; list_speeches section filter"`

---

### Task 9: Scoped Ask — `hybrid_search` speaker_key filter + cache key + MCP

**Files:**
- Modify: `web/app/search.py` (~lines 27–57, 112–199), `web/app/routers/rag.py`, `web/app/ask_cache.py`, `web/app/mcp_server.py` (search_hansard tool), `web/app/templates/ask.html`
- Test: `tests/web/test_scoped_ask.py` (create), extend `tests/web/test_rag_errors.py` only if signatures change

**Interfaces:**
- Produces: `hybrid_search(conn, query, *, speaker_key: str | None = None, ...)` — the `speaker` param is REPLACED by `speaker_key` (grep all call sites: `rag.py`, `mcp_server.py`, `routers/search*.py`). `ask_cache.normalise_question(question, speaker_key=None)` returns `f"speaker:{speaker_key}|{base}"` when scoped.

- [ ] **Step 1: Write failing tests**

```python
# tests/web/test_scoped_ask.py  (DB-gated where marked)
from web.app.ask_cache import normalise_question

def test_scoped_cache_key_isolated():
    plain = normalise_question("What about housing?")
    scoped = normalise_question("What about housing?", speaker_key="kim o'keeffe")
    assert plain != scoped and scoped.startswith("speaker:kim o'keeffe|")

def test_unscoped_key_unchanged():
    assert normalise_question("  What   ABOUT housing? ") == "what about housing?"

# DB-gated: hybrid_search with speaker_key returns only that member's chunks
# even when the stored metadata spelling has a party suffix / curly apostrophe.
```

- [ ] **Step 2: Implement `search.py`** — delete the `speaker`/`speaker_pattern`/`metadata->>'speaker' ILIKE` mechanism; add:

```python
    speaker_filter = (
        "AND speech_id IN (SELECT id FROM speeches WHERE speaker_key = %(speaker_key)s)"
        if speaker_key else ""
    )
    if speaker_key:
        from hansard.names import canonical_key
        params["speaker_key"] = canonical_key(speaker_key) or speaker_key
```

`{speaker_filter}` stays exactly where the old one sat — inside the `vec` and `fts` CTEs, before their LIMITs, so the candidate pool is scoped, not post-filtered.
- [ ] **Step 3: `ask_cache.normalise_question(question, speaker_key: str | None = None)`** — compute the existing base form, then `return f"speaker:{speaker_key}|{base}" if speaker_key else base`. Update both call sites in `ask_cache.py`/`rag.py` to pass the scope through.
- [ ] **Step 4: `rag.py`** — the POST already receives a `speaker` form field (currently always empty). Canonicalise it, pass as `speaker_key` to `hybrid_search` and into the cache key; GET `/ask` accepts `?speaker=<key>` and renders a "scoped to {display_name}" chip with an × linking to `/ask?q=...` (no speaker). `ask.html`: replace the hardcoded `fd.append('speaker', '')` with the template-provided key (empty when unscoped).
- [ ] **Step 5: `mcp_server.py`** — `search_hansard`'s speaker param now feeds `speaker_key=` (resolve via `canonical_key`); tool docstring updated to say names are canonicalised.
- [ ] **Step 6: Run** `uv run pytest tests/web/ -q` (tunnel) and `tests/unit/ -q`; commit — `git commit -m "fix: speaker-scoped search filters on speaker_key; scoped ask cache keys"`

---

### Task 10: `/members` index — route, pagination, dynamic filters, redirects

**Files:**
- Modify: `web/app/routers/speakers.py` (rewrite `_fetch_speakers` + routes), `web/app/templates/speakers.html`, `web/app/templates/partials/speaker_cards.html`, `web/app/templates/partials/member_controls.html`, `web/app/templates/home.html` (partial URL + nav), `web/app/templates/base.html` (nav link), `web/app/static/style.css`
- Test: `tests/web/test_members_index.py` (create)

**Interfaces:**
- Consumes: `speaker_year_counts`, `speakers.is_current/house_sitting_days/portrait` (Tasks 1/4/7).
- Produces: `GET /members` (full page or `partials/speaker_cards.html` on HX-Request) with params `q, era[], party[], chamber[], status, sort, page`; `GET /speakers` → `RedirectResponse(url, status_code=301)` preserving the query string. `_fetch_speakers` signature becomes `(q, era, party, chamber, status, sort, page, page_size=25) -> (rows, total, sort, page, pages)`.

- [ ] **Step 1: Write failing web tests** — `/speakers?party=ALP` 301s to `/members?party=ALP`; `/members?page=2` returns different rows than page 1 and shows `page 2 of N`; `/members?party=ALP&sort=name` HTML contains `checked` on the ALP chip and `selected` on the name option (the state-binding regression); `/members?chamber=council` returns only members whose `houses` include Council; `/members?status=current` filters on `is_current`.
- [ ] **Step 2: Rewrite `_fetch_speakers`**:
  - Add `chamber` filter: `"houses && %s::text[]"` with `['Legislative Assembly'/'Legislative Council']` mapped from `assembly|council` values.
  - Add `status` filter: `is_current IS TRUE` / `is_current IS FALSE OR is_current IS NULL` for `current` / `former`; anything else = no filter.
  - Pagination: `params` gain `LIMIT %s OFFSET %s`; return `pages = ceil(total/page_size)`; drop the `all=1` branch and `DEFAULT_MEMBER_LIMIT` becomes `page_size=25`.
  - Sorts: add `"first": "first_seen ASC NULLS LAST"`; `rate` unchanged (now the honest metric).
  - Sparklines: replace the speeches GROUP BY with `SELECT speaker_key, year, n FROM speaker_year_counts` keyed directly on `name` — no Python canonical_key folding needed anymore.
  - Party timeline per row: one extra query `SELECT name, party, first_seen FROM speaker_parties ORDER BY name, first_seen`, folded into `s["parties"] = [codes in order]` for the visible page's keys only (`WHERE name = ANY(%s)`).
  - Wrap the whole fetch in a 300s TTL cache keyed on the full param tuple (copy the `bills.py` cache shape).
- [ ] **Step 3: Templates**:
  - `member_controls.html`: form posts to `/members`; chips carry `{% if value in party %}checked{% endif %}` (pass the raw query params into the context); party chips loop over a `party_options` context list built from `SELECT party, count(*) FROM speakers WHERE party IS NOT NULL GROUP BY 1 ORDER BY 2 DESC` — top 8 as chips, rest under an "Other" select; add chamber chips (Assembly/Council) and a status select (All / Current / Former); sort select gains `first_seen` and binds `selected`.
  - `speaker_cards.html`: row gains leading cell — `<img src="/static/portraits/{{ s.name|urlencode }}.jpg">` when `s.portrait` else an inline-SVG monogram (`<svg><circle class="vh-party--{{ s.party }}"/><text>{{ initials }}</text></svg>`; initials = first letters of the first and last word of display_name); party cell renders the timeline `{% for p in s.parties %}<span class="vh-party vh-party--{{ p }}">{{ p }}</span>{% if not loop.last %}→{% endif %}{% endfor %}`; "Active" cell shows `2018–now` when `s.is_current`; footer becomes pagination: `Page {{ page }} of {{ pages }} · {{ total_matching }} members` with `‹ prev` / `next ›` links (`hx-get="/members?page=N"` + `hx-include="#member-controls"`, and plain `href` fallbacks).
  - All `hx-get="/speakers..."` URLs across templates become `/members...`; profile links become `/members/{{ s.name | urlencode }}`.
  - `style.css`: add `.vh-party--DLP/SFF/AJP/LCV/TM/LD/SA/RP/NAT` colours + a `.vh-party--unknown` fallback, `.vh-monogram`, `.vh-pagination` — tokens only, no new colours outside the existing palette family.
- [ ] **Step 4: Routes** — rename the endpoint to `GET /members`; add:

```python
from fastapi.responses import RedirectResponse

@router.get("/speakers")
def speakers_redirect(request: Request):
    qs = request.url.query
    return RedirectResponse(f"/members{'?' + qs if qs else ''}", status_code=301)
```

- [ ] **Step 5: Run web tests to green; eyeball with `uv run uvicorn web.app.main:app` + curl.**
- [ ] **Step 6: Commit** — `git commit -m "feat: /members index — pagination, chamber/status filters, party timelines, redirects"`

---

### Task 11: `/members/<key>` profile page

**Files:**
- Modify: `web/app/routers/speakers.py` (profile route), `web/app/templates/speaker.html` (rewrite), `web/app/static/style.css`
- Test: `tests/web/test_member_profile.py` (create)

**Interfaces:**
- Consumes: `speaker_profile` payload (Task 8), `list_speeches` with `section`/`newest_first` (Task 8), scoped-Ask route (Task 9).
- Produces: `GET /members/{name}` (HTML + `?format=md|json` unchanged behaviour, now via redirect-compatible route); `GET /speaker/{name}` → 301.

- [ ] **Step 1: Write failing web tests** — profile for a Council-only member renders "Legislative Council" (regression for the page_header bug); page shows a roles line when `speaker_roles` has rows; "Most interjected" links to a `/debate/...` URL; speech-list pagination shows totals (`N speeches`); `?format=md` output contains "## Roles" and "## Interactions"; no "passed"/"defeated" text (reuse the bills test helper).
- [ ] **Step 2: Rewrite the route** — one call to `queries.speaker_profile(conn, key)` (404 → keep the existing out-of-coverage handling for md/json; HTML 404 gets the same `resolve_speaker` suggestion list rendered as links). Speech list via `queries.list_speeches(conn, key, activity_type=..., section=..., date_from=..., date_to=..., limit=50, offset=(page-1)*50, newest_first=True)`. Chamber chips from `profile["houses"]` (both when both). Delete the `page_header` chamber query and the ad-hoc speech/debate-count queries (debate count via `COUNT(DISTINCT (date, section_header))` — note: **date**, not filename, per the CLAUDE.md schema rule — folded into `speaker_profile` as `debate_count`).
- [ ] **Step 3: Rewrite `speaker.html`** top-to-bottom in this order:
  1. Header: portrait/monogram; name; current/former badge; party timeline with years (`{{ p.party }} {{ p.first_seen[:4] }}–{{ p.last_seen[:4] }}`); electorate; chamber chip(s); roles list (`{{ r.role }} ({{ r.first_seen[:4] }}–{{ r.last_seen[:4] }})`); "first–last seen" with, when `first_seen` equals the corpus window start, the caveat "record begins at the corpus window — earlier service not shown"; link `View on Parliament of Victoria →` (`pov_url`, fallback to the PoV members search).
  2. Activity sparkline: inline SVG over `profile.monthly` (same polyline pattern as `speaker_cards.html`, wider — one x-step per month, fixed height 40).
  3. "Speaks most on": `top_sections` as links to `/debate`-search (`/search?q=...`) or `/bills/<slug>` when the title matches the bills regex (expose `bills.bill_slug` + the regex via a template-usable helper in the route).
  4. Notable speeches: four cards (First / Last / Longest / Most interjected) linking to their debates.
  5. Interactions: two columns ("Interjects on" / "Interjected by") with monogram, name → `/members/<key>`, count; footer caveat: "Named interjections recorded in Hansard — anonymous interjections aren't attributable, so these are lower bounds."
  6. Scoped Ask box: form GET → `/ask?speaker={{ profile.name|urlencode }}&q=` with placeholder "What has {{ profile.display_name }} said about…".
  7. Speech list: filter row (activity_type select from `profile.activity` values, section select from `top_sections`, date inputs) driving htmx swaps of a new `partials/member_speeches.html`; real pagination (same component as Task 10).
- [ ] **Step 4: Split the speech list into `partials/member_speeches.html`** so htmx filter swaps don't re-render the header.
- [ ] **Step 5: Run tests to green; commit** — `git commit -m "feat: member profile — roles, activity, topics, notable, interactions, scoped ask"`

---

### Task 12: aiformat + MCP surface for roles/interactions

**Files:**
- Modify: `web/app/aiformat.py` (`format_speaker`, ~line 231)
- Test: `tests/unit/` or existing aiformat test module (find `test_aiformat*` and extend)

**Interfaces:**
- Consumes: profile keys from Task 8.
- Produces: `format_speaker` output gains, after "Party record": a "Roles (observed)" section (one line per role with date range) and an "Interactions" section (top 3 gives + top 3 receives with the lower-bound caveat), plus `speeches per sitting day` in the identity line using the new honest metric with its new label. JSON format needs no change (it serialises the whole profile dict already).

- [ ] **Step 1: Extend the aiformat tests** with a fixture profile dict containing `roles`/`interactions`; assert section headers and the caveat sentence appear, and that an empty `roles` list renders no section (not an empty header).
- [ ] **Step 2: Implement; run; commit** — `git commit -m "feat: roles and interactions in speaker md format (MCP inherits)"`

---

### Task 13: Refresh pipeline + docs

**Files:**
- Modify: `scripts/refresh_corpus.sh`, `CLAUDE.md` (pipeline table + new section), `tests/e2e/test_ui.py` (extend)

- [ ] **Step 1: `refresh_corpus.sh`** — after the rebuild-speakers step, add `mine-roles`, `mine-interjections`, `fetch-portraits`, each in the same non-fatal style the script uses for generate-summaries (read the script's existing error-handling idiom and copy it exactly). Ordering: they must follow rebuild-speakers (they read `speakers`/`speaker_key`) and may precede or follow embed (they don't touch chunks) — put them straight after rebuild-speakers.
- [ ] **Step 2: `tests/e2e/test_ui.py`** — add a members journey: `/members` → filter by party → click a member → profile shows header + speech list → speech-list filter works. (Playwright isn't installed locally; the test must follow the module's existing structure so it runs where it is.)
- [ ] **Step 3: CLAUDE.md** — update the routes (`/members`), note the three new pipeline stages and the metric definition change, and the rollout checklist (below) under a "Members pages" section.
- [ ] **Step 4: Commit** — `git commit -m "feat: mining stages in corpus refresh; members e2e journey; docs"`

---

### Task 14: Full-suite verification

- [ ] `uv run pytest tests/unit tests/web tests/extract tests/integration -q` — all green (web/extract skip without tunnel; run with tunnel if available).
- [ ] `bats tests/download_hansard/` untouched-but-verify.
- [ ] Grep gate: `rg -n "page_header" web/app/routers/speakers.py` → no hits; `rg -n "'speaker_pattern'|metadata->>'speaker'" web/app` → no hits; `rg -n "\| title" web/app/templates` → no speaker names.
- [ ] Commit anything outstanding; leave the branch unpushed for review.

## Rollout (human-gated — NOT part of this plan's execution)

1. `005_members_pages.sql` on totoro as postgres; tablespace audit (expect all-nvme).
2. `hansard rebuild-speakers && hansard mine-roles && hansard mine-interjections && hansard fetch-portraits`.
3. Deploy web; smoke `/members`, `/members/<key>`, `?format=md`, `/speakers` redirect.
4. Confirm next `hansard-refresh.service` run is green end-to-end.
