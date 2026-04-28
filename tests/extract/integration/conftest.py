"""Fixture HTTP server serving canned Hansard HTML for integration tests.

Each test gets its own handler class so pytest-xdist parallel execution
cannot cross-contaminate routes.
"""
import http.server
import threading
from typing import Callable

import pytest


def make_handler_class():
    """Per-fixture handler class so two parallel tests don't share state."""
    class FixtureHandler(http.server.BaseHTTPRequestHandler):
        routes: dict[str, bytes] = {}

        def do_GET(self):
            for path, body in self.routes.items():
                if self.path.startswith(path):
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(body)
                    return
            self.send_response(404)
            self.end_headers()

        def log_message(self, format, *args):
            pass  # silence access-log noise during tests
    return FixtureHandler


@pytest.fixture
def fixture_server():
    """Yield (base_url, register) pair. register(path_prefix, body_bytes)."""
    Handler = make_handler_class()
    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    def register(path_prefix: str, body: bytes) -> None:
        Handler.routes[path_prefix] = body

    yield f"http://127.0.0.1:{port}", register
    server.shutdown()
    server.server_close()
