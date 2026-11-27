"""Shared helpers for the test suite.

The config-key scanner lives here because two suites need it, and because it has
to be updated in exactly one place whenever a new way of reading a key is
introduced -- a stale pattern would silently stop detecting call sites and make
the completeness checks pass for the wrong reason.
"""

import re
from pathlib import Path

#: Every function that resolves a config key from a literal.
KEY_READERS = ("get_text", "get_list", "get_options", "TextEquals", "TextInList")

CALL_PATTERN = re.compile(
    r"\b(?:" + "|".join(KEY_READERS) + r")\(\s*['\"]([A-Z0-9_]+)['\"]"
)

SOURCE_FILES = sorted(Path(".").glob("*.py"))


def keys_used_in_code() -> dict[str, set[str]]:
    """Map each config key read by the code to the files that read it."""
    found: dict[str, set[str]] = {}
    for path in SOURCE_FILES:
        for key in CALL_PATTERN.findall(path.read_text(encoding="UTF-8")):
            found.setdefault(key, set()).add(path.name)

    # Keys read through a module-level tuple rather than a literal call.
    import keyboards
    import main

    for key in keyboards.MENU_BUTTON_KEYS:
        found.setdefault(key, set()).add("keyboards.py:MENU_BUTTON_KEYS")
    for key, _handler in main.MENU_HANDLERS:
        found.setdefault(key, set()).add("main.py:MENU_HANDLERS")
    return found
