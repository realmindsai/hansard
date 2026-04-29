# Feature backlog

Ideas to brainstorm later. Not yet specced. Each entry should give enough context that you (or me) can pick it up cold and brainstorm it through `/superpowers:brainstorming` without re-explaining.

---

## Copy-as-Markdown buttons everywhere

**Captured:** 2026-04-30
**Source:** during web tests dev-box-runnable spec, Doctor Dee

### Why

The Hansard corpus is the kind of content that wants to be pasted into an AI for further analysis (synthesis across debates, draft a constituent reply, summarise a member's positions over time, etc.). Right now there's no clean way to extract a chunk of well-formatted text — you can copy from the rendered HTML but you get clipboard-eating tag soup, lost speaker/date metadata, broken quote characters, etc. A "copy as Markdown" button wherever a meaningful chunk is on screen would unlock a workflow.

### Scope sketch

Buttons live on every page that shows substantial content:

- **`/speaker/<name>`** — "Copy speaker profile" → header (name, party, electorate, dates active, speech count) + every speech grouped by sitting date as Markdown.
- **`/debate/<filename>/<section>`** — "Copy debate" → debate header + every speaker turn as a Markdown block, in order, with speaker prefix lines preserved.
- **`/search` results** — "Copy all N results" (and per-card copy) → search hits as Markdown with snippets, speaker/date/debate-title headers per hit.
- **`/ask` answer** — "Copy answer + sources" → the LLM answer body + the rich source cards rendered as numbered Markdown blockquotes.
- **Each individual speech card** anywhere it appears — per-card copy giving just that one speech as Markdown.

Optimised for pasting into Claude / ChatGPT / etc.: real headers (`##`), real blockquotes (`>`), straight quotes (no smart quotes), explicit speaker/date/debate-title metadata, full PDF URL + canonical isysquery URL footer for traceability.

### Open design questions

1. **Clipboard, or download `.md` file?** Clipboard is the natural fit for the "paste into AI" workflow. Long debates can be 100+ KB; some browsers truncate large clipboards. A "download as .md" alternative is cheap to add and avoids the limit.
2. **Header format** — should each speech use `###` (h3) so a debate is a hierarchy, or `##` (h2) for flatness? Does the AI care?
3. **Footer with provenance** — every Markdown blob ends with a "Source: hansard.realmindsai.com.au/<path> · Vic Parliament Hansard <date>" footer so the LLM and the human reader both know what it is.
4. **Selection vs whole-page copy** — only whole-card or whole-page, or also "copy this paragraph"? Browser-native selection already handles per-paragraph; building UI for it adds complexity for marginal value.
5. **Server-side or client-side rendering?** Server-side is more controllable (one source of truth for the Markdown shape) but means a separate `Accept: text/markdown` route for every page. Client-side is just a JS function that walks the rendered DOM. Probably client-side for v1 simplicity.

### Implementation hint (not a commitment)

Single shared JS module `web/app/static/copy-as-markdown.js`. Each "copy" button has `data-copy-target="<css-selector>"` and `data-copy-shape="speech|debate|search|ask|speaker"`. The module reads the target DOM, applies the shape-specific transform to Markdown, hits `navigator.clipboard.writeText()`, flashes a "Copied" toast.

### Acceptance criteria (rough)

- Pasting the output into ChatGPT / Claude produces something that reads like a clean transcript, not stripped HTML.
- Speaker names, dates, debate titles all preserved.
- Quotes are straight; em/en dashes survive.
- Per-page button labelled clearly so a screen reader user can find it.
- One-pass click → text on clipboard. No multi-step modal.

---

## Test isolation: don't TRUNCATE shared tables on production Pg

**Captured:** 2026-04-30
**Source:** while debugging "Today + Members hang" — Doctor Dee

### Why

`tests/extract/test_store.py::test_rebuild_speakers_aggregates_from_speeches` calls `rebuild_speakers(conn)` which issues `TRUNCATE speakers; INSERT ... ` inside a transaction, expecting the conftest rollback to undo it. That works in normal cases. But when the test session terminates mid-flight (SSH tunnel drop, ssh-agent wedge, broken pipe, ctrl-C from a slow run), the transaction stays open in `idle in transaction` state holding an `AccessExclusiveLock` on `speakers`. Every subsequent reader on `/` and `/speakers` queues behind it indefinitely.

This bit us live: 52 minutes of stuck transactions blocked every home + members request on the production site until I killed the backends manually.

### Options to discuss when brainstormed

1. **Idle-in-transaction timeout on the Pg side.** Set `idle_in_transaction_session_timeout = '5min'` for the `hansard_svc` role so any abandoned txn auto-aborts. Server-wide config, no test changes needed. Trade-off: legitimate long-running app txns also subject to it (probably fine — none in current code).
2. **Test-side: use a savepoint pattern.** Wrap each test in `BEGIN; SAVEPOINT t; ... ROLLBACK TO SAVEPOINT t;` so destructive ops can't leak past the test. More invasive — requires conftest changes and possibly per-test wiring.
3. **Test-side: target a dedicated test schema.** `CREATE SCHEMA hansard_test` with mirrored tables; tests run against that. No production locks possible. Heavier setup; worth it if test churn becomes a recurring problem.
4. **Make `rebuild_speakers` use DELETE instead of TRUNCATE.** DELETE acquires only a `RowExclusiveLock` (compatible with concurrent reads). Slower but production-safe. Test stays correct.

Lean toward **1** as the cheap immediate fix (one `ALTER ROLE`) plus **4** as a more durable code change. **2** and **3** are over-engineering for the current scale.

### Acceptance criteria (rough)

- An aborted test (kill -9 mid-run, ssh tunnel drop) does NOT leave the production web app blocked on `speakers` for more than the timeout window (a few minutes max, ideally seconds).
- `rebuild_speakers` continues to work correctly during normal extraction runs.
- A regression test (e.g. simulate kill mid-test in CI) covers the case.

---
