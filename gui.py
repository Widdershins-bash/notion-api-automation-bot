from __future__ import annotations

import queue
import threading
import uuid
from typing import Any

import ttkbootstrap as tb
from ttkbootstrap.constants import BOTH, DANGER, END, LEFT, PRIMARY, RIGHT, SUCCESS, WORD, X

from config import AUTO_WRITE, PREVIEW_CONFIRM, Config
from notion_service import NotionService
from ollama_agent import run_agent_turn

# Accent hues pulled from the Nord palette so transcript tags and the confirm dialog stay
# consistent whether the window is following the light or dark system theme.
_USER_COLOR = "#5e81ac"
_ASSISTANT_COLOR = "#a3be8c"
_ERROR_COLOR = "#bf616a"


class App(tb.Window):
    def __init__(self, notion: NotionService, ollama_client: Any, config: Config):
        super().__init__(
            title="Notion Wellness Agent",
            light_theme="nord-light",
            dark_theme="nord-dark",
            size=(700, 580),
            minsize=(480, 360),
        )
        self.notion = notion
        self.ollama_client = ollama_client
        self.config_ = config
        self.history: list[dict[str, Any]] = []
        self.busy = False

        self.outbound_q: queue.Queue = queue.Queue()
        self.confirm_response_q: queue.Queue = queue.Queue()

        self._build_widgets()
        self.after(100, self._poll_outbound)

    def _build_widgets(self) -> None:
        header = tb.Frame(self, padding=(14, 12))
        header.pack(fill=X)
        tb.Label(header, text="Notion Wellness Agent", font=("Segoe UI", 15, "bold")).pack(side=LEFT)

        self.auto_write_var = tb.BooleanVar(value=False)
        self.mode_label_var = tb.StringVar(value="Preview & Confirm")
        tb.Label(header, textvariable=self.mode_label_var, bootstyle="secondary").pack(
            side=RIGHT, padx=(0, 10)
        )
        tb.Checkbutton(
            header,
            text="Auto-write",
            variable=self.auto_write_var,
            bootstyle="round-toggle",
            command=self._on_mode_toggle,
        ).pack(side=RIGHT, padx=(10, 10))

        self.transcript = tb.ScrolledText(
            self, padding=10, auto_hide=True, wrap=WORD, state="disabled", font=("Segoe UI", 10)
        )
        self.transcript.pack(fill=BOTH, expand=True, padx=14, pady=(0, 10))
        self.transcript.tag_configure("user", foreground=_USER_COLOR, font=("Segoe UI", 10, "bold"))
        self.transcript.tag_configure("assistant", foreground=_ASSISTANT_COLOR)
        self.transcript.tag_configure("error", foreground=_ERROR_COLOR, font=("Segoe UI", 10, "bold"))

        input_frame = tb.Frame(self, padding=(14, 0, 14, 14))
        input_frame.pack(fill=X)

        self.input_entry = tb.Entry(input_frame, font=("Segoe UI", 10))
        self.input_entry.pack(side=LEFT, fill=X, expand=True, ipady=4)
        self.input_entry.bind("<Return>", lambda _event: self._on_send())
        self.input_entry.focus_set()

        self.send_button = tb.Button(input_frame, text="Send", bootstyle=PRIMARY, command=self._on_send)
        self.send_button.pack(side=LEFT, padx=(10, 0))

    def _on_mode_toggle(self) -> None:
        mode = AUTO_WRITE if self.auto_write_var.get() else PREVIEW_CONFIRM
        self.mode_label_var.set("Auto-write" if mode == AUTO_WRITE else "Preview & Confirm")

    def _append_transcript(self, text: str, tag: str | None = None) -> None:
        self.transcript.configure(state="normal")
        self.transcript.insert(END, text + "\n", tag or ())
        self.transcript.configure(state="disabled")
        self.transcript.see(END)

    def _on_send(self) -> None:
        if self.busy:
            return
        message = self.input_entry.get().strip()
        if not message:
            return
        self.input_entry.delete(0, END)
        self._append_transcript(f"You: {message}", "user")

        self.busy = True
        self.input_entry.configure(state="disabled")
        self.send_button.configure(state="disabled")

        mode = AUTO_WRITE if self.auto_write_var.get() else PREVIEW_CONFIRM
        thread = threading.Thread(target=self._run_turn, args=(message, mode), daemon=True)
        thread.start()

    def _run_turn(self, message: str, mode: str) -> None:
        try:
            reply = run_agent_turn(
                self.ollama_client,
                self.notion,
                self.config_,
                self.history,
                message,
                mode,
                confirm_callback=self._confirm_callback,
            )
            self.outbound_q.put({"type": "assistant_message", "text": reply})
        except Exception as error:  # keeps the worker thread from dying silently
            self.outbound_q.put({"type": "error", "text": str(error)})

    def _confirm_callback(self, tool_name: str, args: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
        request_id = str(uuid.uuid4())
        self.outbound_q.put(
            {"type": "confirm_request", "request_id": request_id, "tool_name": tool_name, "args": args}
        )
        while True:
            response = self.confirm_response_q.get()
            if response["request_id"] == request_id:
                return response["approved"], response["edited_args"]

    def _poll_outbound(self) -> None:
        try:
            while True:
                item = self.outbound_q.get_nowait()
                self._handle_outbound(item)
        except queue.Empty:
            pass
        self.after(100, self._poll_outbound)

    def _handle_outbound(self, item: dict[str, Any]) -> None:
        item_type = item["type"]
        if item_type == "assistant_message":
            self._append_transcript(f"Agent: {item['text']}", "assistant")
            self._end_turn()
        elif item_type == "error":
            self._append_transcript(f"Error: {item['text']}", "error")
            self._end_turn()
        elif item_type == "confirm_request":
            self._show_confirm_dialog(item)

    def _end_turn(self) -> None:
        self.busy = False
        self.input_entry.configure(state="normal")
        self.send_button.configure(state="normal")
        self.input_entry.focus_set()

    def _show_confirm_dialog(self, item: dict[str, Any]) -> None:
        request_id = item["request_id"]
        tool_name = item["tool_name"]
        args = dict(item["args"])

        dialog = tb.Toplevel(title="Confirm Notion Write", transient=self, size=(420, 360))
        dialog.grab_set()

        tb.Label(dialog, text=f"Action: {tool_name}", font=("Segoe UI", 11, "bold")).pack(
            anchor="w", padx=14, pady=(14, 6)
        )

        note_key = "note_text" if "note_text" in args else ("text" if "text" in args else None)
        details = {k: v for k, v in args.items() if k != note_key}
        if details:
            tb.Label(dialog, text="Properties / arguments:", bootstyle="secondary").pack(
                anchor="w", padx=14
            )
            for key, value in details.items():
                tb.Label(dialog, text=f"  {key}: {value}", wraplength=380, justify=LEFT).pack(
                    anchor="w", padx=14
                )

        note_widget: tb.ScrolledText | None = None
        if note_key is not None:
            tb.Label(dialog, text="Note text (editable):", bootstyle="secondary").pack(
                anchor="w", padx=14, pady=(10, 2)
            )
            note_widget = tb.ScrolledText(dialog, height=6, auto_hide=True, wrap=WORD)
            note_widget.insert("1.0", args.get(note_key) or "")
            note_widget.pack(fill=BOTH, expand=True, padx=14, pady=(0, 10))

        button_frame = tb.Frame(dialog, padding=(14, 0, 14, 14))
        button_frame.pack(fill=X)

        def respond(approved: bool) -> None:
            edited_args = dict(args)
            if note_widget is not None and note_key is not None:
                edited_args[note_key] = note_widget.get("1.0", END).strip()
            dialog.grab_release()
            dialog.destroy()
            self.confirm_response_q.put(
                {"request_id": request_id, "approved": approved, "edited_args": edited_args}
            )

        tb.Button(button_frame, text="Approve", bootstyle=SUCCESS, command=lambda: respond(True)).pack(
            side=LEFT, padx=(0, 8)
        )
        tb.Button(button_frame, text="Cancel", bootstyle=DANGER, command=lambda: respond(False)).pack(
            side=LEFT
        )
