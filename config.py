"""Configuration loaded from the environment (see .env.example).

Secrets live in .env and, for the Google service account, in the JSON file that
SERVICE_ACCOUNT_FILE points at. A multi-line JSON blob cannot be an env var --
python-dotenv reads it as the single character "{" -- so the key is always a
separate file.
"""

import os

from dotenv import load_dotenv

load_dotenv()

# Google Sheets
SCOPES = os.getenv("SCOPES")
SAMPLE_SPREADSHEET_ID = os.getenv("SAMPLE_SPREADSHEET_ID")
SERVICE_ACCOUNT_FILE = os.getenv("SERVICE_ACCOUNT_FILE", "./service-account.json")

# Named ranges within the spreadsheet
REGISTRATION_RANGE_NAME = os.getenv("REGISTRATION_RANGE_NAME")
RESERVE_RANGE_NAME = os.getenv("RESERVE_RANGE_NAME")
TEXTS_RANGE_NAME = os.getenv("TEXTS_RANGE_NAME")
SPAM_RANGE_NAME = os.getenv("SPAM_RANGE_NAME")

# Telegram
BOT_TOKEN = os.getenv("BOT_TOKEN")
SUPER_ADMIN_ID = os.getenv("SUPER_ADMIN_ID")
ADMIN_IDS = os.getenv("ADMIN_IDS", "")
