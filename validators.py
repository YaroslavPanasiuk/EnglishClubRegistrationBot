"""Normalisation of answers typed by users.

Registration used to accept a phone number only if it was exactly twelve
digits, and a failure just silently re-asked the question with no explanation.
People reasonably type ``+380...``, ``0 68 408 71 48`` or ``(068) 408-71-48``,
all of which were rejected without a word.
"""

import re
from typing import Optional

#: Ukrainian country code, stored without a leading "+" to match the sheet.
COUNTRY_CODE = "380"
NATIONAL_NUMBER_LENGTH = 9  # digits after the country code


def normalize_phone(raw: str) -> Optional[str]:
    """Return a ``380XXXXXXXXX`` phone number, or None if it cannot be read.

    Accepts the forms people actually type: an international prefix (``+380``,
    ``00380``), a national trunk prefix (``068...``), or a bare subscriber
    number, with any spacing or punctuation.
    """
    if not raw:
        return None

    digits = re.sub(r"\D", "", str(raw))
    if not digits:
        return None

    if digits.startswith("00" + COUNTRY_CODE):
        digits = digits[2:]
    if digits.startswith(COUNTRY_CODE):
        national = digits[len(COUNTRY_CODE):]
    elif digits.startswith("0"):
        national = digits[1:]
    else:
        national = digits

    if len(national) != NATIONAL_NUMBER_LENGTH:
        return None
    return COUNTRY_CODE + national


def normalize_name(raw: str) -> Optional[str]:
    """Return a tidied "first last" name, or None if it is not two words.

    The original check tested that the second word contained a word character,
    which accepted "Ivan 1" and rejected nothing else useful.
    """
    if not raw:
        return None
    parts = [part for part in str(raw).split() if part]
    if len(parts) < 2:
        return None
    if not all(re.search(r"[^\W\d_]", part) for part in parts[:2]):
        return None
    return " ".join(parts)
