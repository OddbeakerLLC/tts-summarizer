"""End-to-end service tests with a fake backend (no network)."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tts_summarizer.backends import Backend
from tts_summarizer.config import Config
from tts_summarizer.service import create_app


class FakeBackend(Backend):
    name = "fake"

    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = 0

    async def complete(self, user_text, *, max_tokens=220):
        self.calls += 1
        return self.outputs[min(self.calls - 1, len(self.outputs) - 1)]


GOOD = (
    "The deploy finished and all checks passed. "
    "The new build is live on the staging host."
)


def _client(outputs, retries=1) -> TestClient:
    cfg = Config()
    cfg.validation.retries = retries
    app = create_app(cfg, FakeBackend(outputs))
    return TestClient(app)


def test_health_reports_backend():
    c = _client([GOOD])
    r = c.get("/health")
    assert r.status_code == 200
    assert r.json()["backend"] == "fake"


def test_summarize_ok_first_attempt():
    c = _client([GOOD])
    r = c.post("/summarize", json={"text": "long body " * 50})
    assert r.status_code == 200
    data = r.json()
    assert data["summary"] == GOOD
    assert data["attempts"] == 1


def test_retry_then_success():
    c = _client(["garbage: exactly two sentences", GOOD])
    r = c.post("/summarize", json={"text": "body"})
    assert r.status_code == 200
    assert r.json()["attempts"] == 2


def test_all_attempts_fail_returns_503_for_fallback():
    c = _client(["TLDR: bad", "One sentence only."])
    r = c.post("/summarize", json={"text": "body"})
    assert r.status_code == 503
    data = r.json()["detail"]
    assert data["summary"] is None
    assert data["attempts"] == 2
    assert data["error"]


def test_never_returns_malformed_with_200():
    c = _client(["```fenced```"])
    r = c.post("/summarize", json={"text": "body"})
    assert r.status_code == 503


def test_backend_exception_counts_as_failed_attempt():
    class Boom(Backend):
        name = "boom"

        async def complete(self, user_text, *, max_tokens=220):
            raise RuntimeError("provider down")

    cfg = Config()
    app = create_app(cfg, Boom())
    c = TestClient(app)
    r = c.post("/summarize", json={"text": "body"})
    assert r.status_code == 503
    assert "provider down" in r.json()["detail"]["error"]


def test_empty_text_is_400():
    c = _client([GOOD])
    assert c.post("/summarize", json={"text": "  "}).status_code == 400


def test_retries_configurable_zero():
    c = _client(["bad output"], retries=0)
    r = c.post("/summarize", json={"text": "body"})
    assert r.status_code == 503
    assert r.json()["detail"]["attempts"] == 1