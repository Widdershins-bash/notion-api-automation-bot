from __future__ import annotations

import json
from datetime import datetime
from unittest.mock import MagicMock

import pytest

import tools
from notion_service import NotionService, NotionServiceError
from tools import (
    TOOL_DISPATCH,
    _translate_value,
    tool_append_note,
    tool_create_entry,
    tool_get_current_datetime,
    tool_get_database_schema,
    tool_update_entry_properties,
    translate_properties,
)


@pytest.fixture(autouse=True)
def _clear_schema_cache():
    tools._schema_cache.clear()
    yield
    tools._schema_cache.clear()


@pytest.fixture
def mock_notion() -> MagicMock:
    return MagicMock(spec=NotionService)


def test_translate_value_title():
    assert _translate_value("title", "Banana pancakes") == {
        "title": [{"type": "text", "text": {"content": "Banana pancakes"}}]
    }


def test_translate_value_rich_text():
    assert _translate_value("rich_text", "notes") == {
        "rich_text": [{"type": "text", "text": {"content": "notes"}}]
    }


def test_translate_value_number():
    assert _translate_value("number", 480) == {"number": 480}


def test_translate_value_select():
    assert _translate_value("select", "Good") == {"select": {"name": "Good"}}


def test_translate_value_status():
    assert _translate_value("status", "Logged") == {"status": {"name": "Logged"}}


def test_translate_value_multi_select_from_list():
    assert _translate_value("multi_select", ["A", "B"]) == {
        "multi_select": [{"name": "A"}, {"name": "B"}]
    }


def test_translate_value_multi_select_from_scalar():
    assert _translate_value("multi_select", "A") == {"multi_select": [{"name": "A"}]}


def test_translate_value_checkbox():
    assert _translate_value("checkbox", 1) == {"checkbox": True}


def test_translate_value_date():
    assert _translate_value("date", "2026-07-28") == {"date": {"start": "2026-07-28"}}


def test_translate_value_unsupported_type_raises():
    with pytest.raises(ValueError):
        _translate_value("files", "whatever")


def test_translate_properties_unknown_name_raises(fake_schema):
    with pytest.raises(ValueError):
        translate_properties(fake_schema, {"Not A Real Property": "x"})


def test_translate_properties_uses_schema_types(fake_schema):
    result = translate_properties(fake_schema, {"Calories": 480, "How I Felt": "Good"})
    assert result == {"Calories": {"number": 480}, "How I Felt": {"select": {"name": "Good"}}}


def test_get_current_datetime_returns_real_iso_and_weekday(mock_notion, config):
    result = json.loads(tool_get_current_datetime(mock_notion, config))
    parsed = datetime.fromisoformat(result["iso_datetime"])
    assert parsed.strftime("%A") == result["weekday"]


def test_get_database_schema_calls_notion_and_caches(mock_notion, config, fake_schema):
    mock_notion.get_schema.return_value = fake_schema

    result = json.loads(tool_get_database_schema(mock_notion, config))

    mock_notion.get_schema.assert_called_once_with(config.notion_data_source_id)
    assert result["Calories"] == {"type": "number"}
    assert result["Meal"] == {"type": "title", "is_title": True}
    assert result["How I Felt"] == {"type": "select", "options": ["Good", "Bad"]}
    assert tools._schema_cache[config.notion_data_source_id] == fake_schema


def test_create_entry_translates_properties_and_calls_notion(mock_notion, config, fake_schema):
    mock_notion.get_schema.return_value = fake_schema
    mock_notion.create_entry.return_value = {"id": "page-1"}

    result = json.loads(
        tool_create_entry(
            mock_notion,
            config,
            properties={"Meal": "Banana pancakes", "Calories": 480, "How I Felt": "Good"},
            note_text="Probably the fiber in the banana helped.",
        )
    )

    args, kwargs = mock_notion.create_entry.call_args
    assert args[0] == config.notion_data_source_id
    translated = args[1]
    assert translated["Calories"] == {"number": 480}
    assert translated["How I Felt"] == {"select": {"name": "Good"}}
    assert kwargs["note_text"] == "Probably the fiber in the banana helped."
    assert result == {"page_id": "page-1", "status": "created"}


def test_create_entry_auto_fills_date_ignoring_llm_supplied_value(mock_notion, config, fake_schema):
    mock_notion.get_schema.return_value = fake_schema
    mock_notion.create_entry.return_value = {"id": "page-1"}

    tool_create_entry(
        mock_notion,
        config,
        properties={"Meal": "Toast", "Logged On": "2023-10-05"},
    )

    args, _kwargs = mock_notion.create_entry.call_args
    translated = args[1]
    logged_start = translated["Logged On"]["date"]["start"]
    assert logged_start != "2023-10-05"
    assert datetime.fromisoformat(logged_start).year == datetime.now().year


def test_create_entry_auto_fills_date_when_llm_omits_it(mock_notion, config, fake_schema):
    mock_notion.get_schema.return_value = fake_schema
    mock_notion.create_entry.return_value = {"id": "page-1"}

    tool_create_entry(mock_notion, config, properties={"Meal": "Toast"})

    args, _kwargs = mock_notion.create_entry.call_args
    translated = args[1]
    assert "Logged On" in translated
    assert datetime.fromisoformat(translated["Logged On"]["date"]["start"]).year == datetime.now().year


def test_create_entry_unknown_property_returns_error_string_not_raise(mock_notion, config, fake_schema):
    mock_notion.get_schema.return_value = fake_schema

    result = tool_create_entry(mock_notion, config, properties={"Meal": "Toast", "Nonexistent": "x"})

    assert result.startswith("Error:")
    mock_notion.create_entry.assert_not_called()


def test_create_entry_missing_title_returns_error_and_skips_notion(mock_notion, config, fake_schema):
    mock_notion.get_schema.return_value = fake_schema

    result = tool_create_entry(mock_notion, config, properties={"Calories": 100})

    assert result.startswith("Error:")
    assert "Meal" in result
    mock_notion.create_entry.assert_not_called()


def test_create_entry_notion_service_error_returns_error_string(mock_notion, config, fake_schema):
    mock_notion.get_schema.return_value = fake_schema
    mock_notion.create_entry.side_effect = NotionServiceError("boom")

    result = tool_create_entry(mock_notion, config, properties={"Meal": "Toast", "Calories": 100})

    assert result == "Error: boom"


def test_update_entry_properties_translates_and_calls_notion(mock_notion, config, fake_schema):
    mock_notion.get_schema.return_value = fake_schema
    mock_notion.update_entry.return_value = {"id": "page-1"}

    result = json.loads(
        tool_update_entry_properties(mock_notion, config, page_id="page-1", properties={"Flagged": True})
    )

    mock_notion.update_entry.assert_called_once_with("page-1", {"Flagged": {"checkbox": True}})
    assert result == {"page_id": "page-1", "status": "updated"}


def test_append_note_calls_notion(mock_notion, config):
    result = json.loads(tool_append_note(mock_notion, config, page_id="page-1", text="hi"))

    mock_notion.append_note.assert_called_once_with("page-1", "hi")
    assert result == {"page_id": "page-1", "status": "note appended"}


def test_tool_dispatch_contains_all_tool_names():
    assert set(TOOL_DISPATCH) == {
        "get_current_datetime",
        "list_databases",
        "get_database_schema",
        "query_recent_entries",
        "create_entry",
        "update_entry_properties",
        "append_note",
    }
