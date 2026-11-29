"""Backend abstraction: local llama.cpp | remote OpenAI-compatible API.

Both backends speak the OpenAI ``/v1/chat/completions`` wire format, so
the request/response handling is shared; only endpoint, model name and
credential resolution differ.

Credential rule (operator decision, 2026-11-28): for BizAgent's use the
summarizer must not require a separately-specified API key. The remote
backend defaults to ``credential_mode: hub`` — it reuses whichever API
key the hub itself uses, resolved from the hub's standard provider env
vars. The local llama.cpp backend stays the default backend and needs
no key at all.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Any

import httpx

from .config import Config, ConfigError
from .validate import is_garbage

log = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "You condense text into a spoken summary. Respond with EXACTLY two "
    "complete, plain-prose sentences. No markdown, no code fences, no "
    "headings, no bullets, no 'TLDR' or 'Summary' prefixes, no quotes "
    "around the output. The sentences must be speakable as-is."
)


class Backend(ABC):
    """A text-generation backend behind the summarizer."""

    name: str = "abstract"

    @abstractmethod
    async def complete(self, user_text: str, *, max_tokens: int = 220,
                       system_prompt: str = SYSTEM_PROMPT) -> str:
        """Return raw model output for the given prompt."""


class OpenAICompatBackend(Backend):
    """Shared client for OpenAI-compatible chat-completions endpoints."""

    def __init__(self, *, name: str, base_url: str, model: str,
                 api_key: str, timeout_s: float = 30.0) -> None:
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout_s = timeout_s

    async def complete(self, user_text: str, *, max_tokens: int = 220,
                       system_prompt: str = SYSTEM_PROMPT) -> str:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_text},
            ],
            "max_tokens": max_tokens,
            "temperature": 0.3,
            "stream": False,
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        url = f"{self.base_url}/chat/completions"
        async with httpx.AsyncClient(timeout=self.timeout_s) as client:
            resp = await client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
        return _extract_text(data)


def _extract_text(data: dict[str, Any]) -> str:
    try:
        return str(data["choices"][0]["message"]["content"] or "")
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"unexpected completion response shape: {exc}") from exc


def build_backend(cfg: Config, env: dict[str, str] | None = None) -> Backend:
    """Construct the configured backend, resolving credentials.

    Raises ConfigError with an actionable message when the configuration
    cannot produce a usable backend (e.g. hub key missing).
    """
    import os

    env = dict(os.environ if env is None else env)
    if cfg.backend == "local":
        key = cfg.local.api_key or env.get("TTS_SUMMARIZER_API_KEY") or ""
        return OpenAICompatBackend(
            name="local-llamacpp",
            base_url=cfg.local.base_url,
            model=cfg.local.model,
            api_key=key,
            timeout_s=cfg.local.timeout_s,
        )
    if cfg.backend == "remote":
        key, source = cfg.resolve_api_key(env)
        log.info("remote backend credential resolved: %s", source)
        return OpenAICompatBackend(
            name="remote-openai",
            base_url=cfg.remote.base_url,
            model=cfg.remote.model,
            api_key=key,
            timeout_s=cfg.remote.timeout_s,
        )
    raise ConfigError(f"unknown backend {cfg.backend!r}")


def sanitize_candidate(text: str) -> str:
    """Strip obvious wrapper artifacts before validation (provider-agnostic)."""
    out = (text or "").strip()
    if out.startswith('"') and out.endswith('"') and len(out) >= 2:
        out = out[1:-1].strip()
    return out


__all__ = [
    "Backend",
    "OpenAICompatBackend",
    "build_backend",
    "sanitize_candidate",
    "SYSTEM_PROMPT",
    "is_garbage",
]