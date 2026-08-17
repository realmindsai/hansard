# Bills index — design

**Status:** proposed, awaiting review
**Bead:** hansard-gx0 (split from hansard-cbi)
**Date:** 2026-08-18

## Why

`Topics & Bills` is a nav item pointing at a hardcoded "Coming soon." stub. Of the
three such stubs, Sittings has been built and Reading room dropped; this is the
last one. A nav item is a promise, so it either gets finished or comes out.

Bills are also the missing third axis. The site can be read by **speaker**
(`/speaker/<name>`), by **day** (`/sittings/<date>`), and by **meaning**
(search, Ask). It cannot be read by **the thing Parliament was actually deciding**,
which is how legislation is followed: a bill runs across many sitting days and
several stages, and no existing page assembles it.

## Findings that changed the design

The bead assumed bill identity needed the same canonicalisation as speaker
identity. **That was wrong**, and the correction makes this much smaller:

| Assumption in the bead | What the data says |
|---|---|
| Variant titles for one bill need merging | The full title *is* the identity: 568 distinct bill titles, 568 after whitespace normalisation |
| Strip parentheticals to canonicalise | The parenthetical is the *distinguishing* part. Stripping it merges five different bills — `JUSTICE LEGISLATION AMENDMENT (POLICE AND OTHER MATTERS) BILL 2025`, `(MISCELLANEOUS)`, `(COMMUNITY SAFETY)`, `(VICARIOUS LIABILITY FOR CHILD ABUSE)`, `(FAMILY VIOLENCE, STALKING AND OTHER MATTERS)` — into one |
| Topics and bills are one feature | They have opposite tractability. 70% of the 13,025 non-bill section headers appear on exactly one day; an A–Z topic index is a 13,000-row wall |

And one thing nobody had noticed: **`activity_type` is a full legislative
lifecycle.** The Pandemic Management Bill 2021 traces end to end from the corpus
alone — introduction and first reading (26 Oct 2021), statement of compatibility,
second reading (56 speeches), referral to committee, committee (899 speeches),
third reading, Council's and Assembly's amendments, royal assent (8 Feb 2022).

So the expensive part of this feature already exists in the data. What remains is
presentation.

## Scope

**Bills only.** The nav item is renamed `Bills`. Topics are not built: search
already answers "what was said about X" better than a list of 13,000 mostly
one-off headers would, and shipping a wall would undo the trust work in
hansard-bzq. If topics are ever wanted, they need their own design with a
recurrence threshold — noted as a follow-up, not carried here.

## Identifying a bill

A bill is a `section_header` **ending** in `BILL <year>`:

```sql
section_header ~* 'BILL\s+(19|20)[0-9]{2}\s*$'
```

544 of the 568 headers containing the word "BILL" match. The looser
`\mBILL\M` test admits false positives that are **people named Bill** —
`BILL CHANDLER`, `BROTHER BILL FIRMAN`, `WILLIAM ‘BILL’ CHURCH, OAM` — which are
condolence motions and tributes. No tribute ends in `BILL <year>`.

Deliberately excluded, and why:

- **Year-less bill references** (`FIRE SERVICES BILL`, `BILL BRIEFINGS`) — cannot
  be tied to a specific bill, so they would be an entry with no identity.
- **`BUDGET PAPERS <years>`** — carries second- and third-reading activity, so it
  is bill-*like* business, but it is not a bill. Excluding it is a judgement:
  including it would mean the index contains something the reader cannot look up
  in the statute book.

Both exclusions are stated on the page, not left implicit.

## Status: report stages, never assert an outcome

**The page must not claim a bill passed or failed.** Royal assent is recorded for
only **157 of 568** bills (28%), while **392** reached third reading. Hansard often
does not debate assent as a separate item, so its absence is not evidence of
failure — 235 bills reached third reading with no recorded assent. Labelling those
"not passed" would be a factual error of exactly the kind `/about-data` warns
readers about, on the one page where a reader is most likely to take the site's
word for a legal fact.

So the page shows:

- **Last recorded stage** — the latest stage present in the record, with its date.
- **The stage timeline** — every stage observed, in legislative order.
- **An explicit caveat**: stages shown are those recorded in Hansard; absence of a
  stage does not mean it did not happen.

A reader who sees `Third reading · 2 Dec 2021` can draw their own conclusion. The
site does not draw it for them.

Deriving a status from an external source (Parliament's own bill tracker) is a
legitimate future enrichment and is recorded as a follow-up. It is out of scope
because it introduces a second source of truth, and this corpus is defined as
"what Hansard says".

## Data model: no schema change

Everything needed is already on `speeches`: `section_header`, `activity_type`,
`date`, `speaker_key`, `pdf_url`, `house`, `filename`.

544 distinct titles is a trivial query on NVMe, so bills are derived at request
time with a short-TTL cache, exactly as `corpus_stats()` does. No migration, no
rebuild command, nothing to keep in sync — and therefore nothing that can go
stale the way `speakers` can. This is the main reason the feature is small.

## URLs

```
/bills           index of all bills
/bills/<slug>    one bill
```

`<slug>` is derived deterministically from the title:
`health-legislation-amendment-information-sharing-bill-2023`. Resolution walks the
544 titles from the cached map, so no slug column is stored and a title that
changes cannot orphan a URL silently — it 404s, which is the honest outcome.

Slugs must be stable across restarts (they are a pure function of the title) and
collision-checked at build time; a collision fails loudly in a test rather than
silently serving the wrong bill.

## Pages

### `/bills` — index

Follows the members-table lessons (hansard-ws5): bounded by default, sortable,
with visible filter state.

- Newest first by last recorded activity; 30 shown with an explicit "show all".
- Columns: bill title (sentence-cased at render), last recorded stage, date range,
  members who spoke, contributions.
- Filters: year, and a title search. Both reflect their active state.
- Sort: last activity, contributions, members, title.

### `/bills/<slug>` — one bill

- Sentence-cased title; the verbatim Hansard title shown once as the formal name.
- Last recorded stage and date, with the caveat sentence beneath it.
- **Stage timeline** in legislative order: stage, date range, contribution count,
  each linking to that day's debate.
- Members who spoke, with party, ordered by contribution count — reported as
  participation only. The page must not characterise anyone as for or against;
  that is an inference the corpus does not support, and the same reasoning that
  keeps a verdict off the status line keeps it off the speakers list.
- Official PDF link per sitting day, so any passage can be verified.
- Both houses distinguished where a bill appears in each.

## Stage ordering

`activity_type` has no inherent order, so the timeline needs an explicit canonical
sequence:

```
Introduction and first reading → Introduction → Statement of compatibility
→ Statement of charter compatibility → Statement of treaty compatibility
→ Second reading → Referral to committee → Instruction to committee
→ Committee → Consideration in detail → Third reading
→ Council's amendments → Council's suggested amendments → Council's agreement
→ Assembly's amendments → Assembly's agreement → Council's and Assembly's amendments
→ Clerk's amendments → Clerk's corrections → Withdrawal → Royal assent
```

Any `activity_type` not in the list is appended in first-seen date order rather
than dropped — an unknown stage is still part of the record, and silently hiding
it would be the same class of error as the empty Activity column.

This is a pure function over `(activity_type, first_date)` and is unit-tested,
including the unknown-stage case.

## Components

| Unit | Responsibility | Depends on |
|---|---|---|
| `web/app/bills.py` | Identify bills, build the slug map, group stages into a timeline, order stages | `display` (casing, dates) |
| `web/app/templates/bills.html` | Index page | `member_controls`-style partial |
| `web/app/templates/bill.html` | One bill | — |
| routes in `main.py` | `/bills`, `/bills/<slug>` | `bills`, `db` |

Grouping and ordering are pure functions over rows so they test without a
database, matching `feed.py` and `sittings.py`.

## Testing

Unit (no database):

- Bill identification: accepts `… BILL 2026`; rejects `BILL CHANDLER`,
  `BROTHER BILL FIRMAN`, `WILLIAM ‘BILL’ CHURCH, OAM`, `BILL BRIEFINGS`,
  `FIRE SERVICES BILL`, `BUDGET PAPERS 2026–27`.
- Identity: the five `JUSTICE LEGISLATION AMENDMENT (…) BILL 2025` titles stay
  five distinct bills.
- Slugs: deterministic, stable, collision-free across all 544 titles.
- Stage ordering: canonical order respected; unknown stage appended not dropped;
  a bill with only a second reading still renders.
- Status: a bill with a third reading and no assent is **not** described as
  passed or failed.

Route (live database):

- `/bills` is a full styled page, bounded, with working sort and filter.
- `/bills/<slug>` renders a timeline; a bad slug 404s.
- The caveat sentence is present on every bill page.
- No bill page contains the words "passed" or "defeated" as a status claim.

## Out of scope, recorded as follow-ups

- **Topics** — needs a recurrence threshold and its own design.
- **External bill status** — from Parliament's bill tracker; introduces a second
  source of truth.
- **Positions for/against** — would require inference the corpus cannot support.
- **`BUDGET PAPERS`** as bill-like business.
- **`debate_title` is redundant**: it is identical to `section_header` on all
  100,517 rows. Not touched here, but worth dropping or documenting separately.
