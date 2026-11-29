"""
Labeller v3: adds date-scoping and TURN as a distinct category.

Reads sample_100_dated.csv (decision rows + sitting_year/month/day) and queries
the API with date scope. Surfaces three categories: SECTION (header), TURN
(speaker change / interjection), CONT (same-speaker continuation).

Decision precedence:
  1. Activity-type or member-list pattern in current_text  -> SECTION (no API)
  2. Interjection / speaker-attrib pattern in current_text -> TURN    (no API)
  3. API phrase-search scoped to sitting date:
       0 hits          -> SECTION
       hits, body only -> CONT (same-day match in body text)
       hits, title only-> SECTION
       hits, mixed     -> AMBIG_MIXED
  4. Anything else with the broader (no-date) cache       -> AMBIG_NO_DATE_HIT
"""
from __future__ import annotations

import calendar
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
USER_AGENT = "hansard-classifier-audit/0.3 (dewoller@gmail.com)"
CACHE_DIR = Path("/tmp/hansard_api_cache")
SLEEP_SECONDS = 1.0
PHRASE_MAX_CHARS = 120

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
    "Bills", "Members", "Notices of motion", "Royal assent",
    "Assembly", "Council", "Adjournment debate", "Procedure", "Joint committees",
]}

MEMBER_LIST_RE = re.compile(
    r"^[A-Z][A-Za-z'`\-]+(?:,)?\s+(?:Mr|Ms|Mrs|Miss|Dr|The Hon\.?|Hon\.?)\s+\([^)]+\)\s*$"
)
INDEX_ENTRY_RE = re.compile(r"^[^\n]{1,200},\s*\d+(?:\s*,\s*\d+)*\s*$")

# TURN patterns: someone other than the active speaker takes the floor or acts
INTERJECTION_RE = re.compile(
    r"^("
    r"(?:Mr|Ms|Mrs|Miss|Dr|The\s+Hon\.?|An?\s+honourable\s+member|"
    r"Members?|Member\s+for\s+[A-Za-z\s\-]+?|The\s+(?:SPEAKER|PRESIDENT|DEPUTY\s+SPEAKER|ACTING\s+SPEAKER))"
    r"\s+[A-Za-z'\-]*\s*"
    r"(?:interjected|withdrew(?:\s+from\s+chamber)?|stood(?:\s+in\s+their\s+places)?|moved|called|"
    r"\s*[—-]\s*Order|\s*[—-]\s*To\s+be|\s*[—-]\s*The)"
    r")",
    re.IGNORECASE,
)
SPEAKER_ATTRIB_RE = re.compile(r"^[A-Z][A-Za-z\s'\-]{1,40}\s*:\s+\S")  # "Danny O'Brien : Which..."
SPEAKER_INTRO_RE = re.compile(
    r"^(?:Mr|Ms|Mrs|Dr|The\s+Hon\.?)\s+[A-Z][A-Z\-]+\s+\([A-Za-z\s\-]+\)(?:\s+\(\d{1,2}:\d{2}\))?\s*[—-]"
)  # "Mr ELASMAR (Northern Metropolitan) (13:14) -"

UNICODE_FOLDS = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "­": ""})


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").translate(UNICODE_FOLDS)
    return re.sub(r"\s+", " ", text).strip()


def loose(text: str) -> str:
    return re.sub(r"\W+", " ", text or "").strip().lower()


def truncate(text: str) -> str:
    if len(text) <= PHRASE_MAX_CHARS:
        return text
    cut = text.rfind(" ", 0, PHRASE_MAX_CHARS)
    return text[: cut if cut > 40 else PHRASE_MAX_CHARS]


def prefilter(current: str) -> str | None:
    s = normalise(current).rstrip(":").rstrip(".")
    if s.lower() in ACTIVITY_TYPES:
        return ("SECTION", "ACTIVITY_TYPE")
    if MEMBER_LIST_RE.match(s):
        return ("SECTION", "MEMBER_LIST")
    if INDEX_ENTRY_RE.match(s):
        return ("SECTION", "INDEX_ENTRY")
    if SPEAKER_INTRO_RE.match(s):
        return ("TURN", "SPEAKER_INTRO")
    if INTERJECTION_RE.match(s):
        return ("TURN", "INTERJECTION")
    if SPEAKER_ATTRIB_RE.match(s) and len(s) < 200:
        return ("TURN", "SPEAKER_ATTRIB")
    return None


def fetch(client: httpx.Client, params: dict, key_extra: str = "") -> str:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    canon = "&".join(f"{k}={v}" for k, v in sorted(params.items())) + "|" + key_extra
    key = hashlib.sha256(canon.encode("utf-8")).hexdigest()
    cached = CACHE_DIR / f"{key}.html"
    if cached.exists():
        return cached.read_text("utf-8", errors="replace")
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
    lp = loose(phrase)
    titles = [loose(n.text(strip=True)) for n in tree.css("div#titlestyle a")]
    snippets = [loose(n.text()) for n in tree.css("td.contextborder")]
    title_hits = sum(1 for t in titles if lp in t)
    body_hits = sum(1 for s in snippets if lp in s)
    members = [n.text(strip=True).split("\xa0")[0].strip() for n in tree.css("span.result-member")]
    activities = [n.text(strip=True) for n in tree.css("span.activity")]
    dates = re.findall(r"\b(\d{2}/\d{2}/\d{4})\b", html)
    return {"count": count, "title_hits": title_hits, "body_hits": body_hits,
            "first_member": members[0] if members else "",
            "first_activity": activities[0] if activities else "",
            "first_date": dates[0] if dates else ""}


def classify_api(api: dict) -> str:
    if api["count"] == 0:
        return "SECTION_ZERO"
    if api["body_hits"] > 0 and api["title_hits"] == 0:
        return "CONT_BODY"
    if api["title_hits"] > 0 and api["body_hits"] == 0:
        return "SECTION_TITLE_ONLY"
    if api["body_hits"] > 0 and api["title_hits"] > 0:
        return "AMBIG_MIXED"
    # hits>0 but neither title nor body matched (snippet truncated, etc.)
    return "AMBIG_HIDDEN"


def coarse(label: str) -> str:
    if label.startswith("SECTION") or label == "PREFILTER_SECTION":
        return "SECTION"
    if label.startswith("TURN") or label == "PREFILTER_TURN":
        return "TURN"
    if label.startswith("CONT"):
        return "CONT"
    return "AMBIG"


@click.command()
@click.option("--input", "input_path", default="explore/classifier_audit/sample_100_dated.csv", show_default=True)
@click.option("--output", "output_path", default="explore/classifier_audit/sample_100_labeled_v3.csv", show_default=True)
def main(input_path: str, output_path: str):
    rows = list(csv.DictReader(open(input_path, newline="", encoding="utf-8")))
    out_fields = list(rows[0].keys()) + [
        "prefilter_kind", "api_count", "api_title_hits", "api_body_hits",
        "api_member", "api_activity", "api_date", "fine_label", "coarse_label",
    ]
    by_pair: Counter = Counter()
    coarse_by_stored: Counter = Counter()
    with httpx.Client(headers={"User-Agent": USER_AGENT}) as client, \
         open(output_path, "w", newline="", encoding="utf-8") as fout:
        writer = csv.DictWriter(fout, fieldnames=out_fields)
        writer.writeheader()
        for i, row in enumerate(rows, 1):
            pf = prefilter(row["current_text"])
            if pf:
                api = {"count": -1, "title_hits": 0, "body_hits": 0,
                       "first_member": "", "first_activity": "", "first_date": ""}
                fine = f"PREFILTER_{pf[0]}"
                kind = pf[1]
            else:
                phrase = truncate(normalise(row["current_text"]))
                params = {"IW_DATABASE": "*", "IW_FILTER_CATEGORY_LIKE": "59;60",
                          "IW_FIELD_ADVANCE_PHRASE": phrase, "IW_BATCHSIZE": "10"}
                if row.get("sitting_year"):
                    params["IW_FIELD_IN_SittingYear"] = row["sitting_year"]
                if row.get("sitting_month"):
                    params["IW_FIELD_IN_SittingMonth"] = calendar.month_name[int(row["sitting_month"])]
                if row.get("sitting_day"):
                    params["IW_FIELD_IN_SittingDay"] = str(int(row["sitting_day"]))
                try:
                    api = parse(fetch(client, params), phrase)
                    fine = classify_api(api)
                except Exception as e:
                    api = {"count": -1, "title_hits": 0, "body_hits": 0,
                           "first_member": "", "first_activity": "", "first_date": ""}
                    fine = f"ERROR:{str(e)[:60]}"
                kind = ""
            cl = coarse(fine)
            row.update({
                "prefilter_kind": kind, "api_count": api["count"],
                "api_title_hits": api["title_hits"], "api_body_hits": api["body_hits"],
                "api_member": api["first_member"], "api_activity": api["first_activity"],
                "api_date": api["first_date"], "fine_label": fine, "coarse_label": cl,
            })
            writer.writerow(row)
            by_pair[(row["stored_verdict"], cl)] += 1
            coarse_by_stored[(row["stored_verdict"], cl)] += 1
            print(f"  [{i:>3}/{len(rows)}] stored={row['stored_verdict']:<5} "
                  f"date={row.get('sitting_date','-'):<12} hits={api['count']:>4} "
                  f"t={api['title_hits']} b={api['body_hits']} -> {fine:<24} ({cl})", file=sys.stderr)

    print("\n=== v3 Coarse confusion: stored_verdict (rows) vs coarse_label (cols) ===", file=sys.stderr)
    cols = ["SECTION", "TURN", "CONT", "AMBIG"]
    print(f"{'':<8}" + "".join(f"{c:>10}" for c in cols), file=sys.stderr)
    for sv in ["BREAK", "CONT"]:
        print(f"{sv:<8}" + "".join(f"{coarse_by_stored[(sv, c)]:>10}" for c in cols), file=sys.stderr)


if __name__ == "__main__":
    main()
