import requests
import os
from dotenv import load_dotenv
import time

load_dotenv()


class DailyGrind:

    def __init__(self, notion_headers):

        self.notion_headers = notion_headers
        self._db_id = os.getenv("DAILY_GRIND_ID")
        self.db_url = f"https://api.notion.com/v1/databases/{self._db_id}"
        self.source_id = self.get_source_id()
        self.query_url = f"https://api.notion.com/v1/data_sources/{self.source_id}"

    def get_source_id(self) -> str | None:

        response = requests.get(url=self.db_url, headers=self.notion_headers)
        time.sleep(0.3)

        data = response.json()
        data_sources = data.get("data_sources", [])

        source_id = data_sources[0].get("id")
        if not source_id:
            print("--Source ID not found--")
            return None

        return source_id

    def get_data(self) -> dict | None:

        response = requests.post(url=f"{self.query_url}/query", headers=self.notion_headers)
        time.sleep(0.3)

        data = response.json()
        if not data:
            print("--No DB data found--")
            return None

        return data

    def get_page_ids(self, db_data):

        data = db_data
        pages = data["results"]

        if data:
            page_ids = {}
            for page in pages:
                page_title = page["properties"]["Day"]["title"][0]["plain_text"]
                page_id = page["id"]

                page_ids[page_title] = page_id

            return page_ids

        else:
            print("--No DB data found--")
            return None

    def edit_page(self, todays_page_id, yesterdays_page_id):

        todays_json = {"properties": {"Select": {"select": {"name": "Present"}}}}

        yesterdays_json = {"properties": {"Select": {"select": {"name": "Non Present"}}}}

        todays_page_url = f"https://api.notion.com/v1/pages/{todays_page_id}"
        yesterdays_page_url = f"https://api.notion.com/v1/pages/{yesterdays_page_id}"

        response = requests.patch(url=todays_page_url, json=todays_json, headers=self.notion_headers)
        print(response)
        time.sleep(0.3)

        response = requests.patch(url=yesterdays_page_url, json=yesterdays_json, headers=self.notion_headers)
        print(response)
        time.sleep(0.3)
