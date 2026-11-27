"""The registry is the description of the config surface, so it must stay
complete: every key the code reads has to be described, and every described key
has to be real. These tests are what stops the two from drifting apart.
"""

import json
import re
from pathlib import Path

import pytest

import registry
import texts
from registry import BY_KEY, FIELDS, LIST_KEYS, Field, Group, Kind

SOURCE_FILES = sorted(Path(".").glob("*.py"))
CALL_PATTERN = re.compile(r"\b(?:get_text|get_list|exact_match)\(\s*['\"]([A-Z0-9_]+)['\"]")


def keys_used_in_code() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for path in SOURCE_FILES:
        for key in CALL_PATTERN.findall(path.read_text(encoding="UTF-8")):
            found.setdefault(key, set()).add(path.name)
    import keyboards

    for key in keyboards.MENU_BUTTON_KEYS:
        found.setdefault(key, set()).add("keyboards.py:MENU_BUTTON_KEYS")
    return found


class TestCompleteness:
    def test_the_scan_finds_keys_at_all(self):
        """Guards the regex: a silent zero-match would make this suite vacuous."""
        assert len(keys_used_in_code()) > 30

    def test_every_key_used_in_code_is_described(self):
        missing = {k: sorted(v) for k, v in keys_used_in_code().items() if k not in BY_KEY}
        assert not missing, (
            "code reads config keys the registry does not describe: "
            + json.dumps(missing, indent=2, ensure_ascii=False)
        )

    def test_no_live_field_is_unused_by_the_code(self):
        """A field nobody reads should be marked deprecated, not left looking live."""
        used = set(keys_used_in_code())
        orphans = [f.key for f in FIELDS if not f.deprecated and f.key not in used]
        assert not orphans, f"described but never read; mark deprecated: {orphans}"

    def test_fallback_keys_are_described(self):
        for key in texts.FALLBACKS:
            assert key in BY_KEY, f"{key} has a fallback but no registry entry"


class TestIntegrity:
    def test_keys_are_unique(self):
        keys = [f.key for f in FIELDS]
        assert len(keys) == len(set(keys))

    def test_every_field_has_ukrainian_help(self):
        for f in FIELDS:
            assert f.label_uk.strip(), f"{f.key} has no label"
            assert f.help_uk.strip(), f"{f.key} has no help text"

    def test_list_keys_agree_with_kind(self):
        assert {f.key for f in FIELDS if f.kind is Kind.LIST} == LIST_KEYS

    def test_only_templates_declare_placeholders(self):
        for f in FIELDS:
            if f.placeholders:
                assert f.kind is Kind.TEMPLATE, f"{f.key} declares placeholders but is {f.kind}"

    def test_every_template_declares_its_placeholders(self):
        for f in FIELDS:
            if f.kind is Kind.TEMPLATE:
                assert f.placeholders, f"{f.key} is a template but declares no placeholders"

    def test_every_group_has_a_label_and_help(self):
        for group in Group:
            assert registry.GROUP_LABELS_UK.get(group)
            assert registry.GROUP_HELP_UK.get(group)

    def test_max_lengths_are_within_telegram_limits(self):
        for f in FIELDS:
            assert 0 < f.max_length <= registry.TELEGRAM_MESSAGE_LIMIT

    def test_button_and_answer_labels_are_short(self):
        for f in FIELDS:
            if f.kind in (Kind.BUTTON, Kind.ANSWER):
                assert f.max_length <= registry.BUTTON_LABEL_LIMIT, f.key


class TestGrouping:
    def test_groups_cover_every_live_field(self):
        grouped = {f.key for _, fields in registry.groups() for f in fields}
        live = {f.key for f in FIELDS if not f.deprecated}
        assert grouped == live

    def test_deprecated_fields_are_excluded_from_groups(self):
        grouped = {f.key for _, fields in registry.groups() for f in fields}
        for f in registry.deprecated_fields():
            assert f.key not in grouped

    def test_deprecated_fields_are_still_retrievable(self):
        """Their values must not be lost just because the code stopped reading them."""
        for f in registry.deprecated_fields():
            assert registry.get(f.key) is f

    def test_groups_are_in_declared_order(self):
        order = [g for g, _ in registry.groups()]
        assert order == [g for g in Group if g in order]


@pytest.fixture(scope="module")
def mirror():
    path = Path(texts.TEXTS_PATH)
    if not path.exists():
        pytest.skip(f"{path} is generated from the spreadsheet and is absent here")
    return json.loads(path.read_text(encoding="UTF-8"))


class TestAgainstTheLiveSpreadsheetMirror:
    """Cross-checks against the real exported texts, when it is present."""

    def test_every_spreadsheet_key_is_described(self, mirror):
        undescribed = sorted(set(mirror) - set(BY_KEY))
        assert not undescribed, (
            f"the spreadsheet holds keys the registry does not describe: {undescribed}"
        )

    def test_list_fields_really_look_like_lists(self, mirror):
        for key in sorted(LIST_KEYS):
            if key in mirror:
                assert registry.LEGACY_LIST_SEPARATOR in mirror[key], (
                    f"{key} is declared a list but its cell has no separator"
                )

    def test_declared_placeholders_are_present_in_the_live_values(self, mirror):
        for f in FIELDS:
            if f.key in mirror:
                for placeholder in f.placeholders:
                    assert placeholder in mirror[f.key], (
                        f"{f.key} must contain {placeholder}; editing it away breaks the handler"
                    )

    def test_html_fields_are_the_ones_carrying_markup(self, mirror):
        tag = re.compile(r"</?(a|b|i|u|s|code|pre|strong|em)\b")
        for key, value in mirror.items():
            if tag.search(value) and key in BY_KEY:
                assert BY_KEY[key].kind is Kind.HTML, (
                    f"{key} contains HTML markup but is declared {BY_KEY[key].kind.value}; "
                    f"it would be sent unparsed or rejected by Telegram"
                )

    def test_live_values_fit_their_declared_limits(self, mirror):
        for key, value in mirror.items():
            f = BY_KEY.get(key)
            if f and not f.is_list:
                assert len(value) <= f.max_length, (
                    f"{key} is {len(value)} chars, limit {f.max_length}"
                )


def test_field_helpers():
    f = Field("X", Kind.LIST, Group.LISTS, "label", "help")
    assert f.is_list and not f.multiline
    assert Field("Y", Kind.HTML, Group.MENU, "l", "h").multiline
    assert not Field("Z", Kind.BUTTON, Group.MENU, "l", "h").multiline
