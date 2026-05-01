"""Scrape electorate data from Parliament of Victoria and update speakers table.

The Vic Parliament site is a JavaScript SPA. Member data is available via the
JSON API endpoint used internally by the member-search page:
  GET /api/search/members?page=1&pageSize=200&member-status=current
"""
import csv
import os
import httpx

VIC_MEMBERS_API = "https://www.parliament.vic.gov.au/api/search/members"
_CSV_PATH = os.path.join(os.path.dirname(__file__), "data", "electorates.csv")


def fetch_members_json(url: str = VIC_MEMBERS_API) -> list[dict]:
    """Fetch all current members from the Vic Parliament JSON API.

    The API caps hits at 100 per page regardless of pageSize. Paginate
    until all members are collected.
    """
    page_size = 100
    page = 1
    all_hits: list[dict] = []

    while True:
        params = {
            "page": str(page),
            "pageSize": str(page_size),
            "member-status": "current",
            "sortType": "2",
        }
        resp = httpx.get(url, params=params, timeout=30, follow_redirects=True)
        resp.raise_for_status()
        data = resp.json()
        hits = data["result"]["hits"]
        all_hits.extend(hits)
        total = data["result"]["totalMatching"]
        if len(all_hits) >= total or not hits:
            break
        page += 1

    return all_hits


def parse_members_json(hits: list[dict]) -> list[dict]:
    """Parse API hits → list of {name, electorate}.

    Each hit has:
      - title: "First Last" (full name)
      - memberships: [{title: "Member for", details: ["ElectorateName"]}, ...]
    """
    records = []
    for hit in hits:
        raw_name = hit.get("title", "").strip()
        if not raw_name:
            continue
        name = raw_name.lower()
        electorate = None
        for membership in hit.get("memberships", []):
            if membership.get("title") == "Member for":
                details = membership.get("details", [])
                if details:
                    electorate = details[0].strip()
                    break
        if electorate:
            records.append({"name": name, "electorate": electorate})
    return records


def parse_members_html(html: str) -> list[dict]:
    """Parse an HTML table of members → list of {name, electorate}.

    Kept for unit test coverage (spec requirement). Not called by run() —
    the live site is a JS SPA served via JSON API (parse_members_json)."""
    from bs4 import BeautifulSoup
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
    hits = fetch_members_json()
    scraped = parse_members_json(hits)
    fallback = load_csv_fallback()
    records = merge_records(scraped, fallback)
    print(f"Parsed {len(scraped)} from API, {len(fallback)} from CSV → {len(records)} total")
    if dry_run:
        for r in records[:10]:
            print(f"  {r['name']!r:40s} → {r['electorate']!r}")
        return
    with get_conn() as conn:
        n = update_db(conn, records)
    print(f"Updated {n} speaker rows")
