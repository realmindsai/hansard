# Probe findings: pagination URL pattern + IW_BATCHSIZE behaviour

Probe script: `explore/probes/api_pagination.sh`
Captured artifacts: `explore/probes/api_pagination_artifacts/`
Run log: `explore/probes/api_pagination_artifacts/run_log.txt`

Probe target query: 14 August 2024 sitting day, categories 59;60, term "the" — chosen because it is a busy day in the spec (~309 results expected).

## Decision (load-bearing — Task 5.0 reads this)

**Use the path-based pagination form `/isysquery/<uuid>/<start>-<end>/list/` and request the full window in one shot, e.g. `1-100`. Do NOT rely on `IW_BATCHSIZE=100` on the search endpoint — it is silently clamped to 50.**

The UUID is extracted from any `href="/isysquery/<uuid>/..."` link in the page-1 HTML returned by `/search`. Subsequent windows are then fetched as `/isysquery/<uuid>/101-200/list/`, `/isysquery/<uuid>/201-300/list/`, etc.

## Pagination forms tested

| Candidate | URL pattern | Result | Result-member count |
|---|---|---|---|
| **A. Path range, `/list/`** | `/isysquery/<uuid>/<start>-<end>/list/` | **WORKS** | 10 (for `11-20`), 10 (for `21-30`), **100** (for `1-100`) |
| A'. Path page, `/results/` (originally hypothesised) | `/isysquery/<uuid>/<page>/results/` | 404 | n/a |
| B1. `IW_FIELD_TARGET=NEXT` query param | `/search?...&IW_FIELD_TARGET=NEXT` | Returns **page 1** (param ignored) | 10 |
| B2. `page=2` query param | `/search?...&page=2` | Returns **page 1** (param ignored) | 10 |
| B3. `IW_FIELD_PAGENO=2` query param | `/search?...&IW_FIELD_PAGENO=2` | Returns **page 1** (param ignored) | 10 |

The "page 1" responses for B1/B2/B3 were byte-identical (same 326277-byte size and same result-member count as `p1_bs10.html`), confirming the parameters were silently dropped.

The original spec hedge-candidate `/isysquery/<uuid>/<page>/results/` (e.g. `.../2/results/`) returns 404. The actual format observed in page-1 anchors is `/<start>-<end>/list/` (range-style window, not page index, and `/list/` not `/results/`). The probe was extended live to test this once the anchor dump revealed the format; both `11-20` and `21-30` returned valid pages with 10 result-member nodes each.

## IW_BATCHSIZE=100 behaviour

| Request | Returned | Verdict |
|---|---|---|
| `IW_BATCHSIZE=10` on `/search` | 10 result-members | baseline |
| `IW_BATCHSIZE=100` on `/search` | **50** result-members | **clamped** — server caps `/search` at 50 |
| Path window `1-100` via `/isysquery/<uuid>/1-100/list/` | **100** result-members | **honoured** |

So the path-based endpoint accepts arbitrarily wide windows where the search endpoint clamps. This is what makes the decision unambiguous: do the page-1 fetch via `/search` to get the UUID and total count, then do all subsequent fetches via path-windowed `/list/` URLs at 100-per-window.

## Rate limiting

No HTTP 429 or rate-limit responses observed across the 9 requests in this probe (`grep -i 429 run_log.txt` is empty). All requests succeeded except the two 404s for the non-existent `/results/` form. No throttling or back-off was triggered.

## Implementation note for Task 5.0

`client.fetch_enum_page_subsequent(uuid, start, end)` should request:

```
GET https://hansard.parliament.vic.gov.au/isysquery/{uuid}/{start}-{end}/list/
```

with the same `User-Agent` header. The page-1 fetcher should parse one of the `/isysquery/<uuid>/...` anchors out of the `/search` response to obtain `uuid`, then loop `1-100`, `101-200`, ... until fewer than 100 result-member nodes are returned (or the total-matching count is reached).
