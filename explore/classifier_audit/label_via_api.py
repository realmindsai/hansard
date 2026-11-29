"""
Label sample_100.csv by querying the Vic Parliament Hansard search API.

For each row, phrase-search current_text and derive:
  api_class      ZERO | ONE | MANY | ERROR
  api_count      integer hit count
  api_member     sole member when api_class=ONE
  api_date       sole sitting date when api_class=ONE
  api_activity   sole activity type when api_class=ONE
  derived_label  BREAK | CONT | AMBIG | ERROR

Decision rule:
  ZERO hits  -> BREAK   (text not in indexed speech corpus -> header/index/furniture)
  ONE hit    -> CONT    (text matches one speech segment; same-speaker check needs more context)
  MANY hits  -> AMBIG   (common phrase, low specificity)

Polite: 1s sleep between live requests; per-phrase HTML cache under /tmp/hansard_api_cache/.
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
USER_AGENT = "hansard-classifier-audit/0.1 (dewoller@gmail.com)"
CACHE_DIR = Path("/tmp/hansard_api_cache")
SLEEP_SECONDS = 1.0
PHRASE_MAX_CHARS = 120

UNICODE_FOLDS = str.maketrans({
    "‘": "'", "’": "'", "“": '"', "”": '"',
    "–": "-", "—": "-", "­": "",
})


def normalise_phrase(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").translate(UNICODE_FOLDS)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > PHRASE_MAX_CHARS:
        cut = text.rfind(" ", 0, PHRASE_MAX_CHARS)
        text = text[: cut if cut > 40 else PHRASE_MAX_CHARS]
    return text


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


def parse(html: str) -> dict:
    if "No results" in html:
        return {"class": "ZERO", "count": 0, "members": [], "dates": [], "activities": []}
    tree = HTMLParser(html)
    members = [n.text(strip=True).split("\xa0")[0].strip() for n in tree.css("span.result-member")]
    activities = [n.text(strip=True) for n in tree.css("span.activity")]
    dates = re.findall(r"\b(\d{2}/\d{2}/\d{4})\b", html)
    m = re.search(r"\b(\d[\d,]*)\s+result", html)
    count = int(m.group(1).replace(",", "")) if m else len(members)
    cls = "ONE" if count == 1 else ("MANY" if count > 1 else "ZERO")
    return {"class": cls, "count": count, "members": members, "dates": dates, "activities": activities}


def derive(api: dict) -> str:
    if api["class"] == "ZERO":
        return "BREAK"
    if api["class"] == "ONE":
        return "CONT"
    if api["class"] == "MANY":
        return "AMBIG"
    return "ERROR"


@click.command()
@click.option("--input", "input_path", default="explore/classifier_audit/sample_100.csv", show_default=True)
@click.option("--output", "output_path", default="explore/classifier_audit/sample_100_labeled.csv", show_default=True)
def main(input_path: str, output_path: str):
    rows = list(csv.DictReader(open(input_path, newline="", encoding="utf-8")))
    out_fields = list(rows[0].keys()) + ["api_count", "api_class", "api_member", "api_date", "api_activity", "derived_label"]
    confusion: Counter = Counter()
    with httpx.Client(headers={"User-Agent": USER_AGENT}) as client, \
         open(output_path, "w", newline="", encoding="utf-8") as fout:
        writer = csv.DictWriter(fout, fieldnames=out_fields)
        writer.writeheader()
        for i, row in enumerate(rows, 1):
            phrase = normalise_phrase(row["current_text"])
            try:
                api = parse(fetch(client, phrase))
                err = ""
            except Exception as e:  # network, parse, etc.
                api = {"class": "ERROR", "count": -1, "members": [], "dates": [], "activities": []}
                err = str(e)[:80]
            label = derive(api)
            row.update({
                "api_count": api["count"],
                "api_class": api["class"],
                "api_member": api["members"][0] if api["class"] == "ONE" and api["members"] else "",
                "api_date": api["dates"][0] if api["class"] == "ONE" and api["dates"] else "",
                "api_activity": api["activities"][0] if api["class"] == "ONE" and api["activities"] else "",
                "derived_label": label if not err else f"ERROR:{err}",
            })
            writer.writerow(row)
            confusion[(row["stored_verdict"], label)] += 1
            print(f"  [{i:>3}/{len(rows)}] {row['decided_by']:>4} stored={row['stored_verdict']:<5} "
                  f"api={api['class']:<5} count={api['count']:<5} -> {label}", file=sys.stderr)
    print("\n=== Confusion: stored_verdict (rows) vs derived_label (cols) ===", file=sys.stderr)
    labels = ["BREAK", "CONT", "AMBIG", "ERROR"]
    print(f"{'':<8}" + "".join(f"{c:>8}" for c in labels), file=sys.stderr)
    for sv in ["BREAK", "CONT"]:
        print(f"{sv:<8}" + "".join(f"{confusion[(sv, c)]:>8}" for c in labels), file=sys.stderr)


if __name__ == "__main__":
    main()
