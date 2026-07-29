from __future__ import annotations

from unittest.mock import MagicMock

import httpx
import pytest

import ollama_bootstrap
from ollama_bootstrap import OllamaUnavailableError, ensure_ollama_running


class _FakeClient:
    def __init__(self, fail_times: int = 0):
        self.fail_times = fail_times
        self.calls = 0

    def list(self):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise httpx.ConnectError("refused")
        return {"models": []}


def test_returns_client_immediately_when_already_reachable(monkeypatch):
    fake = _FakeClient(fail_times=0)
    monkeypatch.setattr(ollama_bootstrap.ollama, "Client", lambda **_kwargs: fake)
    popen_mock = MagicMock()
    monkeypatch.setattr(ollama_bootstrap.subprocess, "Popen", popen_mock)

    result = ensure_ollama_running("http://localhost:11434")

    assert result is fake
    popen_mock.assert_not_called()


def test_starts_ollama_serve_when_not_reachable_then_succeeds(monkeypatch):
    fake = _FakeClient(fail_times=2)
    monkeypatch.setattr(ollama_bootstrap.ollama, "Client", lambda **_kwargs: fake)
    popen_mock = MagicMock()
    monkeypatch.setattr(ollama_bootstrap.subprocess, "Popen", popen_mock)

    result = ensure_ollama_running("http://localhost:11434", startup_timeout=1, poll_interval=0.01)

    assert result is fake
    popen_mock.assert_called_once()


def test_raises_when_ollama_binary_missing(monkeypatch):
    fake = _FakeClient(fail_times=99)
    monkeypatch.setattr(ollama_bootstrap.ollama, "Client", lambda **_kwargs: fake)
    monkeypatch.setattr(
        ollama_bootstrap.subprocess, "Popen", MagicMock(side_effect=FileNotFoundError())
    )

    with pytest.raises(OllamaUnavailableError, match="PATH"):
        ensure_ollama_running("http://localhost:11434")


def test_raises_after_startup_timeout_if_still_unreachable(monkeypatch):
    fake = _FakeClient(fail_times=9999)
    monkeypatch.setattr(ollama_bootstrap.ollama, "Client", lambda **_kwargs: fake)
    monkeypatch.setattr(ollama_bootstrap.subprocess, "Popen", MagicMock())

    with pytest.raises(OllamaUnavailableError, match="couldn't reach"):
        ensure_ollama_running("http://localhost:11434", startup_timeout=0.05, poll_interval=0.01)


def test_returned_client_is_not_built_with_the_short_health_check_timeout(monkeypatch):
    # Regression test: the client handed back to the caller must NOT inherit the short
    # timeout used for the reachability probe, or real (slow, CPU-bound) inference calls
    # would time out - see ensure_ollama_running's docstring.
    construction_calls = []

    def fake_client_factory(**kwargs):
        construction_calls.append(kwargs)
        return _FakeClient(fail_times=0)

    monkeypatch.setattr(ollama_bootstrap.ollama, "Client", fake_client_factory)
    monkeypatch.setattr(ollama_bootstrap.subprocess, "Popen", MagicMock())

    ensure_ollama_running("http://localhost:11434")

    assert len(construction_calls) == 2
    assert construction_calls[0].get("timeout") == ollama_bootstrap.DEFAULT_HEALTH_CHECK_TIMEOUT
    assert "timeout" not in construction_calls[1]
