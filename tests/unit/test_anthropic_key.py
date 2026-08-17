"""Resolving the Anthropic API key for non-interactive runs.

The summary job constructed anthropic.Anthropic() with no arguments, which needs
ANTHROPIC_API_KEY in the environment. On totoro the key lives in the `llm`
keystore instead (the web app reaches it through the llm library), and it is not
exported anywhere — so the job failed under systemd with "Could not resolve
authentication method" and could never have run non-interactively at all.
"""
import json

from web.db.generate_summaries import resolve_anthropic_key


class TestResolveAnthropicKey:
    def test_environment_wins(self, monkeypatch, tmp_path):
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-from-env")
        store = tmp_path / "keys.json"
        store.write_text(json.dumps({"anthropic": "sk-from-store"}))
        assert resolve_anthropic_key(keystore=store) == "sk-from-env"

    def test_falls_back_to_llm_keystore(self, monkeypatch, tmp_path):
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        store = tmp_path / "keys.json"
        store.write_text(json.dumps({"anthropic": "sk-from-store", "openai": "sk-other"}))
        assert resolve_anthropic_key(keystore=store) == "sk-from-store"

    def test_returns_none_when_nothing_available(self, monkeypatch, tmp_path):
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        assert resolve_anthropic_key(keystore=tmp_path / "missing.json") is None

    def test_ignores_blank_env_value(self, monkeypatch, tmp_path):
        monkeypatch.setenv("ANTHROPIC_API_KEY", "   ")
        store = tmp_path / "keys.json"
        store.write_text(json.dumps({"anthropic": "sk-from-store"}))
        assert resolve_anthropic_key(keystore=store) == "sk-from-store"

    def test_tolerates_corrupt_keystore(self, monkeypatch, tmp_path):
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        store = tmp_path / "keys.json"
        store.write_text("{not json")
        assert resolve_anthropic_key(keystore=store) is None

    def test_ignores_keystore_without_an_anthropic_entry(self, monkeypatch, tmp_path):
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        store = tmp_path / "keys.json"
        store.write_text(json.dumps({"openai": "sk-other"}))
        assert resolve_anthropic_key(keystore=store) is None

    def test_never_returns_the_key_from_a_comment_field(self, monkeypatch, tmp_path):
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        store = tmp_path / "keys.json"
        store.write_text(json.dumps({"// Note": "This file stores keys",
                                     "anthropic": "sk-real"}))
        assert resolve_anthropic_key(keystore=store) == "sk-real"
