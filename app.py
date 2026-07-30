from __future__ import annotations

import tkinter.messagebox as messagebox

from config import load_config
from gui import App
from notion_service import NotionService
from ollama_bootstrap import OllamaUnavailableError, ensure_ollama_running
from splash import run_with_splash


def main() -> None:
    config = load_config()
    notion = NotionService(config.notion_token)

    # Built (and its icon set) before Ollama is confirmed running, and kept hidden until then -
    # this app window is the process's one-and-only Tk root, with the splash below as its
    # Toplevel child, rather than a second independent Tk() root that would leave the real
    # window's titlebar icon reverted to the default Tk feather afterward.
    app = App(notion=notion, config=config)
    app.withdraw()

    ollama_client, error = run_with_splash(app, lambda: ensure_ollama_running(config.ollama_host))
    if error is not None:
        title = "Ollama isn't running" if isinstance(error, OllamaUnavailableError) else "Startup error"
        messagebox.showerror(title, str(error))
        app.destroy()
        return

    app.ollama_client = ollama_client
    app.deiconify()
    app.mainloop()


if __name__ == "__main__":
    main()
