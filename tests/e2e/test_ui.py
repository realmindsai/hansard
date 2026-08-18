"""Playwright E2E smoke tests for the Hansard gazette UI.

Run with: uv run pytest tests/e2e/ -v
Requires the service to be running on localhost:8200.
"""
import pytest
from playwright.sync_api import Page, expect

BASE = "http://127.0.0.1:8200"


class TestHomePage:
    def test_masthead_visible(self, page: Page):
        page.goto(BASE)
        assert page.locator(".vh-masthead").count() == 1

    def test_hero_grid_renders(self, page: Page):
        page.goto(BASE)
        assert page.locator(".vh-hero").count() >= 1

    def test_nav_has_today_link(self, page: Page):
        page.goto(BASE)
        expect(page.get_by_role("link", name="Today", exact=True).first).to_be_visible()


class TestSearchPage:
    def test_search_page_renders(self, page: Page):
        page.goto(f"{BASE}/search")
        expect(page.locator(".vh-search-bar")).to_be_visible()

    def test_filter_rail_visible(self, page: Page):
        page.goto(f"{BASE}/search")
        expect(page.locator(".vh-filter-group").first).to_be_visible()


class TestAskPage:
    def test_ask_page_renders(self, page: Page):
        page.goto(f"{BASE}/ask")
        assert "Ask the record" in page.content()

    def test_ask_with_question_shows_answer_block(self, page: Page):
        page.goto(f"{BASE}/ask?q=housing+policy")
        expect(page.locator("#answer-block")).to_be_visible()


class TestDebatePage:
    def test_toc_sidebar_visible(self, page: Page):
        import psycopg2
        import psycopg2.extras
        conn = psycopg2.connect(
            "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev"
        )
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT filename, section_header FROM speeches "
                "WHERE section_header IS NOT NULL AND filename IS NOT NULL LIMIT 1"
            )
            row = cur.fetchone()
        conn.close()
        if not row:
            pytest.skip("No debate data")
        from urllib.parse import quote
        safe_section = quote(row["section_header"].replace("/", "|"))
        url = f"{BASE}/debate/{quote(row['filename'])}/{safe_section}"
        page.goto(url)
        expect(page.locator(".vh-toc")).to_be_visible()


class TestMembersJourney:
    """/members -> filter by party -> open a member -> profile speech list filter.

    2026-08-18 members-pages (Task 13): /members replaced /speakers as the
    canonical index (both still work; /speakers 301s here), and each row links
    to /members/<key> rather than /speaker/<key>.
    """

    def test_members_index_renders(self, page: Page):
        page.goto(f"{BASE}/members")
        expect(page.locator(".vh-members-table")).to_be_visible()

    def test_party_filter_updates_grid(self, page: Page):
        """Checking a party chip must htmx-swap #speaker-grid, not navigate away."""
        page.goto(f"{BASE}/members")
        party_checkbox = page.locator('#member-controls input[name="party"]').first
        if party_checkbox.count() == 0:
            pytest.skip("No party filter chips rendered for this corpus window")
        party_checkbox.check()
        page.wait_for_timeout(400)  # htmx swap on change
        assert page.url.startswith(f"{BASE}/members")
        expect(page.locator("#speaker-grid")).to_be_visible()

    def test_member_row_links_to_profile_with_header_and_speeches(self, page: Page):
        page.goto(f"{BASE}/members")
        row_link = page.locator(".vh-members-table a.vh-link").first
        expect(row_link).to_be_visible()
        row_link.click()
        page.wait_for_url(f"{BASE}/members/*")

        # Header: display name + speeches-per-sitting-day / total stats.
        expect(page.locator("h1.vh-display")).to_be_visible()
        expect(page.locator(".vh-speaker-stats")).to_be_visible()

        # Speech list.
        expect(page.locator("#member-speeches")).to_be_visible()

    def test_member_speech_list_filter_swaps_list_only(self, page: Page):
        """Changing the activity_type filter must htmx-swap #member-speeches,
        leaving the header (fetched once, expensive to render) untouched."""
        page.goto(f"{BASE}/members")
        row_link = page.locator(".vh-members-table a.vh-link").first
        expect(row_link).to_be_visible()
        row_link.click()
        page.wait_for_url(f"{BASE}/members/*")

        activity_select = page.locator('#member-speech-filters select[name="activity_type"]')
        options = activity_select.locator("option")
        if options.count() < 2:
            pytest.skip("Member has no activity_type filter options for this corpus window")

        header_name = page.locator("h1.vh-display").inner_text()
        activity_select.select_option(index=1)
        page.wait_for_timeout(400)  # htmx swap on change

        # Header survived the swap (it lives outside #member-speeches).
        expect(page.locator("h1.vh-display")).to_have_text(header_name)
        expect(page.locator("#member-speech-count")).to_be_visible()


class TestSearchFilters:
    def test_era_filter_included_in_keystroke_search(self, page: Page):
        """Typing in the search box while an era checkbox is checked must include era in POST."""
        page.goto(f"{BASE}/search")
        requests_made = []
        page.on("request", lambda r: requests_made.append(r)
                if r.url.endswith("/search") and r.method == "POST" else None)

        page.locator('input[name="era"][value="andrews"]').check()
        page.locator('input[name="q"]').fill("housing")
        page.wait_for_timeout(600)  # wait for delay:400ms + buffer

        era_in_body = any(
            "era=andrews" in (r.post_data or "")
            for r in requests_made
            if r.method == "POST"
        )
        assert era_in_body, "era filter not included in keystroke POST body"
