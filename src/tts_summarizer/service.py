"""HTTP service: POST /summarize, POST /normalize.

Contract (unchanged by backend choice — the validation layer is
provider-agnostic):

Request:  {"text": "<full reply body>"}
Response 200: {"summary": "<two sentences>", "backend": "<name>",
               "attempts": <n>}
Response 503: {"summary": null, "error": "<reason>", "attempts": <n>}
              — the hub falls back to its inline summary on any
              non-200 response or timeout.

Failure behavior: invalid/garbage model output is retried once
(configurable); if the retry also fails validation the service returns
503 and the hub falls back to writing the summary inline. The service
never returns a malformed summary with a 200.

POST /normalize rewrites TTS-hostile tokens (decimals, times, dates,
slashes, abbreviations, symbols) into spoken words. It never fails
synthesis: with ``normalization.mode: rules`` it is purely deterministic;
with ``rules+llm``/``llm`` a model pass runs through the same backend
abstraction, and if the backend is unavailable the rules output (or the
original text in ``llm`` mode) is returned unchanged with a 200.
"""

from __future__ import annotations

import logging
import os
import sys

import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from .backends import Backend, build_backend, sanitize_candidate
from .config import Config, ConfigError
from .normalize import NORMALIZE_SYSTEM_PROMPT, normalize_text
from .validate import is_garbage, validate_summary

log = logging.getLogger("tts_summarizer")


class SummarizeRequest(BaseModel):
    text: str


class SummarizeOk(BaseModel):
    summary: str
    backend: str
    attempts: int


class SummarizeError(BaseModel):
    summary: None
    error: str
    attempts: int


def create_app(cfg: Config | None = None, backend: Backend | None = None) -> FastAPI:
    cfg = cfg or Config.load()
    if backend is None:
        backend = build_backend(cfg)

    app = FastAPI(title="tts-summarizer", version="0.1.0")
    state = {"backend": backend}

    @app.get("/health")
    async def health() -> dict:
        return {
            "ok": True,
            "backend": state["backend"].name,
            "mode": cfg.backend,
        }

    @app.post("/summarize")
    async def summarize(req: SummarizeRequest) -> dict:
        body = (req.text or "").strip()
        if not body:
            raise HTTPException(status_code=400, detail="text is required")
        if len(body) > 60_000:
            raise HTTPException(status_code=413, detail="text too large")

        attempts = cfg.validation.retries + 1
        last_reason = "no attempts made"
        for attempt in range(1, attempts + 1):
            try:
                raw = await state["backend"].complete(body)
            except Exception as exc:  # backend/network failure -> fallback
                log.warning("backend error on attempt %d: %s", attempt, exc)
                last_reason = f"backend error: {exc}"
                continue
            candidate = sanitize_candidate(raw)
            if is_garbage(candidate):
                last_reason = "garbage output"
                continue
            result = validate_summary(
                candidate,
                min_sentences=cfg.validation.min_sentences,
                max_sentences=cfg.validation.max_sentences,
                min_chars=cfg.validation.min_chars,
                max_chars=cfg.validation.max_chars,
            )
            if result.ok:
                return {"summary": candidate, "backend": state["backend"].name,
                        "attempts": attempt}
            last_reason = result.reason
        # Never return a malformed summary with 200 — hub falls back inline.
        raise HTTPException(
            status_code=503,
            detail={"summary": None, "error": last_reason, "attempts": attempts},
        )

    @app.post("/normalize")
    async def normalize(req: SummarizeRequest) -> dict:
        body = req.text or ""
        if not body.strip():
            raise HTTPException(status_code=400, detail="text is required")
        if len(body) > 60_000:
            raise HTTPException(status_code=413, detail="text too large")

        mode = cfg.normalization.mode
        ruled = normalize_text(body)
        if mode == "rules":
            return {"text": ruled, "backend": None, "mode": mode,
                    "changed": ruled != body, "degraded": False}

        # Model-assisted modes. The model never gets to fail synthesis:
        # any backend error or unusable output degrades gracefully.
        source = body if mode == "llm" else ruled
        max_tokens = max(256, min(4000, len(source) // 3))
        try:
            raw = await state["backend"].complete(
                source, max_tokens=max_tokens, system_prompt=NORMALIZE_SYSTEM_PROMPT,
            )
        except Exception as exc:  # backend/network failure -> degrade
            log.warning("normalize backend error (%s): %s", mode, exc)
            raw = None
        candidate = sanitize_candidate(raw) if raw else ""
        usable = (
            bool(candidate)
            and not is_garbage(candidate)
            and 0.25 * len(source) <= len(candidate) <= 3 * len(source) + 64
        )
        if usable:
            return {"text": candidate, "backend": state["backend"].name,
                    "mode": mode, "changed": candidate != body, "degraded": False}

        fallback = ruled if mode == "rules+llm" else body
        return {"text": fallback, "backend": None, "mode": mode,
                "changed": fallback != body, "degraded": True}

    return app


def main() -> None:
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    try:
        cfg = Config.load()
        backend = build_backend(cfg)
    except ConfigError as exc:
        log.error("configuration error: %s", exc)
        raise SystemExit(2) from exc
    app = create_app(cfg, backend)
    uvicorn.run(app, host=cfg.host, port=cfg.port, log_level="info")


if __name__ == "__main__":
    main()