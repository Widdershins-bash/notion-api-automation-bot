from __future__ import annotations

import subprocess
import time

import httpx
import ollama

DEFAULT_STARTUP_TIMEOUT = 30.0
DEFAULT_POLL_INTERVAL = 1.0
DEFAULT_HEALTH_CHECK_TIMEOUT = 3.0


class OllamaUnavailableError(Exception):
    pass


def is_reachable(client: ollama.Client) -> bool:
    try:
        client.list()
        return True
    except httpx.TransportError:
        return False


def ensure_ollama_running(
    host: str,
    startup_timeout: float = DEFAULT_STARTUP_TIMEOUT,
    poll_interval: float = DEFAULT_POLL_INTERVAL,
) -> ollama.Client:
    """Return a Client connected to a running Ollama server at `host`, starting
    `ollama serve` in the background first if it isn't already reachable.

    The returned client is always built with ollama's own default (no) timeout, since
    real inference on CPU can legitimately take far longer than a health check should -
    the short DEFAULT_HEALTH_CHECK_TIMEOUT is only ever used for the reachability probe
    below, never for the client handed back to the caller.
    """
    health_client = ollama.Client(host=host, timeout=DEFAULT_HEALTH_CHECK_TIMEOUT)
    if is_reachable(health_client):
        return ollama.Client(host=host)

    try:
        subprocess.Popen(
            ["ollama", "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except FileNotFoundError as error:
        raise OllamaUnavailableError(
            "Couldn't find the 'ollama' command to start it automatically. Install Ollama "
            "and make sure it's on your PATH, then try again."
        ) from error

    deadline = time.monotonic() + startup_timeout
    while time.monotonic() < deadline:
        if is_reachable(health_client):
            return ollama.Client(host=host)
        time.sleep(poll_interval)

    raise OllamaUnavailableError(
        f"Started Ollama but couldn't reach it at {host} after {startup_timeout:.0f}s. Try "
        "starting Ollama manually and re-run the app."
    )
