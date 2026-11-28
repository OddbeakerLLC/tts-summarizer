# tts-summarizer — Sitemap
_Last updated: 2026-11-28_

## Overview
Sidecar service that condenses a full reply body into exactly two speech-ready sentences for BizAgent's hub TTS step. Apache-2.0. Remote: git@github.com:OddbeakerLLC/tts-summarizer.git

## Structure
- `src/tts_summarizer/config.py` — config (JSON file + env) and credential resolution (`hub` vs `explicit` modes)
- `src/tts_summarizer/backends.py` — backend abstraction: local llama.cpp (default) | remote OpenAI-compatible API; both speak `/v1/chat/completions`
- `src/tts_summarizer/validate.py` — provider-agnostic validation: exactly two sentences, plain prose, garbage rejection
- `src/tts_summarizer/service.py` — FastAPI app: `POST /summarize`, `GET /health`; retry-once then 503 (hub falls back to inline summary)
- `tests/` — 32 pytest tests (credentials, validation, service; no network)
- `etc/tts-summarizer.json` — example config; `README.md` — full design notes

## Key Integrations
- Hub: consumes `POST /summarize` (127.0.0.1:9203); any non-200/timeout → hub writes the summary inline (fallback intact).
- Hub credentials: remote backend `credential_mode: "hub"` reuses the hub's own API key from the hub provider env vars (XAI/OPENAI/ANTHROPIC/GEMINI/VENICE/OLLAMA_API_KEY); launcher passes the hub environment through. No per-summarizer key.

## Active Work
- 2026-11-28: initial implementation committed (9341487) per hub dispatch — hub-key credential mode for the remote backend, local llama.cpp stays default, validation/fallback unchanged.
- 2026-11-28: integration verified end-to-end with oddbeaker-tts (see journal); default port moved 9202 → 9203 (collision with oddbeaker-stt).

## Known Issues
- Remote path verified against a mock OpenAI-compatible server only — no live provider call was made (avoids spending the hub key). Wire format is shared with the local backend, which passed identically.
- Sidecar allows 2 attempts × 30s backend timeout (~60s worst case) before 503; the hub's fallback timeout should be shorter than that so speech isn't blocked (hub-side concern).