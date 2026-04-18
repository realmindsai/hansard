from fastapi.testclient import TestClient
from web.app.main import app

client = TestClient(app)

def test_health():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
    assert "db" in resp.json()

def test_static_css_served():
    resp = client.get("/static/style.css")
    assert resp.status_code == 200
