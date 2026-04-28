"""Postgres reads/writes for the extraction pipeline. The only Pg-aware module."""
from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Iterator

import psycopg2
import psycopg2.extras

DEFAULT_DSN = "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev"


@contextmanager
def open_db(dsn: str | None = None) -> Iterator[psycopg2.extensions.connection]:
    """Open a Postgres connection (DSN from arg, env HANSARD_PG_DSN, or default)."""
    dsn = dsn or os.environ.get("HANSARD_PG_DSN", DEFAULT_DSN)
    conn = psycopg2.connect(dsn)
    try:
        yield conn
    finally:
        conn.close()
