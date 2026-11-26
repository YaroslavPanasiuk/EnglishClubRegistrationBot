"""Configuration loaded from the environment (see .env.example).

Secrets live in .env and, for the Google service account, in the JSON file that
SERVICE_ACCOUNT_FILE points at. A multi-line JSON blob cannot be an env var --
python-dotenv reads it as the single character "{" -- so the key is always a
separate file.
"""

import logging
import os
import re
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()


def _env(name, default=None):
    """Read an environment variable, stripping surrounding quotes.

    python-dotenv strips quotes from a .env value; `docker run --env-file` does
    not. So ADMIN_IDS="111 222" reached the container with literal quote
    characters attached, every id failed to parse, and the bot ended up with no
    admins at all -- silently, because the parser skips what it cannot read.
    """
    value = os.getenv(name)
    if value is None:
        return default
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    return value

# Google Sheets
SCOPES = _env("SCOPES")
SAMPLE_SPREADSHEET_ID = _env("SAMPLE_SPREADSHEET_ID")
SERVICE_ACCOUNT_FILE = _env("SERVICE_ACCOUNT_FILE", "./service-account.json")
#: Base64-encoded service-account key. Takes precedence over the file, and is
#: what containers and managed hosts should use -- see sheets._credentials.
SERVICE_ACCOUNT_JSON_B64 = os.getenv("SERVICE_ACCOUNT_JSON_B64")

# Named ranges within the spreadsheet
REGISTRATION_RANGE_NAME = _env("REGISTRATION_RANGE_NAME")
RESERVE_RANGE_NAME = _env("RESERVE_RANGE_NAME")
TEXTS_RANGE_NAME = _env("TEXTS_RANGE_NAME")
SPAM_RANGE_NAME = _env("SPAM_RANGE_NAME")

# Telegram
BOT_TOKEN = _env("BOT_TOKEN")
SUPER_ADMIN_ID = _env("SUPER_ADMIN_ID")
ADMIN_IDS = _env("ADMIN_IDS", "")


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

#: Timezone the daily jobs are scheduled in. "Europe/Kiev" is a deprecated alias.
TIMEZONE = _env("TIMEZONE", "Europe/Kyiv")

REQUIRED = (
    "BOT_TOKEN",
    "SAMPLE_SPREADSHEET_ID",
    "SCOPES",
    "REGISTRATION_RANGE_NAME",
    "RESERVE_RANGE_NAME",
    "TEXTS_RANGE_NAME",
    "SPAM_RANGE_NAME",
)


class ConfigError(RuntimeError):
    """Raised when the environment is not usable."""


def validate():
    """Check the environment up front and report everything wrong at once.

    Unset variables used to propagate as None into API calls and surface much
    later as a confusing Sheets or Telegram error.
    """
    problems = []

    missing = [name for name in REQUIRED if not globals().get(name)]
    if missing:
        problems.append("missing or empty: " + ", ".join(missing))

    for name in ("REGISTRATION_RANGE_NAME", "RESERVE_RANGE_NAME",
                 "TEXTS_RANGE_NAME", "SPAM_RANGE_NAME"):
        value = globals().get(name)
        if value and "!" not in value:
            problems.append(
                f"{name}={value!r} is not sheet-qualified; it must look like "
                f"'Registration!A1:M1000' or it resolves against the first tab"
            )

    if not SERVICE_ACCOUNT_JSON_B64 and not os.path.exists(SERVICE_ACCOUNT_FILE):
        problems.append(
            f"no service account key: SERVICE_ACCOUNT_JSON_B64 is unset and "
            f"SERVICE_ACCOUNT_FILE={SERVICE_ACCOUNT_FILE!r} does not exist. "
            f"Provide the key as a file, or base64-encoded in "
            f"SERVICE_ACCOUNT_JSON_B64. Never paste raw multi-line JSON into "
            f".env -- python-dotenv reads it as the single character '{{'."
        )

    try:
        ZoneInfo(TIMEZONE)
    except Exception as exc:
        problems.append(f"TIMEZONE={TIMEZONE!r} is not a known timezone ({exc})")

    if problems:
        raise ConfigError(
            "configuration is not usable:\n  - " + "\n  - ".join(problems)
        )

    if not ADMIN_CHAT_IDS:
        logging.getLogger(__name__).warning(
            "no admins configured; admin commands will be refused for everyone"
        )
