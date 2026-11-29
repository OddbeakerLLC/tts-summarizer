"""Configuration for the tts-summarizer sidecar.

Backends:
- ``local``  — a llama.cpp server (``llama-server``) speaking the OpenAI
  chat-completions API on localhost. Default backend; no external API key.
- ``remote`` — any OpenAI-compatible hosted API. Credential modes:
  - ``hub`` (default): reuse the hub's own API key from the environment.
    No per-summarizer key is configured — whichever key the hub itself
    uses is the key the summarizer uses. The launcher (systemd unit or
    hub supervisor) simply passes the hub environment through.
  - ``explicit``: a dedicated key in ``remote.api_key`` (or
    ``TTS_SUMMARIZER_API_KEY``) for deployments that must not share the
    hub credential.

Configuration sources (later wins):
1. Built-in defaults.
2. JSON config file (``TTS_SUMMARIZER_CONFIG`` or ``etc/tts-summarizer.json``).
3. Environment variables.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

# Environment variables the hub itself uses for provider API keys
# (see hub control-plane/lib/cli-config.js). In ``hub`` credential mode
# the sidecar resolves its key from the same variables, first match wins.
HUB_KEY_ENV_VARS = (
    "XAI_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "VENICE_API_KEY",
    "OLLAMA_API_KEY",
)

# Provider hint -> preferred env var, used to disambiguate when several
# hub keys are present in the environment.
PROVIDER_KEY_ENV = {
    "xai": "XAI_API_KEY",
    "grok": "XAI_API_KEY",
    "openai": "OPENAI_API_KEY",
    "chatgpt": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "claude": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "google": "GEMINI_API_KEY",
    "venice": "VENICE_API_KEY",
    "ollama": "OLLAMA_API_KEY",
}

DEFAULT_LOCAL_BASE_URL = "http://127.0.0.1:8080/v1"


class ConfigError(Exception):
    """Raised when the configuration cannot produce a usable backend."""


@dataclass
class LocalBackendConfig:
    base_url: str = DEFAULT_LOCAL_BASE_URL
    model: str = "local-summarizer"
    api_key: Optional[str] = None  # llama-server ignores keys by default
    timeout_s: float = 30.0


@dataclass
class RemoteBackendConfig:
    base_url: str = ""
    model: str = ""
    credential_mode: str = "hub"  # "hub" | "explicit"
    api_key: Optional[str] = None  # only honored in "explicit" mode
    hub_key_env: Optional[str] = None  # optional override of the hub key var
    provider_hint: Optional[str] = None  # e.g. "venice", "openai"
    timeout_s: float = 30.0


@dataclass
class ValidationConfig:
    max_sentences: int = 2
    min_sentences: int = 2
    max_chars: int = 480
    min_chars: int = 20
    retries: int = 1  # one retry after the first invalid attempt


@dataclass
class NormalizationConfig:
    # "rules" (default): deterministic pattern rewriting only, no model.
    # "rules+llm": rules first, then an LLM polish pass via the backend.
    # "llm": the model does the normalization; on backend failure the
    #        original text is passed through unchanged (never a 503).
    mode: str = "rules"


@dataclass
class Config:
    backend: str = "local"  # "local" | "remote"
    local: LocalBackendConfig = field(default_factory=LocalBackendConfig)
    remote: RemoteBackendConfig = field(default_factory=RemoteBackendConfig)
    validation: ValidationConfig = field(default_factory=ValidationConfig)
    normalization: NormalizationConfig = field(default_factory=NormalizationConfig)
    host: str = "127.0.0.1"
    port: int = 9203  # 9202 is taken by oddbeaker-stt on the shared host

    # -- loading ------------------------------------------------------------

    @classmethod
    def load(cls, env: dict[str, str] | None = None) -> "Config":
        env = dict(os.environ if env is None else env)
        cfg = cls()

        path = env.get("TTS_SUMMARIZER_CONFIG", "etc/tts-summarizer.json")
        file_data = _read_json(path)
        if file_data:
            _apply_dict(cfg, file_data)

        _apply_env(cfg, env)
        return cfg

    def resolve_api_key(self, env: dict[str, str] | None = None) -> tuple[str, str]:
        """Return ``(api_key, source_description)`` for the active backend.

        Raises :class:`ConfigError` when no key can be resolved. The local
        backend never requires a key.
        """
        env = dict(os.environ if env is None else env)
        if self.backend == "local":
            key = self.local.api_key or env.get("TTS_SUMMARIZER_API_KEY")
            return (key or "", "local backend (key optional)")

        remote = self.remote
        mode = (remote.credential_mode or "hub").strip().lower()
        if mode == "explicit":
            key = remote.api_key or env.get("TTS_SUMMARIZER_API_KEY")
            if key:
                return key, "explicit credential (per-summarizer key)"
            raise ConfigError(
                "remote.credential_mode is 'explicit' but no api_key is set "
                "(remote.api_key or TTS_SUMMARIZER_API_KEY)"
            )
        if mode != "hub":
            raise ConfigError(
                f"unknown remote.credential_mode {remote.credential_mode!r} "
                "(expected 'hub' or 'explicit')"
            )

        # Hub mode: reuse the hub's own key. No additional configuration.
        if remote.hub_key_env:
            key = env.get(remote.hub_key_env)
            if key:
                return key, f"hub credential via {remote.hub_key_env}"
            raise ConfigError(
                f"hub credential mode: {remote.hub_key_env} is not set in the "
                "sidecar environment (pass the hub environment through)"
            )

        if remote.provider_hint:
            var = PROVIDER_KEY_ENV.get(remote.provider_hint.strip().lower())
            if var and env.get(var):
                return env[var], f"hub credential via {var}"

        for var in HUB_KEY_ENV_VARS:
            if env.get(var):
                return env[var], f"hub credential via {var}"

        raise ConfigError(
            "hub credential mode: no hub API key found in the environment "
            f"(checked {', '.join(HUB_KEY_ENV_VARS)}). Start the sidecar with "
            "the hub's environment (e.g. systemd EnvironmentFile) so it can "
            "reuse the hub's key with zero extra configuration."
        )


def _read_json(path: str) -> dict[str, Any]:
    p = Path(path)
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:  # pragma: no cover - I/O
        raise ConfigError(f"cannot read config file {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"config file {path} must contain a JSON object")
    return data


def _apply_dict(cfg: Config, data: dict[str, Any]) -> None:
    if "backend" in data:
        cfg.backend = str(data["backend"]).strip().lower()
    if cfg.backend not in ("local", "remote"):
        raise ConfigError(f"unknown backend {cfg.backend!r} (expected 'local' or 'remote')")

    local = data.get("local") or {}
    if isinstance(local, dict):
        for key in ("base_url", "model", "api_key"):
            if key in local and local[key] is not None:
                setattr(cfg.local, key, str(local[key]))
        if "timeout_s" in local:
            cfg.local.timeout_s = float(local["timeout_s"])

    remote = data.get("remote") or {}
    if isinstance(remote, dict):
        for key in ("base_url", "model", "credential_mode", "hub_key_env", "provider_hint"):
            if key in remote and remote[key] is not None:
                setattr(cfg.remote, key, str(remote[key]))
        if "api_key" in remote and remote["api_key"]:
            cfg.remote.api_key = str(remote["api_key"])
        if "timeout_s" in remote:
            cfg.remote.timeout_s = float(remote["timeout_s"])

    validation = data.get("validation") or {}
    if isinstance(validation, dict):
        for key in ("max_sentences", "min_sentences", "max_chars", "min_chars", "retries"):
            if key in validation:
                setattr(cfg.validation, key, int(validation[key]))

    normalization = data.get("normalization") or {}
    if isinstance(normalization, dict) and "mode" in normalization:
        cfg.normalization.mode = str(normalization["mode"]).strip().lower()
    if cfg.normalization.mode not in ("rules", "rules+llm", "llm"):
        raise ConfigError(
            f"unknown normalization.mode {cfg.normalization.mode!r} "
            "(expected 'rules', 'rules+llm' or 'llm')"
        )

    if "host" in data:
        cfg.host = str(data["host"])
    if "port" in data:
        cfg.port = int(data["port"])


def _apply_env(cfg: Config, env: dict[str, str]) -> None:
    if env.get("TTS_SUMMARIZER_BACKEND"):
        cfg.backend = env["TTS_SUMMARIZER_BACKEND"].strip().lower()
    if cfg.backend not in ("local", "remote"):
        raise ConfigError(f"unknown backend {cfg.backend!r} (expected 'local' or 'remote')")

    if env.get("TTS_SUMMARIZER_LOCAL_BASE_URL"):
        cfg.local.base_url = env["TTS_SUMMARIZER_LOCAL_BASE_URL"]
    if env.get("TTS_SUMMARIZER_LOCAL_MODEL"):
        cfg.local.model = env["TTS_SUMMARIZER_LOCAL_MODEL"]

    if env.get("TTS_SUMMARIZER_REMOTE_BASE_URL"):
        cfg.remote.base_url = env["TTS_SUMMARIZER_REMOTE_BASE_URL"]
    if env.get("TTS_SUMMARIZER_REMOTE_MODEL"):
        cfg.remote.model = env["TTS_SUMMARIZER_REMOTE_MODEL"]
    if env.get("TTS_SUMMARIZER_CREDENTIAL_MODE"):
        cfg.remote.credential_mode = env["TTS_SUMMARIZER_CREDENTIAL_MODE"].strip().lower()
    if env.get("TTS_SUMMARIZER_HUB_KEY_ENV"):
        cfg.remote.hub_key_env = env["TTS_SUMMARIZER_HUB_KEY_ENV"]
    if env.get("TTS_SUMMARIZER_PROVIDER_HINT"):
        cfg.remote.provider_hint = env["TTS_SUMMARIZER_PROVIDER_HINT"]
    # TTS_SUMMARIZER_API_KEY is only honored in explicit mode; see
    # Config.resolve_api_key. It is deliberately NOT read here so a stray
    # variable can never silently override hub credential mode.

    if env.get("TTS_SUMMARIZER_HOST"):
        cfg.host = env["TTS_SUMMARIZER_HOST"]
    if env.get("TTS_SUMMARIZER_PORT"):
        cfg.port = int(env["TTS_SUMMARIZER_PORT"])

    if env.get("TTS_SUMMARIZER_NORMALIZE_MODE"):
        cfg.normalization.mode = env["TTS_SUMMARIZER_NORMALIZE_MODE"].strip().lower()
    if cfg.normalization.mode not in ("rules", "rules+llm", "llm"):
        raise ConfigError(
            f"unknown normalization mode {cfg.normalization.mode!r} "
            "(expected 'rules', 'rules+llm' or 'llm')"
        )