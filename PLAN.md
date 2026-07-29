**Preferred model: `qwen2.5:7b-instruct` (served locally via Ollama)**

## Context

The user wants a desktop agent that can converse in natural language, see their whole Notion workspace (specifically one existing combined "meal + wellness" database), and log/query entries on command — e.g. "For breakfast I ate banana pancakes with grapes, my stomach felt good" should result in the agent stamping the real date/time, estimating macros, setting a wellness flag, and writing a short biologically-grounded note, all without the user touching Notion directly.

The user asked for this to be built as an "openclaw" agent via Ollama; that name doesn't correspond to anything in this repo or any known framework, and the user confirmed they don't have a specific tool in mind — they asked me to recommend the best-fit approach. Given the project's existing minimal style and that the user has no discrete GPU (integrated graphics + 16GB RAM, CPU-bound inference), the recommendation is a **lightweight custom tool-calling loop using the official `ollama` Python client directly** (no LangChain/CrewAI/AutoGen) — sufficient for this scope and easiest to debug.

This is a green-field build. The repo's only prior code (`daily_grind.py`, `main.py`) has been deleted, and **per the user's explicit instruction, it is not used as a reference or basis for this design** — the Notion integration approach below is derived fresh from Notion's current official API documentation and SDK, not from the old script's patterns.

### Notion API research (done directly against developers.notion.com and PyPI)

- The latest Notion API version is **`2026-03-11`** (supersedes `2025-09-03`, which the deleted old code targeted). The database/data-source split introduced in `2025-09-03` is still the model in `2026-03-11`; the only further changes are minor (e.g. `append block children` takes a `position` object instead of an `after` param) and don't affect this design.
- Notion does **not** publish an official Python SDK — only an official JS SDK. However, the community-maintained `notion-client` package (PyPI, import name `notion_client`, GitHub `ramnes/notion-sdk-py`) is current (v3.1.0, May 2026) and **already supports the data-source model** (`data_sources.query()`, `data_source_id` parents, etc.), with built-in auth handling, pagination helpers (`iterate_paginated_api`/`collect_paginated_api`), and structured error handling (`APIResponseError`). This is simpler and more efficient than hand-rolling raw `requests` calls (no manual header/version/JSON plumbing), so **the plan uses this SDK** instead of raw HTTP.
- Important correction from research: in the current API, the **property schema (`properties`) lives on the *data source* object**, not the database object. Retrieving `GET /v1/databases/{id}` only gives you the list of `data_sources` (id + name); you must separately call `GET /v1/data_sources/{id}` (`notion.data_sources.retrieve(...)`) to get the actual property schema.
- The `search` endpoint's object filter now supports `"page"` and `"data_source"` (not `"database"`) — so any workspace-discovery tool should filter on `data_source`.
- Since the user's target is **one single existing combined database**, and ordinary (non-multi-source) Notion databases have exactly one data source, the simplest efficient design is: **resolve the data_source_id once during setup** (via a tiny one-off script) and store it directly in `.env`, so the running app never needs the extra `databases.retrieve` → resolve step at all. The app still supports resolving from a database_id as a fallback/discovery path (for the `list_databases` tool), but the primary configured path skips it entirely.

Other confirmed requirements from the user:
- Macro estimates come from the LLM's own nutrition knowledge only (no external nutrition API).
- UI must be a **Tkinter desktop app**, not just CLI.
- A mode toggle switches between **Auto-write** and **Preview & Confirm** (stage the exact Notion write, show a dialog, let the user edit/approve/cancel). **Default mode is Preview & Confirm** while the user is still bug-fixing.
- Hardware: integrated graphics, 16GB RAM → CPU-bound inference → pick a small/medium tool-calling-capable model.

## Model recommendation

`qwen2.5:7b-instruct` — reliable native tool-calling support, and at Q4 quantization (Ollama's default pull) needs roughly 4-5GB RAM, comfortably fitting alongside the OS and app on 16GB with CPU-only inference. If tool-calling proves flaky, fall back to `qwen2.5:3b-instruct` (faster, less reliable at chained tool calls). If the user later adds a discrete GPU, upgrading to `qwen2.5:14b-instruct` or `qwen2.5:32b-instruct` is a drop-in change (same family, same system prompt/tool schemas, just change `OLLAMA_MODEL`).

## File layout

```
NotionAutomation/
├── PLAN.md
├── .env
├── requirements.txt
├── config.py
├── notion_service.py
├── tools.py
├── ollama_agent.py
├── gui.py
├── app.py
├── scripts/
│   └── resolve_data_source.py
└── tests/
    ├── conftest.py
    ├── test_notion_service.py
    ├── test_tools.py
    └── test_ollama_agent.py
```

(Module is named `notion_service.py`, not `notion_client.py`, to avoid shadowing the installed `notion_client` package.)

## Notion integration (`notion_service.py`)

Thin `NotionService` wrapper around `notion_client.Client(auth=INTEGRATION_AUTOMATION_KEY)`:
- `resolve_data_source_id(database_id)` — `client.databases.retrieve(database_id)`, returns `data_sources[0]["id"]`. Used only by the one-off setup script and the fallback discovery path, not on every app run.
- `get_schema(data_source_id)` — `client.data_sources.retrieve(data_source_id)["properties"]`: name → {type, options for select/status/multi_select}. Called once per chat session before the agent's first write.
- `query_recent(data_source_id, limit=5, sorts=None, filter_obj=None)` — `client.data_sources.query(data_source_id=..., page_size=limit, sorts=sorts, filter=filter_obj)`. Default sort: `[{"timestamp": "created_time", "direction": "descending"}]` unless the schema has its own date property.
- `create_entry(data_source_id, properties, note_text=None)` — `client.pages.create(parent={"type": "data_source_id", "data_source_id": data_source_id}, properties=properties)`, then `append_note` if `note_text` given.
- `update_entry(page_id, properties)` — `client.pages.update(page_id=page_id, properties=properties)`.
- `append_note(page_id, text)` — `client.blocks.children.append(block_id=page_id, children=[{"object": "block", "type": "paragraph", "paragraph": {"rich_text": [{"type": "text", "text": {"content": text}}]}}])`.
- `search_data_sources(query="")` — `client.search(query=query, filter={"property": "object", "value": "data_source"})`. Backs the `list_databases` tool (workspace discovery/fallback only — the primary flow uses the pre-configured data source).

Errors: catch `notion_client.errors.APIResponseError`, return a short string (status + message) that gets fed back to the LLM as the tool result, or shown inline in the GUI transcript. No retry/backoff — personal tool, keep simple.

## Tools exposed to the LLM (`tools.py`)

Seven tools, matching the use case with no extra surface:
1. **get_current_datetime** — no params; returns real ISO datetime + weekday. Prevents the model from ever guessing "today."
2. **list_databases(query="")** — workspace search fallback/debug aid (`search_data_sources`).
3. **get_database_schema()** — property names/types/options for the configured data source, called once per session before first write.
4. **query_recent_entries(limit=5, filter_property=None, filter_contains=None)** — backs pattern-comparison ("have I felt this way after similar meals before?").
5. **create_entry(properties, note_text=None)** — `properties` is a *simplified* name→value dict; `tools.py` translates it into Notion's typed envelopes using the schema from #3 (this is the key reliability trick — the small model never has to emit `{"select": {"name": ...}}` itself).
6. **update_entry_properties(page_id, properties)** — same simplified-dict translation.
7. **append_note(page_id, text)** — one paragraph rich-text block.

`tools.py` exports `TOOL_SCHEMAS` (for `ollama.chat(tools=...)`), `WRITE_TOOL_NAMES = {"create_entry", "update_entry_properties", "append_note"}` (drives Preview & Confirm gating), and `TOOL_DISPATCH` (name → callable taking `(notion: NotionService, **kwargs)`).

## Agent loop (`ollama_agent.py`)

System prompt instructs: always call `get_current_datetime` before anything date-dependent; always call `get_database_schema` before the first write in a session and use its exact property names/types; estimate macros from general knowledge and label them approximate; optionally check recent entries for pattern comparison before writing a physiological-rationale note; keep final replies concise.

Loop: append user message → `client.chat(model=OLLAMA_MODEL, messages=history, tools=TOOL_SCHEMAS)` → if `tool_calls` present, for each call dispatch it (routing through `confirm_callback` first when `name in WRITE_TOOL_NAMES and mode == PREVIEW_CONFIRM`), append tool results to history, loop again → once the model replies with no tool calls, return that text. Cap iterations (e.g. 8) with a graceful fallback message to avoid infinite tool-loops. `ollama_agent.py` stays GUI-agnostic — `confirm_callback` is injected by `app.py`/`gui.py`.

## Tkinter GUI (`gui.py`) + threading

- Layout: header row (title + a `ttk.Checkbutton` mode toggle, unchecked = Preview & Confirm by default, label reflects current mode), a scrollable read-only `tk.Text` transcript, and a bottom `ttk.Entry` + Send button (Enter key bound too), disabled while a turn is in flight.
- Each submitted message spawns a fresh daemon worker thread running the agent loop (simpler than a persistent worker+queue, since turns are inherently sequential).
- Cross-thread communication via two `queue.Queue`s: `outbound_q` (worker → GUI: assistant messages, errors, confirm requests tagged with a `request_id`) polled every ~100ms via `root.after`, and `confirm_q` (GUI → worker: `{request_id, approved, edited_args}`) — the worker blocks on `confirm_q.get()` while the main thread drives a modal `Toplevel` confirm dialog, so this is a safe one-way handshake, not a deadlock.
- Confirm dialog shows: tool name, target (data source name + page title, or "new entry"), property changes (name: value, or old→new for updates), and an **editable** text box pre-filled with the proposed note so the user can tweak it before Approve; Cancel sends `approved=False` and the agent is told the user rejected the write.

## Setup (one-time, outside code)

1. Install Ollama for Windows; `ollama pull qwen2.5:7b-instruct`.
2. Confirm Ollama is serving (`http://localhost:11434`).
3. In Notion, open the combined meal/wellness database → Connections → share it with the existing integration (the one behind `INTEGRATION_AUTOMATION_KEY`) if not already shared.
4. Run `scripts/resolve_data_source.py <database_id>` once (paste the database's id from its URL) — it prints the resolved `data_source_id` and its property schema.
5. Add to `.env`: `NOTION_DATA_SOURCE_ID` (from step 4), optionally `OLLAMA_MODEL` / `OLLAMA_HOST` if deviating from defaults. Existing `INTEGRATION_AUTOMATION_KEY` is reused; `DAILY_GRIND_ID` is left untouched/unused.
6. `pip install -r requirements.txt` (add `pytest` too, as a dev dependency) in the existing `.venv`. Flag: the venv's Python is 3.14.0rc3 (pre-release) — verify `pip install notion-client ollama pytest` resolves working wheels; fall back to a 3.12/3.13 venv only if it doesn't.

## Automated test suite (`tests/`, pytest)

Since this project has real side effects against an external API, the test suite mocks both external services (`notion_client.Client` and `ollama`) so it runs fully offline, with no live Ollama server or Notion credentials required — safe to run on every change.

- **`tests/conftest.py`**: fixtures for a fake schema dict (covering `title`, `rich_text`, `number`, `select`, `status`, `checkbox`, `date` property types so translation logic is exercised for each), a `FakeNotionService` (or a `NotionService` constructed with a `unittest.mock.MagicMock()` standing in for `notion_client.Client`) with canned return values, and a scriptable fake Ollama client whose `.chat()` returns a queued sequence of responses (tool calls, then a final plain-text message).
- **`tests/test_notion_service.py`**: verifies `NotionService` methods call the underlying `notion_client.Client` with the right arguments and translate responses correctly — e.g. `create_entry` builds `parent={"type": "data_source_id", "data_source_id": ...}`, `append_note` builds a correctly-shaped paragraph block, `get_schema` returns the data source's `properties` (not the database's), `resolve_data_source_id` extracts `data_sources[0]["id"]`. Also test that an `APIResponseError` raised by the mocked client is caught and converted to a short string result rather than propagating.
- **`tests/test_tools.py`**: the most important suite — tests the simplified-properties-to-Notion-envelope translation (e.g. given the fake schema, `{"How I Felt": "Good"}` → `{"How I Felt": {"select": {"name": "Good"}}}`; a `number`-typed property passes through raw; a `title`/`rich_text` property wraps into the rich-text array shape). Also tests `TOOL_DISPATCH` entries end-to-end against the `FakeNotionService` (e.g. `create_entry` dispatch calls `NotionService.create_entry` with correctly-translated properties and returns a string summary), and that unknown/malformed property names or types raise a clear error rather than silently mis-writing data.
- **`tests/test_ollama_agent.py`**: drives `run_agent_turn` with the scripted fake Ollama client to verify: (a) a plain-text-only response (no tool calls) returns immediately; (b) a write-tool call (e.g. `create_entry`) in `PREVIEW_CONFIRM` mode invokes `confirm_callback` before dispatching, and if `confirm_callback` returns `approved=False`, the real Notion-calling function is never invoked; (c) in `AUTO_WRITE` mode, `confirm_callback` is never invoked; (d) the iteration cap (e.g. 8) is enforced and returns the fallback message if the fake client keeps returning tool calls forever; (e) tool results get appended to `history` in the shape the next `chat()` call expects.
- Run via `pytest` from the project root; these should all pass with no network access and no running Ollama instance, making them safe to re-run after every change to `notion_service.py`, `tools.py`, or `ollama_agent.py`.
- `gui.py` itself is kept intentionally thin (widget wiring + queue plumbing only, no business logic) specifically so it doesn't need its own test coverage — its correctness is covered by the manual end-to-end steps below plus the fact that all the logic it calls into is already unit-tested.

## Manual end-to-end verification

Cheapest-first, so failures isolate to one layer, run after the automated suite passes:
1. `scripts/resolve_data_source.py` — confirms auth + the database→data_source resolution works against the real workspace, and shows the real property schema before any LLM code exists.
2. Extend it (or a second script) to call `NotionService.query_recent(data_source_id, limit=3)` and print raw results — confirms querying and reveals real property shapes, cross-checked against the fake schema used in the automated tests.
3. Extend further to attempt one manual `create_entry` call with hand-built properties (bypassing the LLM), and separately test `append_note` — confirms the write path works end-to-end against the real API before the agent touches it.
4. Run the full app: ask "what's today's date?" and confirm it matches the real system date — proves `get_current_datetime` is actually invoked and used.
5. Ask "what properties does this database have?" and cross-check against step 1's output.
6. Ask something like "have I logged anything like bananas recently?" and confirm it's grounded in real query results from step 2.
7. Give the exact banana-pancakes example in the default Preview & Confirm mode — confirm the dialog shows plausible target/properties/note, edit the note, Approve, then manually verify in the real Notion UI that the page matches.
8. Repeat and Cancel instead — verify nothing was written.
9. Flip the toggle to Auto-write, repeat a similar prompt, confirm no dialog appears and the write lands correctly.
10. While a turn is in flight, confirm the window stays responsive (scrollable/resizable) — validates the threading design.
