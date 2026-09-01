"""Triage-grade /health + the ledger readers behind it (spec D4).

Real DB via the shared fixtures; the missing-table and empty-ledger cases are
exercised inside a rolled-back transaction so production data is untouched.
"""


class TestLastRefresh:
    def test_empty_ledger_returns_none(self, pg_conn):
        from web.app.queries import last_refresh
        with pg_conn.cursor() as cur:
            cur.execute("DELETE FROM refresh_runs")
        assert last_refresh(pg_conn) is None
        pg_conn.rollback()

    def test_failed_stage_is_listed(self, pg_conn):
        from web.app.queries import last_refresh
        with pg_conn.cursor() as cur:
            cur.execute("""
                INSERT INTO refresh_runs (run_id, stage, started_at, finished_at, exit_code)
                VALUES ('test-lr', 'extract',    '2099-01-01T04:00+10', '2099-01-01T04:05+10', 0),
                       ('test-lr', 'mine-roles', '2099-01-01T04:05+10', '2099-01-01T04:06+10', 7)
            """)
        out = last_refresh(pg_conn)
        assert out is not None
        assert out["run_id"] == "test-lr"
        assert out["failed_stages"] == ["mine-roles"]
        assert out["finished_at"] is not None
        pg_conn.rollback()

    def test_missing_table_degrades_to_none_and_conn_survives(self, pg_conn):
        """Pre-006 DB: no refresh_runs at all. The DROP is transactional and
        last_refresh's own rollback undoes it — nothing is committed."""
        from web.app.queries import last_refresh
        with pg_conn.cursor() as cur:
            cur.execute("DROP TABLE refresh_runs")
        assert last_refresh(pg_conn) is None
        # The rollback inside last_refresh restored the table and the txn.
        with pg_conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM refresh_runs")
            cur.fetchone()
        pg_conn.rollback()


class TestHealthRoute:
    def test_payload_has_triage_keys_and_never_500s(self, client):
        r = client.get("/health")
        assert r.status_code == 200
        body = r.json()
        for key in ("status", "db", "corpus_current_to", "last_refresh",
                    "chunk_backlog"):
            assert key in body
        assert body["db"] == "ok"
        # Ledger may legitimately be empty (pre-first-refresh) or populated;
        # both shapes are valid, 500 is not.
        lr = body["last_refresh"]
        assert lr is None or set(lr) == {"run_id", "finished_at", "failed_stages"}
        assert isinstance(body["chunk_backlog"], int)
        assert body["corpus_current_to"] and body["corpus_current_to"] >= "2018-12-19"
