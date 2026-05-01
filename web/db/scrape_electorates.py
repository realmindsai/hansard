"""Scrape electorate data from Parliament of Victoria and update speakers table."""
import csv
import os
import httpx
from bs4 import BeautifulSoup

VIC_MEMBERS_URL = "https://www.parliament.vic.gov.au/members/all-members/"
_CSV_PATH = os.path.join(os.path.dirname(__file__), "data", "electorates.csv")


def fetch_members_html(url: str = VIC_MEMBERS_URL) -> str:
    resp = httpx.get(url, timeout=30, follow_redirects=True)
    resp.raise_for_status()
    return resp.text


def parse_members_html(html: str) -> list[dict]:
    """Parse Vic Parliament members page → list of {name, electorate}."""
    soup = BeautifulSoup(html, "html.parser")
    records = []
    for row in soup.select("table tr"):
        cells = [td.get_text(strip=True) for td in row.select("td")]
        if len(cells) >= 2 and cells[0] and cells[1]:
            raw_name = cells[0]
            if "," in raw_name:
                surname, given = raw_name.split(",", 1)
                name = f"{given.strip()} {surname.strip()}".lower()
            else:
                name = raw_name.strip().lower()
            records.append({"name": name, "electorate": cells[1].strip()})
    return records


def load_csv_fallback(path: str = _CSV_PATH) -> list[dict]:
    """Load historical electorates from CSV fallback."""
    if not os.path.exists(path):
        return []
    with open(path, newline="") as f:
        return [{"name": r["name"], "electorate": r["electorate"]}
                for r in csv.DictReader(f)]


def merge_records(scraped: list[dict], fallback: list[dict]) -> list[dict]:
    """Scraped data wins; fallback fills gaps for historical members."""
    merged = {r["name"]: r["electorate"] for r in fallback}
    for r in scraped:
        merged[r["name"]] = r["electorate"]
    return [{"name": k, "electorate": v} for k, v in merged.items()]


def update_db(conn, records: list[dict]) -> int:
    """UPDATE speakers.electorate. Returns number of rows updated."""
    updated = 0
    with conn.cursor() as cur:
        for r in records:
            cur.execute(
                "UPDATE speakers SET electorate = %s WHERE name = %s",
                [r["electorate"], r["name"]]
            )
            updated += cur.rowcount
    conn.commit()
    return updated


def run(dry_run: bool = False) -> None:
    from web.app.db import get_conn
    html = fetch_members_html()
    scraped = parse_members_html(html)
    fallback = load_csv_fallback()
    records = merge_records(scraped, fallback)
    print(f"Parsed {len(scraped)} from web, {len(fallback)} from CSV → {len(records)} total")
    if dry_run:
        for r in records[:10]:
            print(f"  {r['name']!r:40s} → {r['electorate']!r}")
        return
    with get_conn() as conn:
        n = update_db(conn, records)
    print(f"Updated {n} speaker rows")
