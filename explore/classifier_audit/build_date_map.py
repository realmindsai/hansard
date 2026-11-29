"""
For each row in sample_100.csv, find the source file + sitting date
by locating (last_text, current_text) as consecutive rows in texts.csv.

Outputs sample_100_dated.csv with extra columns: source_filename, sitting_date, sitting_year, sitting_month, sitting_day.
"""
from __future__ import annotations
import csv
import re
from collections import defaultdict
from pathlib import Path

import click

DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})_")
HERE = Path(__file__).parent


def load_texts(path: Path) -> dict:
    """Build {filename: {sequence_id: text}} for adjacency checks."""
    by_file: dict = defaultdict(dict)
    with path.open(encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for r in reader:
            by_file[r["filename"]][int(r["sequence_id"])] = r["text"]
    return by_file


def build_text_index(by_file: dict) -> dict:
    """Build {text: [(filename, sequence_id), ...]}."""
    idx: dict = defaultdict(list)
    for fn, seqs in by_file.items():
        for sid, t in seqs.items():
            idx[t].append((fn, sid))
    return idx


@click.command()
@click.option("--input", "input_path", default=str(HERE / "sample_100.csv"))
@click.option("--output", "output_path", default=str(HERE / "sample_100_dated.csv"))
@click.option("--texts", "texts_path", default=str(HERE / "cache/texts.csv"))
def main(input_path, output_path, texts_path):
    by_file = load_texts(Path(texts_path))
    idx = build_text_index(by_file)
    rows = list(csv.DictReader(open(input_path, encoding="utf-8")))
    out_fields = list(rows[0].keys()) + ["source_filename", "sitting_date", "sitting_year", "sitting_month", "sitting_day", "match_method"]
    found = miss = 0
    with open(output_path, "w", newline="", encoding="utf-8") as fout:
        w = csv.DictWriter(fout, fieldnames=out_fields)
        w.writeheader()
        for r in rows:
            last, curr = r["last_text"], r["current_text"]
            method = ""
            fn = ""
            # 1. last_text appears in some file at sid where curr appears at sid+1
            for cand_fn, sid in idx.get(last, []):
                nxt = by_file[cand_fn].get(sid + 1)
                if nxt == curr:
                    fn, method = cand_fn, "adjacency"
                    break
            # 2. fallback: current_text uniquely identifies a file
            if not fn:
                cands = idx.get(curr, [])
                files = {c[0] for c in cands}
                if len(files) == 1:
                    fn, method = next(iter(files)), "current_unique"
            # 3. fallback: last_text uniquely identifies a file
            if not fn:
                cands = idx.get(last, []) if last else []
                files = {c[0] for c in cands}
                if len(files) == 1:
                    fn, method = next(iter(files)), "last_unique"
            if fn:
                m = DATE_RE.match(fn)
                d = {"source_filename": fn, "match_method": method}
                if m:
                    d.update({"sitting_year": m.group(1), "sitting_month": m.group(2), "sitting_day": m.group(3),
                              "sitting_date": "/".join([m.group(3), m.group(2), m.group(1)])})
                else:
                    d.update({k: "" for k in ("sitting_date", "sitting_year", "sitting_month", "sitting_day")})
                r.update(d)
                found += 1
            else:
                r.update({"source_filename": "", "sitting_date": "", "sitting_year": "", "sitting_month": "", "sitting_day": "", "match_method": "MISS"})
                miss += 1
            w.writerow(r)
    print(f"matched: {found}/{len(rows)}  miss: {miss}")


if __name__ == "__main__":
    main()
