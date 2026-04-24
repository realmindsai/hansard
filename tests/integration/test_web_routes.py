"""Integration tests for the web routes (HTTP-level)."""
import sqlite3
import pytest

from fastapi.testclient import TestClient
from hansard.web.app import create_app


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    db = tmp_path_factory.mktemp("web") / "test.db"
    with sqlite3.connect(str(db)) as conn:
        conn.execute(
            """CREATE TABLE texts (
                id INTEGER PRIMARY KEY, text TEXT, current_speaker TEXT,
                page_header TEXT, date TEXT, filename TEXT, label TEXT,
                page_no INTEGER, sequence_id INTEGER, section_header TEXT,
                external_page INTEGER
            )"""
        )
        conn.executemany(
            "INSERT INTO texts VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            [
                (1, "I rise to speak on this bill.", "SMITH", "Assembly", "2024-03-01", "debate_a.json", "speech", 1, 1, "Bills", None),
                (2, "I support the motion.", "JONES", "Assembly", "2024-03-01", "debate_a.json", "speech", 2, 2, "Bills", None),
                (3, "This is a matter of urgency.", "SMITH", "Council", "2024-03-05", "debate_b.json", "speech", 1, 1, "QT", None),
            ],
        )
    app = create_app(str(db))
    return TestClient(app)


class TestHomeRoute:
    def test_status_200(self, client):
        r = client.get("/")
        assert r.status_code == 200

    def test_contains_stat(self, client):
        r = client.get("/")
        assert "2" in r.text  # 2 debates
        assert "Hansard" in r.text

    def test_recent_debates_shown(self, client):
        r = client.get("/")
        assert "debate_b.json" in r.text or "debate_a.json" in r.text


class TestDebatesRoute:
    def test_status_200(self, client):
        r = client.get("/debates")
        assert r.status_code == 200

    def test_lists_both_debates(self, client):
        r = client.get("/debates")
        assert "debate_a.json" in r.text
        assert "debate_b.json" in r.text

    def test_page_param(self, client):
        r = client.get("/debates?page=1")
        assert r.status_code == 200


class TestDebateRoute:
    def test_valid_debate(self, client):
        from urllib.parse import quote
        r = client.get(f"/debate/{quote('debate_a.json', safe='')}")
        assert r.status_code == 200
        assert "SMITH" in r.text
        assert "JONES" in r.text

    def test_empty_debate_graceful(self, client):
        from urllib.parse import quote
        r = client.get(f"/debate/{quote('nonexistent.json', safe='')}")
        assert r.status_code == 200
        assert "No speeches" in r.text


class TestSpeakersRoute:
    def test_status_200(self, client):
        r = client.get("/speakers")
        assert r.status_code == 200

    def test_lists_speakers(self, client):
        r = client.get("/speakers")
        assert "SMITH" in r.text
        assert "JONES" in r.text

    def test_smith_ranked_first(self, client):
        r = client.get("/speakers")
        assert r.text.index("SMITH") < r.text.index("JONES")


class TestSpeakerRoute:
    def test_status_200(self, client):
        from urllib.parse import quote
        r = client.get(f"/speaker/{quote('SMITH', safe='')}")
        assert r.status_code == 200

    def test_shows_speeches(self, client):
        from urllib.parse import quote
        r = client.get(f"/speaker/{quote('SMITH', safe='')}")
        assert "I rise to speak" in r.text
        assert "urgency" in r.text

    def test_unknown_speaker_graceful(self, client):
        from urllib.parse import quote
        r = client.get(f"/speaker/{quote('NOBODY', safe='')}")
        assert r.status_code == 200
        assert "No speeches" in r.text


class TestSearchRoute:
    def test_empty_query(self, client):
        r = client.get("/search")
        assert r.status_code == 200

    def test_search_with_results(self, client):
        r = client.get("/search?q=rise")
        assert r.status_code == 200
        assert "SMITH" in r.text

    def test_search_no_results(self, client):
        r = client.get("/search?q=zzznomatch")
        assert r.status_code == 200
        assert "No results" in r.text

    def test_search_pagination(self, client):
        r = client.get("/search?q=speak&page=1")
        assert r.status_code == 200
