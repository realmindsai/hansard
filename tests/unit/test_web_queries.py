"""Unit tests for web database queries."""
import sqlite3
import tempfile
import pytest
from pathlib import Path

from hansard.web.queries import (
    get_stats,
    get_recent_debates,
    get_debates,
    get_debate,
    get_speakers,
    get_speaker_speeches,
    search_texts,
    total_pages,
)


@pytest.fixture
def db_path(tmp_path):
    """Temporary SQLite database populated with fixture rows."""
    path = str(tmp_path / "test.db")
    with sqlite3.connect(path) as conn:
        conn.execute(
            """CREATE TABLE texts (
                id INTEGER PRIMARY KEY,
                text TEXT,
                current_speaker TEXT,
                page_header TEXT,
                date TEXT,
                filename TEXT,
                label TEXT,
                page_no INTEGER,
                sequence_id INTEGER,
                section_header TEXT,
                external_page INTEGER
            )"""
        )
        rows = [
            (1, "I rise to speak.", "SMITH", "Assembly", "2024-01-15", "file_a.json", "speech", 1, 1, "Bills", None),
            (2, "The motion is carried.", "JONES", "Assembly", "2024-01-15", "file_a.json", "speech", 2, 2, "Bills", None),
            (3, "Questions without notice.", "SMITH", "Assembly", "2024-01-20", "file_b.json", "speech", 1, 1, "QT", None),
            (4, "Clause one agreed.", None, "Assembly", "2024-01-20", "file_b.json", "procedural", 2, 2, "QT", None),
        ]
        conn.executemany(
            "INSERT INTO texts VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows
        )
    return path


class TestGetStats:
    def test_counts(self, db_path):
        s = get_stats(db_path)
        assert s["debates"] == 2
        assert s["speeches"] == 4
        assert s["speakers"] == 2  # SMITH and JONES (None excluded from DISTINCT)
        assert s["min_date"] == "2024-01-15"
        assert s["max_date"] == "2024-01-20"

    def test_empty_db(self, tmp_path):
        path = str(tmp_path / "empty.db")
        with sqlite3.connect(path) as conn:
            conn.execute(
                """CREATE TABLE texts (
                    id INTEGER PRIMARY KEY, text TEXT, current_speaker TEXT,
                    page_header TEXT, date TEXT, filename TEXT, label TEXT,
                    page_no INTEGER, sequence_id INTEGER, section_header TEXT,
                    external_page INTEGER
                )"""
            )
        s = get_stats(path)
        assert s["debates"] == 0
        assert s["speeches"] == 0


class TestGetRecentDebates:
    def test_returns_debates(self, db_path):
        debates = get_recent_debates(db_path)
        assert len(debates) == 2
        assert debates[0]["filename"] == "file_b.json"  # most recent first

    def test_limit_respected(self, db_path):
        debates = get_recent_debates(db_path, limit=1)
        assert len(debates) == 1

    def test_speech_counts(self, db_path):
        debates = get_recent_debates(db_path)
        by_file = {d["filename"]: d for d in debates}
        assert by_file["file_a.json"]["speech_count"] == 2
        assert by_file["file_b.json"]["speech_count"] == 2


class TestGetDebates:
    def test_pagination(self, db_path):
        debates, total = get_debates(db_path, page=1, per_page=1)
        assert total == 2
        assert len(debates) == 1

    def test_page_two(self, db_path):
        debates, total = get_debates(db_path, page=2, per_page=1)
        assert len(debates) == 1

    def test_all_on_one_page(self, db_path):
        debates, total = get_debates(db_path, page=1, per_page=25)
        assert total == 2
        assert len(debates) == 2


class TestGetDebate:
    def test_returns_speeches(self, db_path):
        speeches = get_debate(db_path, "file_a.json")
        assert len(speeches) == 2
        assert all(s["filename"] == "file_a.json" for s in speeches)

    def test_ordered_by_sequence(self, db_path):
        speeches = get_debate(db_path, "file_a.json")
        assert speeches[0]["sequence_id"] == 1
        assert speeches[1]["sequence_id"] == 2

    def test_missing_file(self, db_path):
        speeches = get_debate(db_path, "nonexistent.json")
        assert speeches == []


class TestGetSpeakers:
    def test_returns_speakers(self, db_path):
        speakers = get_speakers(db_path)
        names = [s["name"] for s in speakers]
        assert "SMITH" in names
        assert "JONES" in names

    def test_none_excluded(self, db_path):
        speakers = get_speakers(db_path)
        assert all(s["name"] for s in speakers)

    def test_ordered_by_count(self, db_path):
        speakers = get_speakers(db_path)
        # SMITH has 2 speeches, JONES has 1
        assert speakers[0]["name"] == "SMITH"
        assert speakers[0]["speech_count"] == 2

    def test_debate_count(self, db_path):
        speakers = get_speakers(db_path)
        smith = next(s for s in speakers if s["name"] == "SMITH")
        assert smith["debate_count"] == 2  # appears in both files


class TestGetSpeakerSpeeches:
    def test_returns_all_speeches(self, db_path):
        speeches = get_speaker_speeches(db_path, "SMITH")
        assert len(speeches) == 2

    def test_empty_for_unknown(self, db_path):
        speeches = get_speaker_speeches(db_path, "NOBODY")
        assert speeches == []


class TestSearchTexts:
    def test_basic_match(self, db_path):
        results, total = search_texts(db_path, "rise")
        assert total == 1
        assert results[0]["text"] == "I rise to speak."

    def test_no_match(self, db_path):
        results, total = search_texts(db_path, "zzznomatch")
        assert total == 0
        assert results == []

    def test_pagination(self, db_path):
        results, total = search_texts(db_path, "e", page=1, per_page=2)
        assert total >= 2

    def test_case_insensitive_sqlite(self, db_path):
        # SQLite LIKE is case-insensitive for ASCII
        results, total = search_texts(db_path, "RISE")
        assert total == 1


class TestTotalPages:
    def test_zero_total(self):
        assert total_pages(0, 20) == 0

    def test_exact_fit(self):
        assert total_pages(20, 20) == 1

    def test_overflow(self):
        assert total_pages(21, 20) == 2

    def test_large(self):
        assert total_pages(100, 20) == 5
