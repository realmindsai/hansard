import pytest
import psycopg2

PG_DSN = "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev"


@pytest.fixture(scope="session")
def pg_conn():
    conn = psycopg2.connect(PG_DSN)
    yield conn
    conn.close()
