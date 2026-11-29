"""Service tests for POST /normalize (fake backend, no network)."""

from fastapi.testclient import TestClient

from tts_summarizer.backends import Backend
from tts_summarizer.config import Config
from tts_summarizer.service import create_app


class FakeBackend(Backend):
    name = "fake"

    def __init__(self, outputs=None, error=None):
        self.outputs = list(outputs or [])
        self.calls = 0
        self.error = error
        self.prompts = []

    async def complete(self, user_text, *, max_tokens=220, system_prompt=None):
        self.calls += 1
        self.prompts.append((system_prompt, user_text))
        if self.error:
            raise self.error
        return self.outputs[min(self.calls - 1, len(self.outputs) - 1)]


HOSTILE = "At 3:45 pm on 2026-11-28 the run took 1:30:00, cost $40 and hit 3.14 GB."
RULED = ("At 3 45 pm on November 28 2026 the run took 1 hour 30 minutes, "
         "cost 40 dollars and hit 3 point 14 GB.")


def _client(mode="rules", backend=None) -> TestClient:
    cfg = Config()
    cfg.normalization.mode = mode
    app = create_app(cfg, backend or FakeBackend())
    return TestClient(app)


def test_normalize_rules_mode_default():
    r = _client().post("/normalize", json={"text": HOSTILE})
    assert r.status_code == 200
    data = r.json()
    assert data["text"] == RULED
    assert data["mode"] == "rules"
    assert data["changed"] is True
    assert data["degraded"] is False
    assert data["backend"] is None


def test_normalize_rules_mode_never_calls_backend():
    b = FakeBackend()
    r = _client("rules", b).post("/normalize", json={"text": HOSTILE})
    assert r.status_code == 200
    assert b.calls == 0


def test_normalize_empty_text_400():
    assert _client().post("/normalize", json={"text": "  "}).status_code == 400


def test_normalize_rules_llm_uses_backend_and_degrades():
    b = FakeBackend(outputs=["At 3 45 pm on November 28 2026, spoken nicely."])
    r = _client("rules+llm", b).post("/normalize", json={"text": HOSTILE})
    assert r.status_code == 200
    data = r.json()
    assert data["backend"] == "fake"
    assert data["degraded"] is False
    assert "spoken nicely" in data["text"]
    # The model received the rule-normalized text and the normalize prompt.
    system_prompt, user_text = b.prompts[0]
    assert user_text == RULED
    assert system_prompt is not None and "text-to-speech" in system_prompt


def test_normalize_rules_llm_backend_failure_degrades_to_rules():
    b = FakeBackend(error=RuntimeError("llama-server down"))
    r = _client("rules+llm", b).post("/normalize", json={"text": HOSTILE})
    assert r.status_code == 200
    data = r.json()
    assert data["text"] == RULED
    assert data["degraded"] is True
    assert data["backend"] is None


def test_normalize_llm_mode_failure_passes_text_through():
    b = FakeBackend(error=RuntimeError("backend down"))
    r = _client("llm", b).post("/normalize", json={"text": HOSTILE})
    assert r.status_code == 200
    data = r.json()
    assert data["text"] == HOSTILE  # unchanged pass-through
    assert data["degraded"] is True


def test_normalize_llm_mode_garbage_output_degrades():
    b = FakeBackend(outputs=[""])  # empty model output is unusable
    r = _client("llm", b).post("/normalize", json={"text": HOSTILE})
    assert r.status_code == 200
    assert r.json()["text"] == HOSTILE
    assert r.json()["degraded"] is True


def test_normalize_llm_mode_truncated_output_rejected():
    b = FakeBackend(outputs=["At 3"])  # implausibly short -> unusable
    r = _client("llm", b).post("/normalize", json={"text": HOSTILE})
    assert r.status_code == 200
    assert r.json()["degraded"] is True


def test_normalize_plain_text_reports_unchanged():
    r = _client().post("/normalize", json={"text": "Just plain words here."})
    assert r.status_code == 200
    assert r.json()["changed"] is False