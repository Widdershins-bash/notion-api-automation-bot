from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

from notion_service import NotionService  # noqa: E402


def main() -> None:
    load_dotenv()
    if len(sys.argv) != 2:
        print("Usage: python scripts/resolve_data_source.py <database_id>")
        sys.exit(1)

    database_id = sys.argv[1]
    token = os.getenv("INTEGRATION_AUTOMATION_KEY")
    if not token:
        print("INTEGRATION_AUTOMATION_KEY is not set in .env")
        sys.exit(1)

    notion = NotionService(token)
    data_source_id = notion.resolve_data_source_id(database_id)
    print(f"data_source_id: {data_source_id}")

    schema = notion.get_schema(data_source_id)
    print("Schema:")
    print(json.dumps({name: prop.get("type") for name, prop in schema.items()}, indent=2))

    print()
    print(f"Add this to your .env: NOTION_DATA_SOURCE_ID={data_source_id}")


if __name__ == "__main__":
    main()
