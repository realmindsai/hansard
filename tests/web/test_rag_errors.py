"""Error-path tests for the /ask RAG endpoint.

These deliberately mock llm.get_model / hybrid_search — the failure modes
under test (LLM provider down, embed endpoint down) can't be triggered on
demand against the real services, and the conftest "no mocks" rule exists
to prove the happy path against real infrastructure, not to leave the
error path untested. Slack delivery is asserted against a mocked
httpx.post for the same reason.
"""
import json
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from web.app.main import app
from web.app.config import settings
from web.app.routers import rag

client = TestClient(app)

FRIENDLY_FRAGMENT = "temporarily unavailable"


@contextmanager
def _fake_conn():
    yield object()


FAKE_CHUNKS = [
    {
        "speech_id": 1,
        "chunk_text": "Housing costs rose sharply in this state.",
        "metadata": {"speaker": "Test MP", "date": "2024-01-01"},
        "speaker": "Test MP",
        "rrf_score": 0.5,
        "party": "ALP",
        "electorate": "Testville",
        "page_header": "ASSEMBLY",
        "snippet": None,
    }
]


class _ExplodingResponse:
    def __iter__(self):
        raise RuntimeError(
            "Error code: 429 - {'error': {'message': 'You have no credits "
            "remaining. Add credits to continue using the API at "
            "https://platform.openai.com/settings/organization/billing/.'}}"
        )


class _ExplodingModel:
    def prompt(self, prompt):
        return _ExplodingResponse()


def _sse_payloads(text):
    """Extract the payload of each `data: ...` SSE line."""
    return [
        line[len("data: "):]
        for line in text.split("\n\n")
        if line.startswith("data: ")
    ]


@pytest.fixture
def rag_ok(monkeypatch):
    """Route reaches the LLM: rate limit off, DB + search stubbed."""
    monkeypatch.setattr(rag, "allow", lambda ip, seconds: True)
    monkeypatch.setattr(rag, "get_conn", _fake_conn)
    monkeypatch.setattr(rag, "hybrid_search", lambda *a, **kw: list(FAKE_CHUNKS))


@pytest.fixture
def slack_calls(monkeypatch):
    """Capture Slack webhook posts; configure a webhook URL."""
    calls = []
    monkeypatch.setattr(settings, "slack_webhook_url", "https://hooks.slack.example/T00/B00/xyz")
    monkeypatch.setattr(
        rag.httpx, "post", lambda url, **kw: calls.append((url, kw)) or None
    )
    return calls


def test_llm_failure_yields_friendly_json_message(rag_ok, slack_calls, monkeypatch):
    monkeypatch.setattr(rag.llm, "get_model", lambda name: _ExplodingModel())
    resp = client.post("/ask", data={"q": "marijuana", "speaker": ""})
    assert resp.status_code == 200
    payloads = _sse_payloads(resp.text)
    assert "[DONE]" in payloads
    # The friendly message must be present, JSON-encoded like normal tokens
    json_payloads = []
    for p in payloads:
        try:
            json_payloads.append(json.loads(p))
        except (json.JSONDecodeError, ValueError):
            pass
    assert any(FRIENDLY_FRAGMENT in p for p in json_payloads if isinstance(p, str))
    # No provider internals may leak to the page
    assert "429" not in resp.text
    assert "openai" not in resp.text.lower()
    assert "credit" not in resp.text.lower()


def test_llm_failure_notifies_slack(rag_ok, slack_calls, monkeypatch):
    monkeypatch.setattr(rag.llm, "get_model", lambda name: _ExplodingModel())
    resp = client.post("/ask", data={"q": "marijuana", "speaker": ""})
    assert resp.status_code == 200
    resp.read()  # drain the stream so the generator runs to completion
    assert len(slack_calls) == 1
    url, kw = slack_calls[0]
    assert url == "https://hooks.slack.example/T00/B00/xyz"
    body = json.dumps(kw.get("json", {}))
    assert "429" in body  # the real error goes to Slack, not the page


def test_slack_failure_does_not_break_response(rag_ok, monkeypatch):
    monkeypatch.setattr(settings, "slack_webhook_url", "https://hooks.slack.example/T00/B00/xyz")

    def _boom(url, **kw):
        raise RuntimeError("slack down")

    monkeypatch.setattr(rag.httpx, "post", _boom)
    monkeypatch.setattr(rag.llm, "get_model", lambda name: _ExplodingModel())
    resp = client.post("/ask", data={"q": "marijuana", "speaker": ""})
    assert resp.status_code == 200
    assert FRIENDLY_FRAGMENT in resp.text
    assert "[DONE]" in resp.text


def test_no_webhook_configured_skips_slack(rag_ok, monkeypatch):
    monkeypatch.setattr(settings, "slack_webhook_url", "")
    calls = []
    monkeypatch.setattr(rag.httpx, "post", lambda url, **kw: calls.append(url))
    monkeypatch.setattr(rag.llm, "get_model", lambda name: _ExplodingModel())
    resp = client.post("/ask", data={"q": "marijuana", "speaker": ""})
    assert resp.status_code == 200
    assert FRIENDLY_FRAGMENT in resp.text
    assert calls == []


def test_search_failure_returns_friendly_sse_not_500(slack_calls, monkeypatch):
    """If hybrid_search (embed endpoint / DB) dies, no raw 500 — friendly SSE + alert."""
    monkeypatch.setattr(rag, "allow", lambda ip, seconds: True)
    monkeypatch.setattr(rag, "get_conn", _fake_conn)

    def _search_boom(*a, **kw):
        raise ConnectionError("embed endpoint refused connection")

    monkeypatch.setattr(rag, "hybrid_search", _search_boom)
    resp = client.post("/ask", data={"q": "marijuana", "speaker": ""})
    assert resp.status_code == 200
    assert FRIENDLY_FRAGMENT in resp.text
    assert "[DONE]" in resp.text
    assert "refused connection" not in resp.text
    assert len(slack_calls) == 1
