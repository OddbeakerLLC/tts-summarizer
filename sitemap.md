# tts-summarizer — Sitemap
_Last updated: 2026-11-29_

## Overview
Sidecar service with two speech-prep capabilities: condenses a full reply body into exactly two speech-ready sentences, and normalizes TTS-hostile text into spoken words. Apache-2.0. Remote: git@github.com:OddbeakerLLC/tts-summarizer.git

## Structure
- `src/tts_summarizer/config.py` — config (JSON file + env) and credential resolution (`hub` vs `explicit` modes); `normalization.mode` = rules | rules+llm | llm
- `src/tts_summarizer/backends.py` — backend abstraction: local llama.cpp (default) | remote OpenAI-compatible API; both speak `/v1/chat/completions`; `complete()` takes a per-call system prompt
- `src/tts_summarizer/normalize.py` — rule-based TTS text normalization (decimals/versions, times time-of-day vs durations, dates, slash tokens, abbreviations, symbols) + LLM normalize prompt
- `src/tts_summarizer/validate.py` — provider-agnostic validation: exactly two sentences, plain prose, garbage rejection
- `src/tts_summarizer/service.py` — FastAPI app: `POST /summarize`, `POST /normalize`, `GET /health`; summarize retries once then 503 (hub falls back inline); normalize never fails synthesis
- `tests/` — 56 pytest tests (credentials, validation, service, normalization; no network)
- `etc/tts-summarizer.json` — example config; `README.md` — full design notes

## Key Integrations
- Hub: consumes `POST /summarize` (127.0.0.1:9203); any non-200/timeout → hub writes the summary inline (fallback intact).
- Hub credentials: remote backend `credential_mode: "hub"` reuses the hub's own API key from the hub provider env vars (XAI/OPENAI/ANTHROPIC/GEMINI/VENICE/OLLAMA_API_KEY); launcher passes the hub environment through. No per-summarizer key.

## Active Work
- 2026-11-28: initial implementation committed (9341487) per hub dispatch — hub-key credential mode for the remote backend, local llama.cpp stays default, validation/fallback unchanged.
- 2026-11-28: integration verified end-to-end with oddbeaker-tts (see journal); default port moved 9202 → 9203 (collision with oddbeaker-stt).
- 2026-11-29: text-normalization module added (`POST /normalize`, commit 1007c6a, pushed to GitHub) — rule layer + optional LLM pass, graceful degradation, 56 tests passing.

## Known Issues
- Remote path verified against a mock OpenAI-compatible server only — no live provider call was made (avoids spending the hub key). Wire format is shared with the local backend, which passed identically. (Applies to the normalize LLM pass too.)
- Normalizer time heuristics: bare `H:MM` defaults to time-of-day; `H:MM:SS` defaults to a duration; single-letter duration units are lowercase-only (`3d` → days, but "3d printing" and uppercase `3D` are left alone). Ambiguous cases may occasionally pick the wrong reading — tune the keyword lists in `normalize.py` if hub usage shows a bias.
- Sidecar allows 2 attempts × 30s backend timeout (~60s worst case) before 503; the hub's fallback timeout should be shorter than that so speech isn't blocked (hub-side concern).
