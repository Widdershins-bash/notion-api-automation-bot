from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

AUTO_WRITE = "auto"
PREVIEW_CONFIRM = "preview"
DEFAULT_MODE = PREVIEW_CONFIRM

DEFAULT_OLLAMA_MODEL = "qwen2.5:7b-instruct"
DEFAULT_OLLAMA_HOST = "http://localhost:11434"


@dataclass(frozen=True)
class Config:
    notion_token: str
    notion_data_source_id: str
    ollama_model: str
    ollama_host: str


def load_config() -> Config:
    load_dotenv()

    notion_token = os.getenv("INTEGRATION_AUTOMATION_KEY")
    if not notion_token:
        raise RuntimeError("INTEGRATION_AUTOMATION_KEY is not set in .env")

    notion_data_source_id = os.getenv("NOTION_DATA_SOURCE_ID")
    if not notion_data_source_id:
        raise RuntimeError(
            "NOTION_DATA_SOURCE_ID is not set in .env "
            "(run `python scripts/resolve_data_source.py <database_id>` to obtain it)"
        )

    return Config(
        notion_token=notion_token,
        notion_data_source_id=notion_data_source_id,
        ollama_model=os.getenv("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL),
        ollama_host=os.getenv("OLLAMA_HOST", DEFAULT_OLLAMA_HOST),
    )
