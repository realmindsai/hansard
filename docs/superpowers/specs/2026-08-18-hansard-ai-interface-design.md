# Hansard AI-native interface — design

Date: 2026-08-18
Beads: hansard-a7e (MCP server), shared formatter with hansard-7pk (copy-for-AI)
Status: approved in brainstorming session 2026-08-18

## Problem

The corpus is only reachable by a human with a browser. An agent pointed at the
site today scrapes HTML chrome, gets truncated snippets, no citations, and no
statement of what the corpus covers — so it answers confidently from whatever it
happens to retrieve. The sharpest failure is coverage: the corpus starts
19 Dec 2018, and a question about (say) Steve Bracks returns nothing, which
invites the calling AI to fill the silence. "Outside the corpus window" must be
a first-class answer, distinct from "no matches".

## Decisions (settled with dw 2026-08-18)

1. **Retrieval-only.** The MCP surface returns the verbatim record plus
   citations; the calling AI does its own reasoning. `/ask` synthesis is NOT
   exposed as a tool. Per-speech `summary` / `representative_quote` ride along
   as metadata only.
2. **Open + per-IP rate-limited.** No auth. Reuse `web/app/rate_limit.py`
   (~60 req/min, friendly 429). Middleware seam kept so a token check is a
   one-line flip later.
3. **Mounted in the FastAPI app.** FastMCP (official `mcp` Python SDK — do not
   hand-roll the protocol) mounted at `/mcp` in the existing service on
   totoro:8200, already proxied at hansard.realmindsai.com.au. Streamable-HTTP
   transport.
4. **Both layers, one spec.** Layer 1 (`?format=md|json` + `/llms.txt`) ships
   first; the MCP tools reuse the proven formatter.
5. **~11 narrow tools**, each with a prescriptive "call this when…"
   description, rather than polymorphic query tools or SQL passthrough.

## Use cases designed against

1. Position synthesis — "Summarise Jacinta Allan's position on housing since
   2023." (resolve speaker → scoped search → full texts + citations)
2. Out-of-coverage — "What did Steve Bracks say about the Commonwealth Games?"
   → explicit "outside corpus window", never an empty list.
3. Bill lifecycle — "Trace the Youth Justice Bill 2024 — who opposed it at
   second reading and why?"
4. Quote verification — "Did MP X actually say '…'? Show the exact context."
   (exact-mode search → full speech → PDF citation)
5. Debate reconstruction — "The full bail reform debate of 2025-03-18, in
   order."
6. Cross-party comparison — "Contrast Labor vs Greens language on native
   forestry." (party-filtered parallel retrieval)
7. Trend over time — "When did 'machete' first appear and how often per month
   since?" (aggregation — new capability, the website cannot do this)
8. Day-in-parliament — "What happened on 2025-06-04?"
9. Member activity profile — "What has the member for Hawthorn been active on
   this year?" (resolve by electorate, then activity breakdown)
10. Question-time accountability — "What was asked of the Health Minister in
    question time this month?" (activity_type facet)
11. Local issue scan — "Has anyone raised the Frankston line level crossings?"
12. Bulk research export — "Every speech by X mentioning Y, full text, for
    offline coding." (pagination + size-aware full-text retrieval)

## Architecture

```
web/app/aiformat.py      shared formatter (this spec + hansard-7pk)
web/app/mcp_server.py    FastMCP server, mounted at /mcp in main.py
existing routers         gain ?format=md|json
/llms.txt                static-ish route describing the whole surface
```

- **`aiformat.py`** — pure functions `(header_ctx, rows) → markdown`. Every
  output opens with the coverage envelope: corpus window, total counts, what
  this block is ("20 of 186 matching speeches, full text"), the
  verbatim-not-fact caveat, and a source URL. Full text is never truncated
  mid-speech; any cut is at a passage boundary and stated in the header.
  Unit-testable without Postgres.
- **`mcp_server.py`** — tools call the same query modules the routers use
  (`search.hybrid_search`, `bills.py`, `sittings.py`, `corpus.py`, `db.py`).
  Speaker queries currently inline in `routers/speakers.py` are extracted to a
  shared module as part of this work.
- Read-only DB access throughout. Tools catch all exceptions and return
  guidance text — never a traceback (mirrors the `/ask` FRIENDLY_ERROR
  discipline).

## Tool surface (retrieval-only)

| Tool | Signature (essentials) | Use cases |
|---|---|---|
| `corpus_coverage` | () → window, counts, houses, last-updated, known limitations | all |
| `resolve_speaker` | (query: name or electorate) → candidates with canonical key, party timeline, house, speech count, first/last dates; verdict `matched` / `ambiguous` / `not_in_corpus` | 1, 2, 9 |
| `get_speaker` | (key, year?) → profile: identity, party timeline, activity breakdown by type/section, recent speeches | 1, 9 |
| `search_hansard` | (query, mode=semantic\|keyword\|exact, speaker?, party?, house?, activity_type?, date_from?, date_to?, limit≤50, offset) → ranked excerpts + speech_ids + total_matching + top-party/speaker facets | 1, 4, 6, 10, 11 |
| `get_speech` | (ids: list, ≤20) → full verbatim text + summary + representative_quote + metadata + pdf_url | 4, 12 |
| `get_debate` | (date, section, part?) → ordered full-text turns; big debates paginate by whole turns | 3, 5 |
| `get_sitting` | (date) → day overview: chambers, sections in order, speech counts, bills touched (pointers, not full text) | 8 |
| `list_bills` | (year?, q?) → titles + slug + stage summary | 3 |
| `get_bill` | (slug) → stage timeline with dates/chambers + "also raised in" + debate pointers; never a passed/defeated claim | 3 |
| `aggregate` | (query?, group_by=month\|year\|party\|speaker\|activity_type\|house, filters) → counts. Keyword/exact only — semantic similarity has no match cutoff to count, and the tool description says so | 7 |
| `list_speeches` | (speaker_key, date_from?, date_to?, activity_type?, limit/offset) → chronological ids + summaries for bulk walking | 12 |

Every tool result is markdown from `aiformat.py`, coverage envelope first.

## Out-of-coverage semantics

- `resolve_speaker` miss → `not_in_corpus`: "No member by this name has spoken
  in the corpus window (19 Dec 2018 – <last>). A member who left Parliament
  before Dec 2018 will not appear here; this is not evidence they never
  spoke." Distinct from an empty search result.
- Date filters before 2018-12: results still returned; header states
  "requested range starts before corpus coverage; results begin 19 Dec 2018."
- `get_sitting` / `get_debate` on a non-sitting date: error text names the
  nearest sitting days either side.

## Layer 1 — machine-readable HTTP

- `?format=md` and `?format=json` on `/search`, `/speaker/{key}`,
  `/debate/{filename}/{section}`, `/sittings/{date}`, `/bills`,
  `/bills/{slug}` — same rows the page renders, via `aiformat.py` (md) or
  plain serialization (json).
- `/llms.txt` — corpus description, coverage window, caveats, the format
  params, and the MCP connect URL.

## Size, errors, abuse

Search limit default 20 / max 50; `get_speech` batch cap 20; debates paginate
by whole turns with counts stated. Speeches average ~744 chars but run to
~12k — sizes are reported, never silently truncated. Everything read-only;
rate limit per decision 2.

## Testing

- `tests/unit/` — `aiformat.py` pure-function tests: header correctness,
  passage-boundary cuts, coverage line always present.
- `tests/web/` — `?format=md|json` routes, `/llms.txt`, MCP tools exercised
  through an in-process MCP client over ASGI (real DB, existing conventions).
- Acceptance (from the bead):
  - Bracks → explicit out-of-coverage signal, not an empty result.
  - Coverage envelope present in every tool result.
  - Exact-quote verification round-trips to a resolvable citation.
  - Bill output contains no passed/defeated language (extends existing guard
    test).
  - Aggregate counts match a hand SQL check.

## Out of scope

- `/ask` synthesis as a tool (decision 1).
- Auth tokens (decision 2; seam only).
- Pre-2018 corpus (Phase 1 boundary).
- The clipboard UI of hansard-7pk — that bead consumes `aiformat.py` but its
  frontend control is its own work.
