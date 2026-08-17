# Hansard AI-Native Interface Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Machine-readable access to the whole Hansard corpus: `?format=md|json` on existing routes, `/llms.txt`, and a stateless MCP server at `/mcp` with 11 retrieval-only tools.

**Architecture:** One shared pure formatter (`web/app/aiformat.py`) emits coverage-enveloped markdown for web routes, MCP tools, and hansard-7pk. Shared SQL lives in `web/app/queries.py`. FastMCP (official `mcp` SDK, `stateless_http=True, json_response=True`) is mounted in the existing FastAPI app; the host lifespan runs `mcp.session_manager.run()`.

**Tech Stack:** Python, FastAPI/Starlette, psycopg2, `mcp` SDK (FastMCP v1, `>=1.9,<2`), pytest.

**Spec:** `docs/superpowers/specs/2026-08-18-hansard-ai-interface-design.md`

## Global Constraints

- Retrieval-only: never expose `/ask` synthesis as a tool.
- Every machine-readable output opens with the coverage envelope (window, counts, scope line, verbatim-not-fact caveat).
- Out-of-coverage is a first-class answer (test: "Steve Bracks").
- Full text is never truncated mid-speech; cuts are at passage boundaries and stated.
- No bill output may contain passed/defeated language.
- Open + per-IP rate-limited (reuse `web/app/rate_limit.py`); read-only DB.
- Tools never leak tracebacks — friendly error text only.
- Install new deps with `uvi add` (3-day publish-age gate). Use `git add -f` (gitignore eats `*.py`/`*.md`).
- Tests: unit tests pure (no DB); web tests use `tests/web/conftest.py` fixtures (`pg_conn`, `client`, `encoder_available`); no mocks of Pg/encoder.

---

### Task 1: `aiformat.py` — coverage envelope + speech blocks

**Files:**
- Create: `web/app/aiformat.py`
- Test: `tests/unit/test_aiformat.py`

**Interfaces (produces):**
- `SITE = "https://hansard.realmindsai.com.au"`
- `chamber_name(house: str | None) -> str` — "Legislative Council" / "Legislative Assembly" / ""
- `envelope(stats: dict, title: str, scope: str, source_url: str | None = None, notes: tuple[str, ...] = ()) -> str`
- `out_of_coverage_note(stats: dict, query: str) -> str`
- `speech_block(row: dict, *, full: bool = True) -> str`
- `format_speeches(stats, title, scope, rows, *, full=True, source_url=None, notes=()) -> str` — envelope + blocks joined by `\n\n---\n\n`
- `json_payload(stats: dict, title: str, rows: list[dict]) -> dict` — `{"coverage": {...}, "what": title, "results": [...]}`, datetimes stringified

- [ ] Write failing tests: envelope contains corpus line ("speeches," + window), scope line ("This block:"), verbatim caveat; `speech_block` full=True uses `text` (never truncates), full=False prefers `chunk_text`; block carries speaker/party/date/pdf link/speech_id; `out_of_coverage_note` names the window and says absence ≠ never spoke; `json_payload` stringifies datetime.
- [ ] Run `uv run pytest tests/unit/test_aiformat.py -q` → FAIL (module missing).
- [ ] Implement. Key shapes:

```python
def envelope(stats, title, scope, source_url=None, notes=()):
    start, end = stats.get("coverage_start"), stats.get("coverage_end")
    n = stats.get("speech_count")
    if start and end:
        cov = (f"Corpus: {n:,} speeches, {human_date(start)} – {human_date(end)}."
               if n else f"Corpus coverage: {human_date(start)} – {human_date(end)}.")
        cov += " Nothing before that window is in this index."
    else:
        cov = "Corpus coverage window unavailable."
    lines = [f"# Victorian Hansard — {title}", "", cov]
    if stats.get("last_updated"):
        lines.append(f"Record last updated: {str(stats['last_updated'])[:10]}.")
    lines.append(f"This block: {scope}.")
    lines.append("These are verbatim parliamentary records. "
                 "A member asserting something does not make it true.")
    lines += list(notes)
    if source_url:
        lines.append(f"Source: {source_url}")
    return "\n".join(lines)
```

`speech_block`: `## {display_name or speaker} ({party}, {electorate})`, meta line `human_date · chamber · section_header · activity_type`, body, cite line `speech_id: {id} · [Official PDF](pdf_url)`.
- [ ] Run tests → PASS. Commit `feat(ai): shared coverage-enveloped formatter`.

### Task 2: `aiformat.py` — debate / sitting / bill / speaker / search renderers

**Files:** Modify `web/app/aiformat.py`; Test `tests/unit/test_aiformat.py`

**Interfaces (produces):**
- `format_debate(stats, section, date, turns, part=1, per_part=40) -> str` — whole-turn pagination; header states "part N of M, turns X–Y of T" when cut
- `format_sitting(stats, date, debates) -> str` — overview table lines (section · house · contributions · speakers), pointers not full text
- `format_bill(stats, bill) -> str` — stage timeline + "Also raised in"; NEVER emits passed/defeated/failed/rejected wording
- `format_bills_index(stats, bills, total) -> str`
- `format_speaker(stats, profile) -> str` — identity, party timeline rows, activity breakdown, recent speeches with ids
- `format_search_results(stats, query, mode, rows, scope_note) -> str` — excerpt blocks (full=False) with speech_ids

- [ ] Failing tests: debate pagination cuts at turn boundaries and states counts; bill output for a synthetic bill dict has stages in order and matches `re.search(r"passed|defeated|failed|rejected", out, re.I) is None`; sitting output lists sections without speech text; speaker output shows party timeline.
- [ ] Run → FAIL. Implement. Run → PASS. Commit `feat(ai): debate/sitting/bill/speaker/search renderers`.

### Task 3: `web/app/queries.py` — shared SQL (speaker resolution, debate, speeches, aggregate)

**Files:**
- Create: `web/app/queries.py`
- Modify: `web/app/routers/debates.py` (use `fetch_debate`)
- Modify: `web/app/search.py` (`hybrid_search` gains `date_from`, `date_to`, `activity_type` keyword filters appended to `speech_where_parts`)
- Test: `tests/web/test_queries.py` (needs `pg_conn`)

**Interfaces (produces):**
- `fetch_debate(conn, sitting_date, section) -> list[dict]` — same SELECT the debates router runs today (speaker, text, date, page_no, sequence_id, house, pdf_url, party, electorate, display_name, plus `s.id`), ordered by sequence_id
- `fetch_speeches_by_ids(conn, ids: list[int]) -> list[dict]` — full text + summary + representative_quote + metadata, cap enforced by caller
- `resolve_speaker(conn, query) -> dict` — `{"verdict": "matched"|"ambiguous"|"not_in_corpus", "candidates": [rows]}`; exact `canonical_key` match first, else `name/display_name/electorate ILIKE %q%` ordered by speech_count DESC LIMIT 8 (1 hit with clear lead → matched)
- `speaker_profile(conn, key, year=None) -> dict | None` — speakers row + `speaker_parties` timeline + activity_type counts + top sections + 10 recent speeches (id, date, section_header, summary)
- `list_speeches(conn, key, date_from=None, date_to=None, activity_type=None, limit=50, offset=0) -> tuple[list[dict], int]`
- `aggregate(conn, group_by, query=None, speaker_key=None, party=None, house=None, activity_type=None, date_from=None, date_to=None, limit=100) -> list[dict]` — group_by ∈ month/year/party/speaker/activity_type/house via whitelist dict (`left(s.date,7)`, `left(s.date,4)`, …); with `query`: `JOIN chunks c ON c.speech_id = s.id WHERE c.tsv @@ plainto_tsquery('english', %(q)s)` counting `DISTINCT s.id`; without: plain speeches count. Dates compared lexicographically (TEXT ISO). ValueError on unknown group_by.
- `nearest_sitting_days(conn, date) -> tuple[str | None, str | None]`

- [ ] Failing tests (skip silently without Pg): resolve "Steve Bracks" → `not_in_corpus`; resolve a real member (pick from `speakers` at test time) → matched with party; aggregate month counts for a common word equal a hand SQL `SELECT count(DISTINCT c.speech_id) ... WHERE left(s.date,7)=<bucket>`; fetch_debate returns ordered turns for a real (date, section) sampled from the DB; hybrid_search date filter returns only rows in range (mode=exact to avoid encoder).
- [ ] Run `uv run pytest tests/web/test_queries.py -q` (with tunnel DSN if off-box) → FAIL, implement, PASS.
- [ ] Refactor `routers/debates.py` to call `fetch_debate`; run `uv run pytest tests/web -q` → PASS. Commit `feat(ai): shared query layer (speakers, debates, aggregate)`.

### Task 4: Layer 1 — `?format=md|json` + `/llms.txt`

**Files:**
- Modify: `web/app/routers/search.py` (GET /search accepts `q`, `mode`, `speaker`, `party`, `chamber`, `format`), `web/app/routers/speakers.py:211` (`/speaker/{name}`), `web/app/routers/debates.py`, `web/app/main.py` (`/sittings/{date}`, `/bills`, `/bills/{slug}`, new `/llms.txt`)
- Test: `tests/web/test_machine_formats.py`

**Interfaces:** each route grows `format: str = Query(default="")`; on `md` returns `PlainTextResponse(media_type="text/markdown; charset=utf-8")` via aiformat; on `json` returns `JSONResponse(aiformat.json_payload(...))`; anything else unchanged HTML. `/llms.txt` renders from `corpus_stats()`: what the corpus is, window+counts, the six machine-readable routes with the format params, the MCP endpoint URL, and the caveats (nothing pre-window; verbatim-not-fact; pdf_url is the citation).

- [ ] Failing tests: `GET /search?q=housing&mode=exact&format=md` → 200, text/markdown, contains "Corpus:" and "This block:"; same with `format=json` → coverage key; `GET /speaker/<real key>?format=md` contains party timeline; `GET /bills/<real slug>?format=md` has no passed/defeated language; `GET /llms.txt` mentions `/mcp` and the window; HTML routes unchanged (200, text/html) when format omitted.
- [ ] FAIL → implement → PASS (`uv run pytest tests/web/test_machine_formats.py -q`). Commit `feat(ai): format=md/json on browse routes + llms.txt`.

### Task 5: MCP server — dependency, tools, mount, rate limit

**Files:**
- Modify: `pyproject.toml` via `uvi add "mcp>=1.9,<2"`
- Create: `web/app/mcp_server.py`
- Modify: `web/app/main.py` (lifespan + mount + middleware)
- Test: `tests/web/test_mcp.py`

**Interfaces (produces):** module-level `mcp = FastMCP("victorian-hansard", stateless_http=True, json_response=True)`; 11 `@mcp.tool()` functions returning markdown `str`, every one wrapped by a `@safe` decorator that catches Exception and returns guidance text (never a traceback):

`corpus_coverage()`, `resolve_speaker(query)`, `get_speaker(key, year=None)`, `search_hansard(query, mode="semantic", speaker=None, party=None, house=None, activity_type=None, date_from=None, date_to=None, limit=20)` (limit clamped ≤50; offset via fetch limit+offset and slice), `get_speech(ids: list[int])` (cap 20), `get_debate(date, section, part=1)`, `get_sitting(date)` (bad date → nearest sitting days), `list_bills(year=None, q="")`, `get_bill(slug)`, `aggregate(group_by, query="", speaker="", party="", house="", activity_type="", date_from="", date_to="")` (description states: keyword matching only — semantic similarity has no count cutoff), `list_speeches(speaker, date_from="", date_to="", activity_type="", limit=50, offset=0)`.

Every docstring is prescriptive ("Call this when…") — per claude-api guidance, trigger conditions in descriptions measurably improve tool selection. Every result opens with the coverage envelope.

Mount (documented FastMCP pattern — host lifespan must run the session manager because a mounted sub-app's lifespan never executes):

```python
# main.py lifespan
from web.app.mcp_server import mcp as hansard_mcp
async with hansard_mcp.session_manager.run():
    yield
# after all routes are registered:
app.mount("/", hansard_mcp.streamable_http_app())   # serves at /mcp

@app.middleware("http")
async def mcp_rate_limit(request, call_next):
    if request.url.path.startswith("/mcp"):
        ip = request.client.host if request.client else "unknown"
        if not rate_limit.allow(f"mcp:{ip}", 1.0):
            return JSONResponse({"error": "rate_limited"}, status_code=429)
    return await call_next(request)
```

- [ ] `uvi add "mcp>=1.9,<2"`; commit lockfile with the code at task end.
- [ ] Failing tests (direct tool-function calls with real DB, plus one HTTP smoke):

```python
def test_bracks_out_of_coverage(pg_conn):
    from web.app import mcp_server
    out = mcp_server.resolve_speaker.fn("Steve Bracks") if hasattr(mcp_server.resolve_speaker, "fn") \
          else mcp_server._resolve_speaker_impl("Steve Bracks")
    assert "not" in out.lower() and "corpus" in out.lower()
    assert "2018" in out          # names the window
    assert "never spoke" in out   # absence-is-not-evidence sentence

def test_every_tool_carries_coverage(pg_conn): ...  # call each tool, assert "Corpus" in result

def test_mcp_http_initialize(client):
    r = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-03-26",
                   "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}},
        headers={"Accept": "application/json, text/event-stream"})
    assert r.status_code == 200
```

(Implementation note: keep plain `_impl` functions and register thin `@mcp.tool()` wrappers, so tests call impls directly.)
- [ ] FAIL → implement → `uv run pytest tests/web/test_mcp.py -q` PASS; full suite `uv run pytest tests/unit tests/web tests/extract -q` PASS. Commit `feat(mcp): stateless MCP server with 11 retrieval tools at /mcp`.

### Task 6: Acceptance sweep + docs + deploy

**Files:** Modify `CLAUDE.md` (AI-interface section), `tests/web/test_mcp.py` / `test_machine_formats.py` (any acceptance gap)

- [ ] Verify remaining spec acceptance items have tests: exact-quote round-trip (search mode=exact → get_speech(id) contains the phrase + pdf_url); bill outputs guard (md + MCP); aggregate vs hand SQL. Add any missing; run full suite → PASS.
- [ ] Add CLAUDE.md section documenting `/llms.txt`, format params, `/mcp`, and the shared-formatter rule for hansard-7pk. Commit `docs: record AI-native interface conventions`.
- [ ] `git fetch origin && git rebase origin/master && git push`.
- [ ] Deploy on totoro: `ssh totoro 'cd /tank/code/hansard && git pull --ff-only && uv sync && sudo systemctl restart hansard'`; verify `curl -s https://hansard.realmindsai.com.au/llms.txt | head` and the `/mcp` initialize POST from totoro; report results.
- [ ] Update bead: `bd update hansard-a7e` notes + close if acceptance met.
