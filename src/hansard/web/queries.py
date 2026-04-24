"""Read-only database queries for the web interface."""
import sqlite3
import math
from pathlib import Path
from typing import Optional


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def get_stats(db_path: str) -> dict:
    with _connect(db_path) as conn:
        row = conn.execute(
            """SELECT
                COUNT(DISTINCT filename) AS debates,
                COUNT(*) AS speeches,
                COUNT(DISTINCT current_speaker) AS speakers,
                MIN(date) AS min_date,
                MAX(date) AS max_date
            FROM texts"""
        ).fetchone()
        return dict(row)


def get_recent_debates(db_path: str, limit: int = 12) -> list:
    with _connect(db_path) as conn:
        rows = conn.execute(
            """SELECT date, filename,
                COUNT(*) AS speech_count,
                COUNT(DISTINCT current_speaker) AS speaker_count,
                MAX(page_header) AS title
            FROM texts
            GROUP BY filename
            ORDER BY date DESC, filename DESC
            LIMIT ?""",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_debates(db_path: str, page: int = 1, per_page: int = 25) -> tuple:
    offset = (page - 1) * per_page
    with _connect(db_path) as conn:
        total = conn.execute(
            "SELECT COUNT(DISTINCT filename) FROM texts"
        ).fetchone()[0]
        rows = conn.execute(
            """SELECT date, filename,
                COUNT(*) AS speech_count,
                COUNT(DISTINCT current_speaker) AS speaker_count,
                MAX(page_header) AS title
            FROM texts
            GROUP BY filename
            ORDER BY date DESC, filename DESC
            LIMIT ? OFFSET ?""",
            (per_page, offset),
        ).fetchall()
        return [dict(r) for r in rows], total


def get_debate(db_path: str, filename: str) -> list:
    with _connect(db_path) as conn:
        rows = conn.execute(
            """SELECT id, text, current_speaker, page_header, date, filename, label,
                page_no, sequence_id, section_header, external_page
            FROM texts
            WHERE filename = ?
            ORDER BY sequence_id, page_no, id""",
            (filename,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_speakers(db_path: str) -> list:
    with _connect(db_path) as conn:
        rows = conn.execute(
            """SELECT
                current_speaker AS name,
                COUNT(*) AS speech_count,
                COUNT(DISTINCT filename) AS debate_count,
                MIN(date) AS first_date,
                MAX(date) AS last_date
            FROM texts
            WHERE current_speaker IS NOT NULL AND current_speaker != ''
            GROUP BY current_speaker
            ORDER BY speech_count DESC"""
        ).fetchall()
        return [dict(r) for r in rows]


def get_speaker_speeches(db_path: str, name: str) -> list:
    with _connect(db_path) as conn:
        rows = conn.execute(
            """SELECT id, text, date, filename, page_header, section_header,
                page_no, sequence_id
            FROM texts
            WHERE current_speaker = ?
            ORDER BY date DESC, sequence_id""",
            (name,),
        ).fetchall()
        return [dict(r) for r in rows]


def search_texts(
    db_path: str, query: str, page: int = 1, per_page: int = 20
) -> tuple:
    offset = (page - 1) * per_page
    like = f"%{query}%"
    with _connect(db_path) as conn:
        total = conn.execute(
            "SELECT COUNT(*) FROM texts WHERE text LIKE ?", (like,)
        ).fetchone()[0]
        rows = conn.execute(
            """SELECT id, text, current_speaker, date, filename, page_header
            FROM texts
            WHERE text LIKE ?
            ORDER BY date DESC
            LIMIT ? OFFSET ?""",
            (like, per_page, offset),
        ).fetchall()
        return [dict(r) for r in rows], total


def total_pages(total: int, per_page: int) -> int:
    return math.ceil(total / per_page) if total else 0
