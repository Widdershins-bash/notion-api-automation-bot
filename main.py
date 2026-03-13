import requests
import os
from dotenv import load_dotenv
from datetime import datetime, timedelta
from daily_grind import DailyGrind


load_dotenv()

INTEGRATION_AUTOMATION_KEY = os.getenv("INTEGRATION_AUTOMATION_KEY")
NOTION_HEADERS = {
    "Authorization": f"Bearer {INTEGRATION_AUTOMATION_KEY}",
    "Notion-Version": "2025-09-03",
}

# --------------------- Daily Grind Automation ---------------------------
daily_grind = DailyGrind(NOTION_HEADERS)

daily_grind_data = daily_grind.get_data()
# print(daily_grind_data)
daily_grind_page_ids = daily_grind.get_page_ids(db_data=daily_grind_data)
# print(daily_grind_page_ids)

TODAY_WEEKDAY = datetime.today().strftime("%A")
YESTERDAY_WEEKDAY = (datetime.today() - timedelta(1)).strftime("%A")

todays_page_id = daily_grind_page_ids[TODAY_WEEKDAY]  # type: ignore
yesterdays_page_id = daily_grind_page_ids[YESTERDAY_WEEKDAY]  # type: ignore

print(todays_page_id)

daily_grind.edit_page(todays_page_id=todays_page_id, yesterdays_page_id=yesterdays_page_id)
