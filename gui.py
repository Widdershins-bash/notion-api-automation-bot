from __future__ import annotations

import queue
import threading
import uuid
from typing import Any

import ttkbootstrap as tb
from ttkbootstrap.constants import BOTH, END, LEFT, RIGHT, WORD, X

import theme
from config import AUTO_WRITE, DEFAULT_MODE, PREVIEW_CONFIRM, Config
from notion_service import NotionService
from ollama_agent import run_agent_turn


class App(tb.Window):
    def __init__(self, notion: NotionService, ollama_client: Any, config: Config):
        icon_path = theme.ICON_PATH if theme.ICON_PATH.exists() else None
        super().__init__(
            title="Food Logger",
            themename="bootstrap-dark",  # placeholder - apply_theme() below registers and
            size=(700, 580),  # switches to the real "brand-dark" theme (registration needs
            minsize=(420, 320),  # a live Style instance, which only exists after this call)
            iconphoto=str(icon_path) if icon_path else None,
        )
        theme.apply_theme(self)
        theme.sync_titlebar(self)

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
        # Row 0 (header) and row 2 (input bar) keep their natural size; only row 1
        # (the transcript) grows or shrinks with the window, so the input box is
        # never squeezed out when the window gets small.
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        header = tb.Frame(self, padding=(14, 12))
        header.grid(row=0, column=0, sticky="ew")
        tb.Label(header, text=self.title(), font=("Segoe UI", 15, "bold")).pack(side=LEFT)

        starts_auto = DEFAULT_MODE == AUTO_WRITE
        self.auto_write_var = tb.BooleanVar(value=starts_auto)
        self.mode_label_var = tb.StringVar(value="Auto-write" if starts_auto else "Preview & Confirm")
        tb.Label(header, textvariable=self.mode_label_var, style="Muted.TLabel").pack(side=RIGHT, padx=(0, 10))
        tb.Checkbutton(
            header,
            text="Auto-write",
            variable=self.auto_write_var,
            bootstyle="round-toggle",
            command=self._on_mode_toggle,
        ).pack(side=RIGHT, padx=(10, 10))

        transcript_panel = tb.Frame(self, style="Surface.TFrame", padding=10)
        transcript_panel.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 10))
        transcript_panel.grid_rowconfigure(0, weight=1)
        transcript_panel.grid_columnconfigure(0, weight=1)

        self.transcript = tb.ScrolledText(
            transcript_panel, auto_hide=True, wrap=WORD, state="disabled", font=("Segoe UI", 10)
        )
        self.transcript.grid(row=0, column=0, sticky="nsew")
        self.transcript.configure(
            background=theme.SURFACE,
            foreground=theme.TEXT_PRIMARY,
            insertbackground=theme.TEXT_PRIMARY,
            borderwidth=0,
            highlightthickness=0,
        )
        # ACCENT is reserved for buttons/toggle/highlights (used sparingly per the palette
        # brief) - chat text is distinguished by weight/color within TEXT_PRIMARY/SECONDARY only.
        self.transcript.tag_configure("user", foreground=theme.TEXT_PRIMARY, font=("Segoe UI", 10, "bold"))
        self.transcript.tag_configure("assistant", foreground=theme.TEXT_SECONDARY)
        self.transcript.tag_configure("error", foreground=theme.ERROR_TEXT, font=("Segoe UI", 10, "bold"))

        input_frame = tb.Frame(self, padding=(14, 0, 14, 14))
        input_frame.grid(row=2, column=0, sticky="ew")
        input_frame.grid_columnconfigure(0, weight=1)

        self.input_entry = tb.Entry(input_frame, font=("Segoe UI", 10))
        self.input_entry.grid(row=0, column=0, sticky="ew", ipady=4)
        self.input_entry.bind("<Return>", lambda _event: self._on_send())
        self.input_entry.focus_set()

        self.send_button = tb.Button(input_frame, text="Send", style="Accent.TButton", command=self._on_send)
        self.send_button.grid(row=0, column=1, padx=(10, 0))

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
        self.outbound_q.put({"type": "confirm_request", "request_id": request_id, "tool_name": tool_name, "args": args})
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

        dialog = tb.Toplevel(title="Confirm Notion Write", transient=self, size=(440, 380))
        dialog.configure(background=theme.SURFACE)
        dialog.grab_set()

        content = tb.Frame(dialog, style="Surface.TFrame", padding=14)
        content.pack(fill=BOTH, expand=True)

        tb.Label(content, text=f"Action: {tool_name}", style="Surface.TLabel", font=("Segoe UI", 11, "bold")).pack(
            anchor="w", pady=(0, 6)
        )

        note_key = "note_text" if "note_text" in args else ("text" if "text" in args else None)
        details = {k: v for k, v in args.items() if k != note_key}
        if details:
            tb.Label(content, text="Properties / arguments:", style="Muted.Surface.TLabel").pack(anchor="w")
            for key, value in details.items():
                tb.Label(content, text=f"  {key}: {value}", style="Surface.TLabel", wraplength=380, justify=LEFT).pack(
                    anchor="w"
                )

        note_widget: tb.ScrolledText | None = None
        if note_key is not None:
            tb.Label(content, text="Note text (editable):", style="Muted.Surface.TLabel").pack(anchor="w", pady=(10, 2))
            note_widget = tb.ScrolledText(content, height=6, auto_hide=True, wrap=WORD)
            note_widget.configure(
                background=theme.FIELD,
                foreground=theme.TEXT_PRIMARY,
                insertbackground=theme.TEXT_PRIMARY,
                borderwidth=0,
                highlightthickness=0,
            )
            note_widget.insert("1.0", args.get(note_key) or "")
            note_widget.pack(fill=BOTH, expand=True, pady=(0, 10))

        button_frame = tb.Frame(content, style="Surface.TFrame")
        button_frame.pack(fill=X)

        def respond(approved: bool) -> None:
            edited_args = dict(args)
            if note_widget is not None and note_key is not None:
                edited_args[note_key] = note_widget.get("1.0", END).strip()
            dialog.grab_release()
            dialog.destroy()
            self.confirm_response_q.put({"request_id": request_id, "approved": approved, "edited_args": edited_args})

        tb.Button(button_frame, text="Approve", style="Accent.TButton", command=lambda: respond(True)).pack(
            side=LEFT, padx=(0, 8)
        )
        tb.Button(button_frame, text="Cancel", style="Outline.TButton", command=lambda: respond(False)).pack(side=LEFT)
