"""Configuration loaded from the environment (see .env.example).

Secrets live in .env and, for the Google service account, in the JSON file that
SERVICE_ACCOUNT_FILE points at. A multi-line JSON blob cannot be an env var --
python-dotenv reads it as the single character "{" -- so the key is always a
separate file.
"""

import logging
import os
import re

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


def _parse_chat_ids(raw):
    """Parse chat ids separated by spaces, commas, semicolons or newlines.

    ``int(value)`` on a raw split used to raise ValueError inside the handler --
    taking down whichever command was running -- if ADMIN_IDS was empty, had a
    trailing separator, or used commas.
    """
    ids = set()
    for token in re.split(r"[\s,;]+", (raw or "").strip()):
        if not token:
            continue
        try:
            ids.add(int(token))
        except ValueError:
            logging.getLogger(__name__).warning("ignoring non-numeric admin id %r", token)
    return ids


SUPER_ADMIN_CHAT_ID = next(iter(_parse_chat_ids(SUPER_ADMIN_ID)), None)

#: The super admin is always an admin; forgetting to list them twice was easy.
ADMIN_CHAT_IDS = frozenset(
    _parse_chat_ids(ADMIN_IDS) | ({SUPER_ADMIN_CHAT_ID} if SUPER_ADMIN_CHAT_ID else set())
)
