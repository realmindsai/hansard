#!/usr/bin/env bash
# Determine how the Hansard API exposes page 2+ of a multi-page result set,
# and whether IW_BATCHSIZE=100 is honoured.
# Captured HTML is preserved under explore/probes/api_pagination_artifacts/
# so the executor can inspect raw responses if anything looks unexpected.
set -eu
UA="Mozilla/5.0 hansard-research-probe (dewoller@gmail.com)"
ART="explore/probes/api_pagination_artifacts"
mkdir -p "$ART"

# 1. Page 1 baseline at BATCHSIZE=10 → ~309 results expected, multiple pages.
curl -fsS -G --user-agent "$UA" \
  --data-urlencode "IW_DATABASE=*" \
  --data-urlencode "IW_FILTER_CATEGORY_LIKE=59;60" \
  --data-urlencode "IW_FIELD_ADVANCE_AND=the" \
  --data-urlencode "IW_FIELD_IN_SittingYear=2024" \
  --data-urlencode "IW_FIELD_IN_SittingMonth=August" \
  --data-urlencode "IW_FIELD_IN_SittingDay=14" \
  --data-urlencode "IW_BATCHSIZE=10" \
  -o "$ART/p1_bs10.html" \
  "https://hansard.parliament.vic.gov.au/search"
UUID=$(grep -oE 'isysquery/[a-f0-9-]+' "$ART/p1_bs10.html" | head -1 | sed 's|isysquery/||' || true)
echo "page-1 UUID: ${UUID:-<not found>}"

# 2. Look for "next page" anchors in the HTML.
echo "--- candidate pagination anchors in p1_bs10.html ---"
grep -oE 'href="[^"]*"' "$ART/p1_bs10.html" | grep -iE "page|next|isysquery" | sort -u | head -30 \
  > "$ART/anchor_dump.txt"
cat "$ART/anchor_dump.txt"

# 3. Candidate A: path-based numeric-range list view.
# The API uses /isysquery/<uuid>/<start>-<end>/list/ — NOT a /results/ page index.
# Confirmed during the first probe run; ranges 1-100, 11-20, 21-30 all return real data.
if [ -n "${UUID:-}" ]; then
  for range in 1-100 11-20 21-30; do
    curl -fsS -o "$ART/cand_path_list_${range}.html" --user-agent "$UA" \
      "https://hansard.parliament.vic.gov.au/isysquery/$UUID/${range}/list/" || echo "  cand path list ${range} failed"
    echo -n "  list/${range}: "
    grep -oE '\b[0-9,]+\s+results?' "$ART/cand_path_list_${range}.html" 2>/dev/null | head -1 || echo "(no result count)"
  done
fi

# 4. Candidate B: query-parameter pagination
for param in "IW_FIELD_TARGET=NEXT" "page=2" "IW_FIELD_PAGENO=2"; do
  safe=$(echo "$param" | tr '=' '_')
  curl -fsS -G --user-agent "$UA" \
    --data-urlencode "IW_DATABASE=*" \
    --data-urlencode "IW_FILTER_CATEGORY_LIKE=59;60" \
    --data-urlencode "IW_FIELD_ADVANCE_AND=the" \
    --data-urlencode "IW_FIELD_IN_SittingYear=2024" \
    --data-urlencode "IW_FIELD_IN_SittingMonth=August" \
    --data-urlencode "IW_FIELD_IN_SittingDay=14" \
    --data-urlencode "IW_BATCHSIZE=10" \
    --data-urlencode "$param" \
    -o "$ART/cand_q_${safe}.html" \
    "https://hansard.parliament.vic.gov.au/search" || echo "  cand $param failed"
done

# 5. BATCHSIZE=100 viability
curl -fsS -G --user-agent "$UA" \
  --data-urlencode "IW_DATABASE=*" \
  --data-urlencode "IW_FILTER_CATEGORY_LIKE=59;60" \
  --data-urlencode "IW_FIELD_ADVANCE_AND=the" \
  --data-urlencode "IW_FIELD_IN_SittingYear=2024" \
  --data-urlencode "IW_FIELD_IN_SittingMonth=August" \
  --data-urlencode "IW_FIELD_IN_SittingDay=14" \
  --data-urlencode "IW_BATCHSIZE=100" \
  -o "$ART/p1_bs100.html" \
  "https://hansard.parliament.vic.gov.au/search"

echo "--- artifact summary ---"
ls -la "$ART"
