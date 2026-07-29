from __future__ import annotations

import ollama

from config import load_config
from gui import App
from notion_service import NotionService


def main() -> None:
    config = load_config()
    notion = NotionService(config.notion_token)
    ollama_client = ollama.Client(host=config.ollama_host)
    app = App(notion=notion, ollama_client=ollama_client, config=config)
    app.mainloop()


if __name__ == "__main__":
    main()
