"""No-op database connection for dry-run mode.

Implements the minimal psycopg2-compatible surface used by the orchestrator
and store helpers — cursor() with execute() and fetchone()/fetchall() — but
all writes are dropped. Reads always return empty results so pending_dates()
treats every day as pending (the dry-run goal: re-enumerate everything once).
"""
from __future__ import annotations

from datetime import date, timedelta


class NoopCursor:
    description = None
    rowcount = 0

    def execute(self, sql, params=None):
        # Drop writes silently. For pending_dates' SELECT we need to return
        # one row per day in the input range — populate self._rows accordingly.
        sql_l = sql.lower().strip()
        self._rows: list = []
        if "generate_series" in sql_l and params is not None:
            since, until = params[0], params[1]
            d = since
            while d <= until:
                self._rows.append((d,))
                d = d + timedelta(days=1)

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class NoopConn:
    def cursor(self):
        return NoopCursor()

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False
