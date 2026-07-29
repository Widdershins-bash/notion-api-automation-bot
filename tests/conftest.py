from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from notion_client.errors import APIResponseError

from config import Config
from notion_service import NotionService


def make_api_response_error(message: str = "boom") -> APIResponseError:
    """Build an APIResponseError without depending on its exact __init__ signature."""
    error = APIResponseError.__new__(APIResponseError)
    Exception.__init__(error, message)
    error.code = "validation_error"
    error.status = 400
    return error


@pytest.fixture
def api_response_error_factory():
    return make_api_response_error


@pytest.fixture
def fake_schema() -> dict:
    return {
        "Meal": {"type": "title"},
        "Notes": {"type": "rich_text"},
        "Calories": {"type": "number"},
        "How I Felt": {
            "type": "select",
            "select": {"options": [{"name": "Good"}, {"name": "Bad"}]},
        },
        "Status": {"type": "status", "status": {"options": [{"name": "Logged"}]}},
        "Flagged": {"type": "checkbox"},
        "Logged On": {"type": "date"},
    }


@pytest.fixture
def notion_service() -> NotionService:
    service = NotionService(token="test-token")
    service.client = MagicMock()
    return service


@pytest.fixture
def config() -> Config:
    return Config(
        notion_token="test-token",
        notion_data_source_id="ds-123",
        ollama_model="qwen2.5:7b-instruct",
        ollama_host="http://localhost:11434",
    )


class ScriptedOllamaClient:
    """Fake ollama.Client whose .chat() replays a pre-scripted sequence of message responses."""

    def __init__(self, responses: list[dict]):
        self._responses = list(responses)
        self.calls: list[dict] = []

    def chat(self, model, messages, tools):
        self.calls.append({"model": model, "messages": [dict(m) for m in messages], "tools": tools})
        if not self._responses:
            raise AssertionError("ScriptedOllamaClient ran out of scripted responses")
        return {"message": self._responses.pop(0)}


@pytest.fixture
def scripted_ollama_client():
    return ScriptedOllamaClient
