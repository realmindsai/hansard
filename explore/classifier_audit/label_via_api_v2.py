"""
Labeller v2: adds taxonomy pre-filters and title-vs-body discrimination.

Pre-filters (no API call):
  - activity-type exact match  -> BREAK_PREFILTER
  - member-list entry (regex)  -> BREAK_PREFILTER
  - index entry (regex)        -> BREAK_PREFILTER

API result classification:
  - 0 hits                     -> BREAK_ZERO
  - hits, all in title only    -> BREAK_TITLE_ONLY
  - >=1 hit with body snippet  -> CONT_BODY
  - >50 hits (too broad)       -> AMBIG_TOO_BROAD
  - mixed                      -> AMBIG_MIXED
  - exception                  -> ERROR
"""
from __future__ import annotations

import csv
import hashlib
import re
import sys
import time
import unicodedata
from collections import Counter
from pathlib import Path

import click
import httpx
from selectolax.parser import HTMLParser

API_URL = "https://hansard.parliament.vic.gov.au/search"
USER_AGENT = "hansard-classifier-audit/0.2 (dewoller@gmail.com)"
CACHE_DIR = Path("/tmp/hansard_api_cache")
SLEEP_SECONDS = 1.0
PHRASE_MAX_CHARS = 120
TOO_BROAD_HITS = 50

ACTIVITY_TYPES = {s.lower() for s in [
    "Adjournment", "Answers to constituency questions", "Business of the house",
    "Committee", "Condolences", "Constituency questions", "Divisions",
    "Governor's speech", "Grievances", "Matters of public importance",
    "Members statements", "Ministerial statement", "Ministers statements",
    "Motions", "Papers", "Personal explanation", "Petitions", "Point of order",
    "Questions on notice", "Questions without notice", "Rulings",
    "Second reading", "Statement of compatibility", "Statements on reports",
    "Written adjournment responses",
    "Written responses to questions without notice",
    "Bills", "Members", "Notices of motion", "Royal assent", "Assembly", "Council",
    "Adjournment debate", "Procedure", "Joint committees",
]}

MEMBER_LIST_RE = re.compile(
    r"^[A-Z][A-Za-z'`\-]+(?:,)?\s+(?:Mr|Ms|Mrs|Miss|Dr|The Hon\.?|Hon\.?)\s+\([^)]+\)\s*$"
)
INDEX_ENTRY_RE = re.compile(r"^[^\n]{1,200},\s*\d+(?:\s*,\s*\d+)*\s*$")

UNICODE_FOLDS = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "­": ""})


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").translate(UNICODE_FOLDS)
    return re.sub(r"\s+", " ", text).strip()


def loose(text: str) -> str:
    # for substring matching: collapse all non-word chars to single space, lowercase
    return re.sub(r"\W+", " ", text or "").strip().lower()


def truncate(text: str) -> str:
    if len(text) <= PHRASE_MAX_CHARS:
        return text
    cut = text.rfind(" ", 0, PHRASE_MAX_CHARS)
    return text[: cut if cut > 40 else PHRASE_MAX_CHARS]


def prefilter(current: str) -> str | None:
    s = normalise(current).rstrip(":").rstrip(".")
    if s.lower() in ACTIVITY_TYPES:
        return "ACTIVITY_TYPE"
    if MEMBER_LIST_RE.match(s):
        return "MEMBER_LIST"
    if INDEX_ENTRY_RE.match(s):
        return "INDEX_ENTRY"
    return None


def fetch(client: httpx.Client, phrase: str) -> str:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(phrase.encode("utf-8")).hexdigest()
    cached = CACHE_DIR / f"{key}.html"
    if cached.exists():
        return cached.read_text("utf-8", errors="replace")
    params = {
        "IW_DATABASE": "*",
        "IW_FILTER_CATEGORY_LIKE": "59;60",
        "IW_FIELD_ADVANCE_PHRASE": phrase,
        "IW_BATCHSIZE": "10",
    }
    r = client.get(API_URL, params=params, timeout=30.0)
    r.raise_for_status()
    cached.write_text(r.text, encoding="utf-8")
    time.sleep(SLEEP_SECONDS)
    return r.text


def parse(html: str, phrase: str) -> dict:
    if "No results" in html:
        return {"count": 0, "title_hits": 0, "body_hits": 0, "first_member": "", "first_activity": "", "first_date": ""}
    tree = HTMLParser(html)
    m = re.search(r"\b(\d[\d,]*)\s+result", html)
    count = int(m.group(1).replace(",", "")) if m else 0
    loose_phrase = loose(phrase)
    titles = [loose(n.text(strip=True)) for n in tree.css("div#titlestyle a")]
    snippets = [loose(n.text()) for n in tree.css("td.contextborder")]
    title_hits = sum(1 for t in titles if loose_phrase in t)
    body_hits = sum(1 for s in snippets if loose_phrase in s)
    members = [n.text(strip=True).split("\xa0")[0].strip() for n in tree.css("span.result-member")]
    activities = [n.text(strip=True) for n in tree.css("span.activity")]
    dates = re.findall(r"\b(\d{2}/\d{2}/\d{4})\b", html)
    return {
        "count": count, "title_hits": title_hits, "body_hits": body_hits,
        "first_member": members[0] if members else "",
        "first_activity": activities[0] if activities else "",
        "first_date": dates[0] if dates else "",
    }


def classify(api: dict) -> str:
    if api["count"] == 0:
        return "BREAK_ZERO"
    if api["count"] > TOO_BROAD_HITS:
        return "AMBIG_TOO_BROAD"
    if api["title_hits"] > 0 and api["body_hits"] == 0:
        return "BREAK_TITLE_ONLY"
    if api["body_hits"] > 0 and api["title_hits"] == 0:
        return "CONT_BODY"
    if api["body_hits"] > 0 and api["title_hits"] > 0:
        return "AMBIG_MIXED"
    return "AMBIG_MIXED"


@click.command()
@click.option("--input", "input_path", default="explore/classifier_audit/sample_100.csv", show_default=True)
@click.option("--output", "output_path", default="explore/classifier_audit/sample_100_labeled_v2.csv", show_default=True)
def main(input_path: str, output_path: str):
    rows = list(csv.DictReader(open(input_path, newline="", encoding="utf-8")))
    out_fields = list(rows[0].keys()) + [
        "prefilter", "api_count", "api_title_hits", "api_body_hits",
        "api_member", "api_activity", "api_date", "derived_label",
    ]
    confusion: Counter = Counter()
    with httpx.Client(headers={"User-Agent": USER_AGENT}) as client, \
         open(output_path, "w", newline="", encoding="utf-8") as fout:
        writer = csv.DictWriter(fout, fieldnames=out_fields)
        writer.writeheader()
        for i, row in enumerate(rows, 1):
            pf = prefilter(row["current_text"])
            if pf:
                api = {"count": -1, "title_hits": 0, "body_hits": 0, "first_member": "", "first_activity": "", "first_date": ""}
                label = "BREAK_PREFILTER"
            else:
                phrase = truncate(normalise(row["current_text"]))
                try:
                    api = parse(fetch(client, phrase), phrase)
                    label = classify(api)
                except Exception as e:
                    api = {"count": -1, "title_hits": 0, "body_hits": 0, "first_member": "", "first_activity": "", "first_date": ""}
                    label = f"ERROR:{str(e)[:60]}"
            row.update({
                "prefilter": pf or "",
                "api_count": api["count"], "api_title_hits": api["title_hits"], "api_body_hits": api["body_hits"],
                "api_member": api["first_member"], "api_activity": api["first_activity"], "api_date": api["first_date"],
                "derived_label": label,
            })
            writer.writerow(row)
            confusion[(row["stored_verdict"], label.split(":")[0])] += 1
            print(f"  [{i:>3}/{len(rows)}] stored={row['stored_verdict']:<5} pf={pf or '-':<14} "
                  f"hits={api['count']:>4} t={api['title_hits']} b={api['body_hits']} -> {label}", file=sys.stderr)

    cols = ["BREAK_PREFILTER", "BREAK_ZERO", "BREAK_TITLE_ONLY", "CONT_BODY", "AMBIG_MIXED", "AMBIG_TOO_BROAD", "ERROR"]
    print("\n=== v2 Confusion: stored_verdict (rows) vs derived_label (cols) ===", file=sys.stderr)
    print(f"{'':<8}" + "".join(f"{c:>18}" for c in cols), file=sys.stderr)
    for sv in ["BREAK", "CONT"]:
        print(f"{sv:<8}" + "".join(f"{confusion[(sv, c)]:>18}" for c in cols), file=sys.stderr)


if __name__ == "__main__":
    main()
