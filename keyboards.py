"""Telegram keyboard construction.

Labels come from the spreadsheet, so anything derived from them is treated as
untrusted: option lists may contain blanks and labels may contain regex
metacharacters.
"""

import re
from collections.abc import Sequence

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from texts import get_text

MENU_BUTTON_KEYS = (
    "REGISTRATION_BUTTON",
    "LOCATION_BUTTON",
    "SCHEDULE_BUTTON",
    "INTERVIEW_BUTTON",
    "TUTOR_TIME_BUTTON",
    "ABOUT_US_BUTTON",
    "GOT_QUESTIONS_BUTTON",
)


def chunk(items: Sequence[str], columns: int = 1) -> list[list[str]]:
    """Split ``items`` into rows of at most ``columns``.

    The previous implementation appended the remainder row unconditionally, so
    an evenly divisible list always ended with an empty row -- ``(['a','b'], 2)``
    returned ``[['a','b'], []]``.
    """
    if columns < 1:
        raise ValueError("columns must be at least 1")
    return [list(items[i : i + columns]) for i in range(0, len(items), columns)]


def reply_keyboard(labels: Sequence[str], columns: int = 1, **markup_kwargs) -> ReplyKeyboardMarkup:
    rows = [[KeyboardButton(label) for label in row] for row in chunk(labels, columns)]
    return ReplyKeyboardMarkup(rows, **markup_kwargs)


def inline_keyboard(
    labels: Sequence[str], callbacks: Sequence[object], columns: int = 1
) -> InlineKeyboardMarkup:
    if len(labels) != len(callbacks):
        raise ValueError(f"got {len(labels)} labels but {len(callbacks)} callbacks")
    # strict: the lengths are checked above, so a mismatch is a logic error
    # rather than something to silently truncate.
    pairs = list(zip(labels, [str(c) for c in callbacks], strict=True))
    rows = [
        [InlineKeyboardButton(label, callback_data=data) for label, data in row]
        for row in chunk(pairs, columns)
    ]
    return InlineKeyboardMarkup(rows)


def menu_markup() -> ReplyKeyboardMarkup:
    return reply_keyboard(
        [get_text(key) for key in MENU_BUTTON_KEYS], columns=2, resize_keyboard=True
    )


def exact_match(key: str) -> str:
    """Anchored regex matching a button label literally.

    Labels are edited by non-technical people in a spreadsheet; an unescaped
    ``(`` or ``?`` in one would either break handler matching or raise at
    startup, because these go straight into ``filters.Regex``.
    """
    return f"^{re.escape(get_text(key))}$"
