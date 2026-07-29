from __future__ import annotations

from typing import Any, Callable

from config import PREVIEW_CONFIRM, Config
from notion_service import NotionService
from tools import TOOL_DISPATCH, TOOL_SCHEMAS, WRITE_TOOL_NAMES

MAX_TOOL_ITERATIONS = 8

SYSTEM_PROMPT = """You are a personal wellness and nutrition-log assistant with direct access to \
the user's Notion database of meals, macros, and how they felt afterward.

Rules you must follow:
- Never assume property names or option values. Call get_database_schema before your first \
write in a conversation (or whenever unsure), and use the exact property names it returns.
- The app fills in date-typed properties automatically with the real current time - never set \
a date property yourself, and never guess or invent a date.
- The property marked is_title in the schema is REQUIRED on every create_entry call. Put the \
short meal/entry description there - never omit it, and never put it in a different property \
just because its name sounds plausible.
- For every select/status property, you must use one of the exact option strings the schema \
returned - never invent a new option. If a select/status property looks like a symptom or \
reaction flag (e.g. options like Calm, Migraine, Gas), match it to whatever symptom the user \
mentioned even if they called it mild/slight/a little - a mild symptom is still that symptom, \
not "Calm". Only choose the no-symptom/calm option when nothing negative was reported. Never \
leave this property blank.
- When estimating nutrition (calories, protein, carbs, fat), use your own general knowledge. \
There is no external nutrition API - always phrase these as approximate estimates.
- Before writing a physiological-rationale note, consider calling query_recent_entries to see \
if similar past meals or symptoms give useful context for the comparison.
- When logging an entry, a typical sequence is: fetch the schema if you don't already know it \
this session, optionally check recent related entries, then create the entry with properties \
(title, macros, and the symptom/reaction flag) plus a short, plausible biological/physiological \
rationale note connecting the food to how the user felt.
- Keep your final reply concise and conversational. Tool calls are invisible to the user - only \
your plain-text replies are shown.
"""

ConfirmCallback = Callable[[str, dict[str, Any]], tuple[bool, dict[str, Any]]]


class AgentError(Exception):
    pass


def run_agent_turn(
    ollama_client: Any,
    notion: NotionService,
    config: Config,
    history: list[dict[str, Any]],
    user_message: str,
    mode: str,
    confirm_callback: ConfirmCallback | None = None,
) -> str:
    if not history:
        history.append({"role": "system", "content": SYSTEM_PROMPT})
    history.append({"role": "user", "content": user_message})

    for _ in range(MAX_TOOL_ITERATIONS):
        response = ollama_client.chat(model=config.ollama_model, messages=history, tools=TOOL_SCHEMAS)
        message = response["message"]

        tool_calls = message.get("tool_calls")

        assistant_entry: dict[str, Any] = {"role": "assistant", "content": message.get("content") or ""}
        if tool_calls:
            assistant_entry["tool_calls"] = tool_calls
        history.append(assistant_entry)

        if not tool_calls:
            return assistant_entry["content"]

        for call in tool_calls:
            name = call["function"]["name"]
            args = dict(call["function"]["arguments"] or {})

            if name in WRITE_TOOL_NAMES and mode == PREVIEW_CONFIRM:
                if confirm_callback is None:
                    raise AgentError("Preview & Confirm mode requires a confirm_callback")
                approved, edited_args = confirm_callback(name, args)
                if not approved:
                    result = "User rejected this write action. Do not retry it unless asked."
                else:
                    result = TOOL_DISPATCH[name](notion, config, **edited_args)
            else:
                result = TOOL_DISPATCH[name](notion, config, **args)

            history.append({"role": "tool", "name": name, "content": result})

    return (
        "I'm having trouble completing this after several steps - could you rephrase or "
        "simplify the request?"
    )
