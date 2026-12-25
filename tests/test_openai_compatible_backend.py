import json

import pytest

from app import openai_compatible_backend as backend


class FakeResponse:
    status = 200

    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, limit):
        return json.dumps(self.payload).encode("utf-8")


def configure(monkeypatch):
    monkeypatch.setenv("CEZEL_OPENAI_COMPATIBLE_API_KEY", "test-secret")
    monkeypatch.setenv("CEZEL_OPENAI_COMPATIBLE_MODEL", "test-model")


def test_openai_compatible_backend_builds_request_and_extracts_text(monkeypatch):
    configure(monkeypatch)
    captured = {}

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["authorization"] = request.get_header("Authorization")
        captured["timeout"] = timeout
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse({
            "choices": [{"message": {"content": "CEZEL response"}}]
        })

    monkeypatch.setattr(backend, "urlopen", fake_urlopen)
    result = backend.generate("AI-2", "hello")

    assert result["response"] == "CEZEL response"
    assert result["metadata"]["model"] == "test-model"
    assert captured["url"] == "https://api.openai.com/v1/chat/completions"
    assert captured["authorization"] == "Bearer test-secret"
    assert captured["timeout"] == 30
    assert captured["body"]["messages"][-1] == {"role": "user", "content": "hello"}


def test_openai_compatible_backend_requires_key(monkeypatch):
    monkeypatch.delenv("CEZEL_OPENAI_COMPATIBLE_API_KEY", raising=False)
    monkeypatch.setenv("CEZEL_OPENAI_COMPATIBLE_MODEL", "test-model")
    with pytest.raises(RuntimeError, match="API key"):
        backend.generate("AI-1", "hello")


def test_openai_compatible_backend_rejects_non_https_url(monkeypatch):
    configure(monkeypatch)
    monkeypatch.setenv("CEZEL_OPENAI_COMPATIBLE_BASE_URL", "http://example.com/v1")
    with pytest.raises(ValueError, match="HTTPS"):
        backend.generate("AI-1", "hello")


def test_openai_compatible_backend_rejects_invalid_timeout(monkeypatch):
    configure(monkeypatch)
    monkeypatch.setenv("CEZEL_OPENAI_COMPATIBLE_TIMEOUT_SECONDS", "0")
    with pytest.raises(ValueError, match="between 1 and 120"):
        backend.generate("AI-1", "hello")


def test_openai_compatible_backend_rejects_empty_provider_content(monkeypatch):
    configure(monkeypatch)
    monkeypatch.setattr(
        backend,
        "urlopen",
        lambda request, timeout: FakeResponse({
            "choices": [{"message": {"content": " "}}]
        }),
    )
    with pytest.raises(ValueError, match="empty"):
        backend.generate("AI-3", "hello")



def test_openai_compatible_backend_rejects_oversized_response(monkeypatch):
    configure(monkeypatch)

    class OversizedResponse(FakeResponse):
        def read(self, limit):
            return b"x" * limit

    monkeypatch.setattr(
        backend, "urlopen",
        lambda request, timeout: OversizedResponse({}),
    )
    with pytest.raises(ValueError, match="1 MB limit"):
        backend.generate("AI-1", "hello")


def test_openai_compatible_backend_rejects_url_query_and_fragment(monkeypatch):
    configure(monkeypatch)
    monkeypatch.setenv(
        "CEZEL_OPENAI_COMPATIBLE_BASE_URL",
        "https://provider.example/v1?token=unsafe#fragment",
    )
    with pytest.raises(ValueError, match="HTTPS"):
        backend.generate("AI-1", "hello")


def test_openai_compatible_backend_rejects_invalid_json(monkeypatch):
    configure(monkeypatch)

    class InvalidJsonResponse(FakeResponse):
        def read(self, limit):
            return b"not-json"

    monkeypatch.setattr(
        backend, "urlopen",
        lambda request, timeout: InvalidJsonResponse({}),
    )
    with pytest.raises(ValueError, match="invalid JSON"):
        backend.generate("AI-1", "hello")
