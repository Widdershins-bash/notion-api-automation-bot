from __future__ import annotations

import tkinter.messagebox as messagebox

from config import load_config
from gui import App
from notion_service import NotionService
from ollama_bootstrap import OllamaUnavailableError, ensure_ollama_running


def main() -> None:
    config = load_config()

    try:
        ollama_client = ensure_ollama_running(config.ollama_host)
    except OllamaUnavailableError as error:
        messagebox.showerror("Ollama isn't running", str(error))
        return

    notion = NotionService(config.notion_token)
    app = App(notion=notion, ollama_client=ollama_client, config=config)
    app.mainloop()


if __name__ == "__main__":
    main()
