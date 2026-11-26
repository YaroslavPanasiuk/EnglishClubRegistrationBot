"""Guards against the silent `[SOME_KEY]` placeholders users would otherwise see.

Every text key referenced in code must exist in the texts mirror. The mirror is
generated from the spreadsheet and is not committed, so these tests skip when it
is absent rather than failing a fresh checkout or CI run.
"""

import json
import re
from pathlib import Path

import pytest

import keyboards
import texts

SOURCE_FILES = sorted(Path(".").glob("*.py"))
CALL_PATTERN = re.compile(r"\b(?:get_text|get_list|exact_match)\(\s*['\"]([A-Z0-9_]+)['\"]")


def referenced_keys() -> dict[str, set[str]]:
    """Map each text key to the source files that reference it by literal."""
    found: dict[str, set[str]] = {}
    for path in SOURCE_FILES:
        source = path.read_text(encoding="UTF-8")
        for key in CALL_PATTERN.findall(source):
            found.setdefault(key, set()).add(path.name)
    for key in keyboards.MENU_BUTTON_KEYS:
        found.setdefault(key, set()).add("keyboards.py:MENU_BUTTON_KEYS")
    return found


@pytest.fixture(scope="module")
def mirror() -> dict[str, str]:
    path = Path(texts.TEXTS_PATH)
    if not path.exists():
        pytest.skip(f"{path} is generated from the spreadsheet and is absent here")
    return json.loads(path.read_text(encoding="UTF-8"))


def test_the_scan_finds_keys_at_all():
    """Protects the regex itself: a silent zero-match would make this suite vacuous."""
    keys = referenced_keys()
    assert len(keys) > 30, f"only found {len(keys)} keys; the scan pattern is probably broken"
    assert "MENU" in keys


def test_every_referenced_key_resolves(mirror):
    """Each key must come from the spreadsheet or from a curated fallback."""
    missing = {
        key: sorted(files)
        for key, files in referenced_keys().items()
        if key not in mirror and key not in texts.FALLBACKS
    }
    assert not missing, "text keys with no spreadsheet row and no fallback: " + json.dumps(
        missing, indent=2, ensure_ascii=False
    )


def test_fallbacks_are_reported_so_they_get_added_to_the_sheet(mirror):
    """Not a failure -- a visible reminder that the spreadsheet is behind."""
    pending = sorted(key for key in texts.FALLBACKS if key not in mirror)
    if pending:
        pytest.skip(f"these keys still need a spreadsheet row: {pending}")


def test_no_fallback_shadows_the_spreadsheet(mirror):
    """A fallback must never win over a row someone edited in the sheet."""
    texts.reload()
    for key in texts.FALLBACKS:
        if key in mirror:
            assert texts.get_text(key) == mirror[key]


def test_menu_buttons_are_all_defined(mirror):
    missing = [key for key in keyboards.MENU_BUTTON_KEYS if key not in mirror]
    assert not missing, f"menu buttons would render as placeholders: {missing}"


@pytest.mark.parametrize(
    "key",
    ["UNIVERSITIES", "COURSES", "ENGLISH_LEVELS", "ADVERTISEMENTS", "ATTITUDES", "OUR_EVENTS"],
)
def test_option_lists_are_non_empty(mirror, key):
    """A blank option cell renders a keyboard with no buttons to press."""
    if key not in mirror:
        pytest.skip(f"{key} not in the mirror")
    texts.reload()
    assert texts.get_list(key), f"{key} produced no options"


def test_gendered_text_pairs_are_both_present(mirror):
    """get_*_text() picks a _MALE or _FEMALE variant; a missing one is a dead end."""
    stems = {
        key.rsplit("_", 1)[0]
        for key in mirror
        if key.endswith("_MALE") or key.endswith("_FEMALE")
    }
    incomplete = [
        stem for stem in sorted(stems)
        if f"{stem}_MALE" not in mirror or f"{stem}_FEMALE" not in mirror
    ]
    assert not incomplete, f"gendered text keys missing a counterpart: {incomplete}"
