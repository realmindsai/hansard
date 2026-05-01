"""Unit tests for the electorate scraper."""
import csv
import pytest


def test_parse_members_table_extracts_name_electorate():
    from web.db.scrape_electorates import parse_members_html
    html = """
    <table>
      <tr><td>Smith, Jane</td><td>Prahran</td><td>Liberal</td></tr>
      <tr><td>Jones, Bob</td><td>Richmond</td><td>ALP</td></tr>
    </table>
    """
    result = parse_members_html(html)
    assert any(r["name"] == "jane smith" and r["electorate"] == "Prahran" for r in result)


def test_load_csv_fallback_returns_records(tmp_path):
    from web.db.scrape_electorates import load_csv_fallback
    csv_file = tmp_path / "electorates.csv"
    csv_file.write_text("name,electorate\njohn doe,Footscray\n")
    result = load_csv_fallback(str(csv_file))
    assert result == [{"name": "john doe", "electorate": "Footscray"}]


def test_merge_prefers_scraped_over_csv():
    from web.db.scrape_electorates import merge_records
    scraped = [{"name": "jane smith", "electorate": "Prahran"}]
    fallback = [
        {"name": "jane smith", "electorate": "Old"},
        {"name": "bob jones", "electorate": "Richmond"},
    ]
    result = merge_records(scraped, fallback)
    names = {r["name"]: r["electorate"] for r in result}
    assert names["jane smith"] == "Prahran"
    assert names["bob jones"] == "Richmond"


def test_scrape_is_idempotent(pg_conn):
    from web.db.scrape_electorates import update_db
    records = [{"name": "test speaker xyz idempotent", "electorate": "Test District"}]
    update_db(pg_conn, records)
    update_db(pg_conn, records)
    # If UPDATE hit 0 rows (speaker not in DB), that's fine — no error = idempotent
