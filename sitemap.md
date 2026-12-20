# tts-summarizer — sitemap

## Overview

Sidecar service with two speech-prep capabilities: condenses a full reply body into exactly two speech-ready sentences, and normalizes TTS-hostile text into spoken words. Apache-2.0. FastAPI, default port 9203 (9202 collides with oddbeaker-stt). 56 pytest tests, no network. Remote: `git@github.com:OddbeakerLLC/tts-summarizer.git`.

## Structure

### src/tts_summarizer/config.py
Config (JSON file + env) and credential resolution (`hub` vs `explicit` modes); `normalization.mode` = rules | rules+llm | llm.

Functions:
- ConfigError(Exception)
- LocalBackendConfig / RemoteBackendConfig / ValidationConfig / NormalizationConfig (dataclasses)
- Config.load(env=None) -> Config
- Config.resolve_api_key(self, env=None) -> tuple[str, str]

### src/tts_summarizer/backends.py
Backend abstraction: local llama.cpp (default) | remote OpenAI-compatible API; both speak `/v1/chat/completions`; `complete()` takes a per-call system prompt.

Functions:
- Backend.complete(self, user_text, *, max_tokens=220, ...) (async)
- OpenAICompatBackend.__init__(self, *, name, base_url, model, ...)
- build_backend(cfg, env=None) -> Backend
- sanitize_candidate(text) -> str

### src/tts_summarizer/normalize.py
Rule-based TTS text normalization (decimals/versions, times time-of-day vs durations, dates, slash tokens, abbreviations, symbols) + LLM normalize prompt.

Functions:
- normalize_text(text) -> str
- NORMALIZE_SYSTEM_PROMPT (prompt for the optional LLM pass)

### src/tts_summarizer/validate.py
Provider-agnostic validation: exactly two sentences, plain prose, garbage rejection.

Functions:
- ValidationResult (dataclass)
- split_sentences(text) -> list[str]
- validate_summary(text, *, min_sentences=2, max_sentences=2, ...) -> ValidationResult
- is_garbage(text) -> bool

### src/tts_summarizer/service.py
FastAPI app: `POST /summarize`, `POST /normalize`, `GET /health`; summarize retries once then 503 (hub falls back inline); normalize never fails synthesis.

Functions:
- create_app(cfg=None, backend=None) -> FastAPI
- summarize(req) — route handler
- normalize(req) — route handler
- health() — route handler
- main()

### tests/
- test_config_credentials.py, test_validate.py, test_service.py, test_normalize.py, test_service_normalize.py — credentials, validation, service, normalization; no network.

### etc/tts-summarizer.json, README.md
Example config; full design notes.

## Key Integrations

- **Hub**: consumes `POST /summarize` (127.0.0.1:9203); any non-200/timeout → hub writes the summary inline (fallback intact).
- Hub credentials: remote backend `credential_mode: "hub"` reuses the hub's own API key from the hub provider env vars (XAI/OPENAI/ANTHROPIC/GEMINI/VENICE/OLLAMA_API_KEY); launcher passes the hub environment through. No per-summarizer key.
- **oddbeaker-tts** — downstream consumer of summarize/normalize output in the speech pipeline.

## Active Work

- None — feature-complete and stable; maintenance-only.

## Known Issues

- Remote path verified against a mock OpenAI-compatible server only — no live provider call was made (avoids spending the hub key). Wire format is shared with the local backend, which passed identically. (Applies to the normalize LLM pass too.)
- Normalizer time heuristics: bare `H:MM` defaults to time-of-day; `H:MM:SS` defaults to a duration; single-letter duration units are lowercase-only (`3d` → days, but "3d printing" and uppercase `3D` are left alone). Ambiguous cases may occasionally pick the wrong reading — tune the keyword lists in `normalize.py` if hub usage shows a bias.
- Sidecar allows 2 attempts × 30s backend timeout (~60s worst case) before 503; the hub's fallback timeout should be shorter than that so speech isn't blocked (hub-side concern).
