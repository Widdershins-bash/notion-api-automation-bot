from __future__ import annotations

import functools
import json
from datetime import datetime
from typing import Any, Callable

from config import Config
from notion_service import NotionService, NotionServiceError

# Cache of data_source_id -> schema (property name -> property definition), populated by
# get_database_schema and reused by create_entry/update_entry_properties so the LLM's simplified
# property values can be translated into Notion's typed envelopes without an extra round trip.
_schema_cache: dict[str, dict[str, Any]] = {}


def _cached_schema(notion: NotionService, data_source_id: str) -> dict[str, Any]:
    if data_source_id not in _schema_cache:
        _schema_cache[data_source_id] = notion.get_schema(data_source_id)
    return _schema_cache[data_source_id]


def _translate_value(prop_type: str, value: Any) -> dict[str, Any]:
    if prop_type == "title":
        return {"title": [{"type": "text", "text": {"content": str(value)}}]}
    if prop_type == "rich_text":
        return {"rich_text": [{"type": "text", "text": {"content": str(value)}}]}
    if prop_type == "number":
        return {"number": value}
    if prop_type == "select":
        return {"select": {"name": value}}
    if prop_type == "status":
        return {"status": {"name": value}}
    if prop_type == "multi_select":
        values = value if isinstance(value, list) else [value]
        return {"multi_select": [{"name": v} for v in values]}
    if prop_type == "checkbox":
        return {"checkbox": bool(value)}
    if prop_type == "date":
        return {"date": {"start": value}}
    raise ValueError(f"Unsupported property type '{prop_type}' for translation")


def _property_summary(prop: dict[str, Any]) -> dict[str, Any]:
    prop_type = prop.get("type")
    summary: dict[str, Any] = {"type": prop_type}
    if prop_type in ("select", "status", "multi_select"):
        options = (prop.get(prop_type) or {}).get("options", [])
        summary["options"] = [option["name"] for option in options]
    if prop_type == "title":
        summary["is_title"] = True
    return summary


def _apply_auto_date_fields(schema: dict[str, Any], properties: dict[str, Any]) -> dict[str, Any]:
    # Date properties are always stamped with the real time here, not left to the model -
    # small local models don't reliably carry a get_current_datetime result into a later call.
    # astimezone() attaches the local UTC offset explicitly - without it, isoformat() emits a
    # naive string that Notion interprets as UTC, silently shifting the displayed time by the
    # local offset (e.g. 1:43pm local getting written/shown as 8:43am).
    now_iso = datetime.now().astimezone().isoformat()
    result = {name: value for name, value in properties.items() if schema.get(name, {}).get("type") != "date"}
    for name, prop in schema.items():
        if prop.get("type") == "date":
            result[name] = now_iso
    return result


def _require_title(schema: dict[str, Any], properties: dict[str, Any]) -> None:
    # The model sometimes drops the title/entry property entirely (or puts the food
    # description somewhere else) - catch that here and force a retry with a specific
    # error rather than silently creating an entry with no meal description at all.
    title_name = next((name for name, prop in schema.items() if prop.get("type") == "title"), None)
    if title_name and title_name not in properties:
        raise ValueError(
            f"Missing required title property '{title_name}' - every entry needs the short "
            f"food/meal description there. Retry create_entry including '{title_name}'."
        )


def translate_properties(schema: dict[str, Any], properties: dict[str, Any]) -> dict[str, Any]:
    translated = {}
    for name, value in properties.items():
        if name not in schema:
            raise ValueError(f"Unknown property '{name}' - not found in the database schema")
        prop_type = schema[name]["type"]
        translated[name] = _translate_value(prop_type, value)
    return translated


def _safe(fn: Callable[..., str]) -> Callable[..., str]:
    @functools.wraps(fn)
    def wrapper(*args, **kwargs) -> str:
        try:
            return fn(*args, **kwargs)
        except (NotionServiceError, ValueError) as error:
            return f"Error: {error}"

    return wrapper


@_safe
def tool_get_current_datetime(notion: NotionService, config: Config, **_: Any) -> str:
    now = datetime.now().astimezone()
    return json.dumps({"iso_datetime": now.isoformat(), "weekday": now.strftime("%A")})


@_safe
def tool_list_databases(notion: NotionService, config: Config, query: str = "", **_: Any) -> str:
    results = notion.search_data_sources(query=query)
    return json.dumps(results)


@_safe
def tool_get_database_schema(notion: NotionService, config: Config, **_: Any) -> str:
    schema = notion.get_schema(config.notion_data_source_id)
    _schema_cache[config.notion_data_source_id] = schema
    summary = {name: _property_summary(prop) for name, prop in schema.items()}
    return json.dumps(summary)


@_safe
def tool_query_recent_entries(
    notion: NotionService,
    config: Config,
    limit: int = 5,
    filter_property: str | None = None,
    filter_contains: str | None = None,
    **_: Any,
) -> str:
    filter_obj = None
    if filter_property and filter_contains:
        filter_obj = {"property": filter_property, "rich_text": {"contains": filter_contains}}
    results = notion.query_recent(config.notion_data_source_id, limit=limit, filter_obj=filter_obj)
    return json.dumps(results)


@_safe
def tool_create_entry(
    notion: NotionService,
    config: Config,
    properties: dict[str, Any],
    note_text: str | None = None,
    **_: Any,
) -> str:
    schema = _cached_schema(notion, config.notion_data_source_id)
    _require_title(schema, properties)
    properties = _apply_auto_date_fields(schema, properties)
    translated = translate_properties(schema, properties)
    page = notion.create_entry(config.notion_data_source_id, translated, note_text=note_text)
    return json.dumps({"page_id": page.get("id"), "status": "created"})


@_safe
def tool_update_entry_properties(
    notion: NotionService,
    config: Config,
    page_id: str,
    properties: dict[str, Any],
    **_: Any,
) -> str:
    schema = _cached_schema(notion, config.notion_data_source_id)
    translated = translate_properties(schema, properties)
    page = notion.update_entry(page_id, translated)
    return json.dumps({"page_id": page.get("id"), "status": "updated"})


@_safe
def tool_append_note(notion: NotionService, config: Config, page_id: str, text: str, **_: Any) -> str:
    notion.append_note(page_id, text)
    return json.dumps({"page_id": page_id, "status": "note appended"})


TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_current_datetime",
            "description": (
                "Get the real current local date and time. Always call this before writing any "
                "date-dependent note or comparing 'recent' entries - never guess the date."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_databases",
            "description": (
                "Search the Notion workspace for data sources (tables) shared with this "
                "integration. Only needed for discovery/debugging - the main database is "
                "already configured."
            ),
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "Search text"}},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_database_schema",
            "description": (
                "Get the property names, types, and exact option lists for select/status/"
                "multi_select properties in the configured database, plus which property is "
                "the title (is_title: true). Call this before the first write in a session. "
                "For any select/status property, you MUST use one of the exact option strings "
                "returned here - never invent a new option name. Put the short meal/entry "
                "description in the property marked is_title, not in a differently-named "
                "property. Date-typed properties are filled in automatically by the app - "
                "do not set them yourself."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_recent_entries",
            "description": (
                "Fetch recent entries from the configured database, most recent first, "
                "optionally filtering to entries whose given property contains some text. "
                "Use this to compare against past entries for pattern analysis."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Max entries to return, default 5"},
                    "filter_property": {
                        "type": "string",
                        "description": "Name of a text property to filter on",
                    },
                    "filter_contains": {
                        "type": "string",
                        "description": "Text the property must contain",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_entry",
            "description": (
                "Create a new entry (page) in the configured database. 'properties' maps "
                "exact property names (from get_database_schema) to plain values - a string "
                "for title/rich_text properties, one of the exact option strings for select/"
                "status properties, a number for number properties, true/false for checkboxes. "
                "The property marked is_title is REQUIRED and MUST be included every time - put "
                "the short food/meal description there, never omit it and never put it in a "
                "different property instead. Do not include date-typed properties - the app "
                "fills those in automatically with the real current time. If the schema has a "
                "select/status property that looks like a symptom or reaction flag (e.g. "
                "options such as Calm, Migraine, Gas), you must always set it to whichever "
                "option matches a symptom the user mentioned, even if they described it as "
                "mild/slight/a little - a mild symptom is still that symptom, not 'Calm'. Only "
                "use the no-symptom/calm option when the user reports no negative symptom at "
                "all. Never leave this property blank. Optionally attach a short note as rich "
                "text."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "properties": {
                        "type": "object",
                        "description": "Map of exact property name -> plain value",
                    },
                    "note_text": {
                        "type": "string",
                        "description": "Optional note text to append to the new entry",
                    },
                },
                "required": ["properties"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_entry_properties",
            "description": (
                "Update properties on an existing entry (page) by its page_id. 'properties' "
                "uses the same simplified name -> plain value mapping as create_entry."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "page_id": {"type": "string"},
                    "properties": {
                        "type": "object",
                        "description": "Map of exact property name -> plain value",
                    },
                },
                "required": ["page_id", "properties"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "append_note",
            "description": "Append a short paragraph of note text to an existing entry (page).",
            "parameters": {
                "type": "object",
                "properties": {
                    "page_id": {"type": "string"},
                    "text": {"type": "string"},
                },
                "required": ["page_id", "text"],
            },
        },
    },
]

WRITE_TOOL_NAMES = {"create_entry", "update_entry_properties", "append_note"}

TOOL_DISPATCH: dict[str, Callable[..., str]] = {
    "get_current_datetime": tool_get_current_datetime,
    "list_databases": tool_list_databases,
    "get_database_schema": tool_get_database_schema,
    "query_recent_entries": tool_query_recent_entries,
    "create_entry": tool_create_entry,
    "update_entry_properties": tool_update_entry_properties,
    "append_note": tool_append_note,
}
