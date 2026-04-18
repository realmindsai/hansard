import pytest
import psycopg2
from fastapi.testclient import TestClient

PG_DSN = "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev"


@pytest.fixture(scope="session")
def pg_conn():
    conn = psycopg2.connect(PG_DSN)
    yield conn
    conn.close()


@pytest.fixture(scope="session")
def client():
    from web.app.main import app
    return TestClient(app)
