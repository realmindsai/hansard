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
