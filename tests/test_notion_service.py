from __future__ import annotations

import pytest

from notion_service import NotionServiceError


def test_resolve_data_source_id(notion_service):
    notion_service.client.databases.retrieve.return_value = {
        "data_sources": [{"id": "ds-1"}, {"id": "ds-2"}]
    }

    result = notion_service.resolve_data_source_id("db-1")

    notion_service.client.databases.retrieve.assert_called_once_with(database_id="db-1")
    assert result == "ds-1"


def test_resolve_data_source_id_no_sources_raises(notion_service):
    notion_service.client.databases.retrieve.return_value = {"data_sources": []}

    with pytest.raises(NotionServiceError):
        notion_service.resolve_data_source_id("db-1")


def test_get_schema_reads_from_data_source_not_database(notion_service, fake_schema):
    notion_service.client.data_sources.retrieve.return_value = {"properties": fake_schema}

    result = notion_service.get_schema("ds-1")

    notion_service.client.data_sources.retrieve.assert_called_once_with(data_source_id="ds-1")
    notion_service.client.databases.retrieve.assert_not_called()
    assert result == fake_schema


def test_query_recent_uses_default_sort_and_page_size(notion_service):
    notion_service.client.data_sources.query.return_value = {"results": [{"id": "page-1"}]}

    results = notion_service.query_recent("ds-1", limit=3)

    _, kwargs = notion_service.client.data_sources.query.call_args
    assert kwargs["data_source_id"] == "ds-1"
    assert kwargs["page_size"] == 3
    assert kwargs["sorts"] == [{"timestamp": "created_time", "direction": "descending"}]
    assert "filter" not in kwargs
    assert results == [{"id": "page-1"}]


def test_query_recent_passes_filter_when_given(notion_service):
    notion_service.client.data_sources.query.return_value = {"results": []}
    filter_obj = {"property": "Meal", "rich_text": {"contains": "banana"}}

    notion_service.query_recent("ds-1", filter_obj=filter_obj)

    _, kwargs = notion_service.client.data_sources.query.call_args
    assert kwargs["filter"] == filter_obj


def test_create_entry_uses_data_source_id_parent(notion_service):
    notion_service.client.pages.create.return_value = {"id": "page-1"}

    notion_service.create_entry("ds-1", {"Meal": {"title": []}})

    _, kwargs = notion_service.client.pages.create.call_args
    assert kwargs["parent"] == {"type": "data_source_id", "data_source_id": "ds-1"}
    notion_service.client.blocks.children.append.assert_not_called()


def test_create_entry_appends_note_when_given(notion_service):
    notion_service.client.pages.create.return_value = {"id": "page-1"}

    notion_service.create_entry("ds-1", {"Meal": {"title": []}}, note_text="Felt good.")

    notion_service.client.blocks.children.append.assert_called_once()
    _, kwargs = notion_service.client.blocks.children.append.call_args
    assert kwargs["block_id"] == "page-1"


def test_update_entry_calls_pages_update(notion_service):
    notion_service.client.pages.update.return_value = {"id": "page-1"}

    result = notion_service.update_entry("page-1", {"Flagged": {"checkbox": True}})

    notion_service.client.pages.update.assert_called_once_with(
        page_id="page-1", properties={"Flagged": {"checkbox": True}}
    )
    assert result == {"id": "page-1"}


def test_append_note_builds_paragraph_block(notion_service):
    notion_service.append_note("page-1", "Felt good after breakfast.")

    _, kwargs = notion_service.client.blocks.children.append.call_args
    assert kwargs["block_id"] == "page-1"
    block = kwargs["children"][0]
    assert block["type"] == "paragraph"
    assert block["paragraph"]["rich_text"][0]["text"]["content"] == "Felt good after breakfast."


def test_search_data_sources_filters_on_data_source(notion_service):
    notion_service.client.search.return_value = {"results": [{"id": "ds-1"}]}

    results = notion_service.search_data_sources(query="wellness")

    notion_service.client.search.assert_called_once_with(
        query="wellness", filter={"property": "object", "value": "data_source"}
    )
    assert results == [{"id": "ds-1"}]


@pytest.mark.parametrize(
    "method_name, args",
    [
        ("resolve_data_source_id", ("db-1",)),
        ("get_schema", ("ds-1",)),
        ("query_recent", ("ds-1",)),
        ("create_entry", ("ds-1", {})),
        ("update_entry", ("page-1", {})),
        ("append_note", ("page-1", "text")),
        ("search_data_sources", ()),
    ],
)
def test_api_response_error_is_wrapped_not_propagated(
    notion_service, api_response_error_factory, method_name, args
):
    error = api_response_error_factory("something went wrong")
    for mock_method in (
        notion_service.client.databases.retrieve,
        notion_service.client.data_sources.retrieve,
        notion_service.client.data_sources.query,
        notion_service.client.pages.create,
        notion_service.client.pages.update,
        notion_service.client.blocks.children.append,
        notion_service.client.search,
    ):
        mock_method.side_effect = error

    with pytest.raises(NotionServiceError) as exc_info:
        getattr(notion_service, method_name)(*args)

    assert "something went wrong" in str(exc_info.value)
