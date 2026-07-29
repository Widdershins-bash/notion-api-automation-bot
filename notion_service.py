from __future__ import annotations

from typing import Any

from notion_client import Client
from notion_client.errors import APIResponseError

NOTION_VERSION = "2026-03-11"


class NotionServiceError(Exception):
    """Raised whenever the underlying Notion API call fails; carries a short, LLM/UI-safe message."""


def _wrap_api_error(action: str, error: APIResponseError) -> NotionServiceError:
    return NotionServiceError(f"Notion API error while {action}: {error}")


class NotionService:
    def __init__(self, token: str):
        self.client = Client(auth=token, notion_version=NOTION_VERSION)

    def resolve_data_source_id(self, database_id: str) -> str:
        try:
            database = self.client.databases.retrieve(database_id=database_id)
        except APIResponseError as error:
            raise _wrap_api_error("retrieving database", error) from error
        data_sources = database.get("data_sources") or []
        if not data_sources:
            raise NotionServiceError(f"Database {database_id} has no data sources")
        return data_sources[0]["id"]

    def get_schema(self, data_source_id: str) -> dict[str, Any]:
        try:
            data_source = self.client.data_sources.retrieve(data_source_id=data_source_id)
        except APIResponseError as error:
            raise _wrap_api_error("retrieving data source schema", error) from error
        return data_source.get("properties", {})

    def query_recent(
        self,
        data_source_id: str,
        limit: int = 5,
        sorts: list[dict] | None = None,
        filter_obj: dict | None = None,
    ) -> list[dict]:
        kwargs: dict[str, Any] = {"data_source_id": data_source_id, "page_size": limit}
        kwargs["sorts"] = sorts or [{"timestamp": "created_time", "direction": "descending"}]
        if filter_obj:
            kwargs["filter"] = filter_obj
        try:
            response = self.client.data_sources.query(**kwargs)
        except APIResponseError as error:
            raise _wrap_api_error("querying the data source", error) from error
        return response.get("results", [])

    def create_entry(
        self,
        data_source_id: str,
        properties: dict[str, Any],
        note_text: str | None = None,
    ) -> dict:
        try:
            page = self.client.pages.create(
                parent={"type": "data_source_id", "data_source_id": data_source_id},
                properties=properties,
            )
        except APIResponseError as error:
            raise _wrap_api_error("creating the entry", error) from error
        if note_text:
            self.append_note(page["id"], note_text)
        return page

    def update_entry(self, page_id: str, properties: dict[str, Any]) -> dict:
        try:
            return self.client.pages.update(page_id=page_id, properties=properties)
        except APIResponseError as error:
            raise _wrap_api_error("updating the entry", error) from error

    def append_note(self, page_id: str, text: str) -> dict:
        block = {
            "object": "block",
            "type": "paragraph",
            "paragraph": {"rich_text": [{"type": "text", "text": {"content": text}}]},
        }
        try:
            return self.client.blocks.children.append(block_id=page_id, children=[block])
        except APIResponseError as error:
            raise _wrap_api_error("appending the note", error) from error

    def search_data_sources(self, query: str = "") -> list[dict]:
        try:
            response = self.client.search(
                query=query, filter={"property": "object", "value": "data_source"}
            )
        except APIResponseError as error:
            raise _wrap_api_error("searching the workspace", error) from error
        return response.get("results", [])
