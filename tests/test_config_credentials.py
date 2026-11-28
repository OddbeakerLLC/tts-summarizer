"""Tests for config/credential resolution (hub key mode)."""

import pytest

from tts_summarizer.config import (
    HUB_KEY_ENV_VARS,
    Config,
    ConfigError,
)


def _remote_cfg(**kw):
    cfg = Config()
    cfg.backend = "remote"
    cfg.remote.base_url = "https://api.example.com/v1"
    cfg.remote.model = "test-model"
    for k, v in kw.items():
        setattr(cfg.remote, k, v)
    return cfg


def test_local_backend_needs_no_key():
    cfg = Config()
    key, source = cfg.resolve_api_key(env={})
    assert key == ""
    assert "local" in source


def test_hub_mode_reuses_hub_provider_key():
    cfg = _remote_cfg()
    key, source = cfg.resolve_api_key(env={"VENICE_API_KEY": "hub-venice-key"})
    assert key == "hub-venice-key"
    assert "VENICE_API_KEY" in source


def test_hub_mode_provider_hint_wins():
    cfg = _remote_cfg(provider_hint="openai")
    env = {"OPENAI_API_KEY": "hub-openai", "VENICE_API_KEY": "hub-venice"}
    key, source = cfg.resolve_api_key(env=env)
    assert key == "hub-openai"
    assert "OPENAI_API_KEY" in source


def test_hub_mode_explicit_override_env():
    cfg = _remote_cfg(hub_key_env="MY_HUB_KEY")
    key, _ = cfg.resolve_api_key(env={"MY_HUB_KEY": "k", "VENICE_API_KEY": "other"})
    assert key == "k"


def test_hub_mode_missing_key_is_actionable_error():
    cfg = _remote_cfg()
    with pytest.raises(ConfigError) as exc:
        cfg.resolve_api_key(env={})
    assert "hub" in str(exc.value).lower()
    # error mentions the env vars it checked
    for var in HUB_KEY_ENV_VARS:
        assert var in str(exc.value)


def test_explicit_mode_uses_own_key():
    cfg = _remote_cfg(credential_mode="explicit", api_key="sk-own")
    key, source = cfg.resolve_api_key(env={"VENICE_API_KEY": "hub-key"})
    assert key == "sk-own"
    assert "explicit" in source


def test_explicit_mode_without_key_fails():
    cfg = _remote_cfg(credential_mode="explicit")
    with pytest.raises(ConfigError):
        cfg.resolve_api_key(env={})


def test_stray_per_summarizer_key_does_not_override_hub_mode():
    # TTS_SUMMARIZER_API_KEY must only apply to explicit mode / local.
    cfg = _remote_cfg(credential_mode="hub")
    with pytest.raises(ConfigError):
        cfg.resolve_api_key(env={"TTS_SUMMARIZER_API_KEY": "stray"})


def test_unknown_credential_mode_rejected():
    cfg = _remote_cfg(credential_mode="shared-secret")
    with pytest.raises(ConfigError):
        cfg.resolve_api_key(env={"VENICE_API_KEY": "k"})


def test_env_loading_selects_remote_backend():
    cfg = Config.load(env={
        "TTS_SUMMARIZER_BACKEND": "remote",
        "TTS_SUMMARIZER_REMOTE_BASE_URL": "https://api.example.com/v1",
        "TTS_SUMMARIZER_REMOTE_MODEL": "m",
        "TTS_SUMMARIZER_CREDENTIAL_MODE": "hub",
    })
    assert cfg.backend == "remote"
    assert cfg.remote.credential_mode == "hub"
    assert cfg.remote.base_url == "https://api.example.com/v1"