from __future__ import annotations

from unittest.mock import MagicMock

import pytest

import ollama_agent
from config import AUTO_WRITE, PREVIEW_CONFIRM
from ollama_agent import MAX_TOOL_ITERATIONS, AgentError, run_agent_turn


def test_plain_text_response_returns_immediately(scripted_ollama_client, config):
    client = scripted_ollama_client([{"role": "assistant", "content": "Logged it!"}])

    reply = run_agent_turn(client, MagicMock(), config, [], "hi", PREVIEW_CONFIRM)

    assert reply == "Logged it!"
    assert len(client.calls) == 1


def test_write_tool_call_routes_through_confirm_callback_when_preview(
    scripted_ollama_client, config, monkeypatch
):
    notion = MagicMock()
    responses = [
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"function": {"name": "create_entry", "arguments": {"properties": {"Meal": "toast"}}}}
            ],
        },
        {"role": "assistant", "content": "Done."},
    ]
    client = scripted_ollama_client(responses)

    dispatch_mock = MagicMock(return_value='{"page_id": "p1", "status": "created"}')
    monkeypatch.setitem(ollama_agent.TOOL_DISPATCH, "create_entry", dispatch_mock)

    confirm_calls = []

    def confirm_callback(name, args):
        confirm_calls.append((name, args))
        return True, args

    reply = run_agent_turn(
        client, notion, config, [], "log toast", PREVIEW_CONFIRM, confirm_callback=confirm_callback
    )

    assert reply == "Done."
    assert confirm_calls == [("create_entry", {"properties": {"Meal": "toast"}})]
    dispatch_mock.assert_called_once_with(notion, config, properties={"Meal": "toast"})


def test_rejected_confirm_skips_dispatch(scripted_ollama_client, config, monkeypatch):
    responses = [
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"function": {"name": "create_entry", "arguments": {"properties": {}}}}],
        },
        {"role": "assistant", "content": "Okay, not logging that."},
    ]
    client = scripted_ollama_client(responses)
    history: list = []

    dispatch_mock = MagicMock()
    monkeypatch.setitem(ollama_agent.TOOL_DISPATCH, "create_entry", dispatch_mock)

    reply = run_agent_turn(
        client,
        MagicMock(),
        config,
        history,
        "log something",
        PREVIEW_CONFIRM,
        confirm_callback=lambda name, args: (False, args),
    )

    assert reply == "Okay, not logging that."
    dispatch_mock.assert_not_called()
    assert history[-2]["content"] == "User rejected this write action. Do not retry it unless asked."


def test_preview_confirm_without_callback_raises(scripted_ollama_client, config):
    responses = [
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"function": {"name": "create_entry", "arguments": {"properties": {}}}}],
        }
    ]
    client = scripted_ollama_client(responses)

    with pytest.raises(AgentError):
        run_agent_turn(client, MagicMock(), config, [], "log something", PREVIEW_CONFIRM)


def test_auto_write_mode_never_calls_confirm_callback(scripted_ollama_client, config, monkeypatch):
    responses = [
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"function": {"name": "create_entry", "arguments": {"properties": {}}}}],
        },
        {"role": "assistant", "content": "Logged."},
    ]
    client = scripted_ollama_client(responses)

    dispatch_mock = MagicMock(return_value='{"status": "created"}')
    monkeypatch.setitem(ollama_agent.TOOL_DISPATCH, "create_entry", dispatch_mock)

    def confirm_callback(name, args):
        raise AssertionError("confirm_callback should not be called in auto-write mode")

    reply = run_agent_turn(
        client, MagicMock(), config, [], "log something", AUTO_WRITE, confirm_callback=confirm_callback
    )

    assert reply == "Logged."
    dispatch_mock.assert_called_once()


def test_iteration_cap_returns_fallback_message(scripted_ollama_client, config, monkeypatch):
    looping_response = {
        "role": "assistant",
        "content": "",
        "tool_calls": [{"function": {"name": "get_current_datetime", "arguments": {}}}],
    }
    responses = [dict(looping_response) for _ in range(MAX_TOOL_ITERATIONS)]
    client = scripted_ollama_client(responses)

    dispatch_mock = MagicMock(return_value="{}")
    monkeypatch.setitem(ollama_agent.TOOL_DISPATCH, "get_current_datetime", dispatch_mock)

    reply = run_agent_turn(client, MagicMock(), config, [], "loop forever", AUTO_WRITE)

    assert "trouble completing" in reply
    assert len(client.calls) == MAX_TOOL_ITERATIONS


def test_tool_results_appended_to_history_for_next_call(scripted_ollama_client, config, monkeypatch):
    responses = [
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"function": {"name": "get_current_datetime", "arguments": {}}}],
        },
        {"role": "assistant", "content": "Today is logged."},
    ]
    client = scripted_ollama_client(responses)

    dispatch_mock = MagicMock(return_value='{"iso_datetime": "2026-07-28T00:00:00"}')
    monkeypatch.setitem(ollama_agent.TOOL_DISPATCH, "get_current_datetime", dispatch_mock)

    run_agent_turn(client, MagicMock(), config, [], "what day is it", AUTO_WRITE)

    second_call_messages = client.calls[1]["messages"]
    tool_messages = [m for m in second_call_messages if m["role"] == "tool"]
    assert tool_messages[-1]["content"] == '{"iso_datetime": "2026-07-28T00:00:00"}'
    assert tool_messages[-1]["name"] == "get_current_datetime"
