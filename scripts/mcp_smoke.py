"""Local smoke probe for the /mcp mount (dev tool, not a test)."""
from fastapi.testclient import TestClient

from web.app.main import app

with TestClient(app) as client:
    r = client.post("/mcp", json={
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                   "clientInfo": {"name": "t", "version": "0"}}},
        headers={"Accept": "application/json, text/event-stream"})
    print(r.status_code, r.headers.get("content-type"))
    print(r.text[:600])
