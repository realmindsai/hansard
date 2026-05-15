from contextlib import contextmanager
import threading
import psycopg2
import psycopg2.extras
import psycopg2.pool
from .config import settings

_pool: psycopg2.pool.ThreadedConnectionPool | None = None
_pool_lock = threading.Lock()

def get_pool() -> psycopg2.pool.ThreadedConnectionPool:
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                _pool = psycopg2.pool.ThreadedConnectionPool(2, 10, settings.pg_dsn)
    return _pool

@contextmanager
def get_conn():
    pool = get_pool()
    conn = pool.getconn()
    broken = False
    try:
        if conn.closed:
            broken = True
            raise psycopg2.InterfaceError("pooled connection was already closed")
        yield conn
    except Exception:
        broken = True
        try:
            if not conn.closed:
                conn.rollback()
        except Exception:
            pass
        raise
    finally:
        pool.putconn(conn, close=broken)
