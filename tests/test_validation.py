"""The rules that stop a save.

Each case here corresponds to a way the bot breaks in front of a student, so
the test names describe the consequence rather than the rule.
"""

import pytest

from registry import BUTTON_LABEL_LIMIT, BY_KEY, Kind
from webapp.validation import (
    blocking,
    check_options,
    check_value,
    parse_options,
    placeholders_in,
)

TEMPLATE = BY_KEY["MESSAGE_TO_SPAM"]      # requires {0} and {1}
HTML = BY_KEY["INTRODUCTION"]
BUTTON = BY_KEY["REGISTRATION_BUTTON"]
TEXT = BY_KEY["ASK_NAME"]
LIST = BY_KEY["COURSES"]


def messages(problems):
    return " ".join(p.message for p in problems)


class TestPlaceholders:
    def test_a_template_with_both_placeholders_is_accepted(self):
        assert check_value(TEMPLATE, "Надсилаю {0} людям: {1}") == []

    def test_a_missing_placeholder_blocks_the_save(self):
        problems = check_value(TEMPLATE, "Надсилаю {0} людям")
        assert blocking(problems)
        assert "{1}" in messages(problems)

    def test_an_extra_placeholder_blocks_the_save(self):
        """{2} raises IndexError at send time, so it cannot be let through."""
        problems = check_value(TEMPLATE, "Надсилаю {0} {1} {2}")
        assert blocking(problems)
        assert "{2}" in messages(problems)

    def test_a_named_placeholder_blocks_the_save(self):
        problems = check_value(TEMPLATE, "Привіт {name}, {0} і {1}")
        assert blocking(problems)
        assert "{name}" in messages(problems)

    def test_an_unpaired_brace_is_explained_not_crashed(self):
        problems = check_value(TEMPLATE, "зламано { {0} {1}")
        assert blocking(problems)
        assert "дужка" in messages(problems)

    def test_a_doubled_brace_is_not_mistaken_for_a_placeholder(self):
        assert placeholders_in("{{не плейсхолдер}} {0}") == ["{0}"]

    def test_a_placeholder_in_a_plain_message_blocks_the_save(self):
        """Nothing formats ASK_NAME, so {0} would reach the student verbatim."""
        problems = check_value(TEXT, "Як тебе звати, {0}?")
        assert blocking(problems)


class TestHtml:
    def test_telegrams_own_tags_pass(self):
        assert check_value(HTML, "<b>Привіт</b> <i>світ</i>") == []

    def test_a_real_link_passes(self):
        assert check_value(HTML, "<a href='https://t.me/x'>тут</a>") == []

    def test_an_unsupported_tag_blocks_the_save(self):
        problems = check_value(HTML, "<marquee>привіт</marquee>")
        assert blocking(problems)
        assert "<marquee>" in messages(problems)

    def test_a_javascript_link_blocks_the_save(self):
        problems = check_value(HTML, "<a href='javascript:x'>тут</a>")
        assert blocking(problems)

    def test_an_unclosed_tag_blocks_the_save(self):
        problems = check_value(HTML, "<b>забув закрити")
        assert blocking(problems)
        assert "</b>" in messages(problems)

    def test_markup_in_a_plain_text_field_is_only_a_warning(self):
        problems = check_value(TEXT, "<b>жирний</b> тут не спрацює")
        assert not blocking(problems)
        assert problems


class TestLimits:
    def test_an_empty_value_blocks_the_save(self):
        problems = check_value(TEXT, "   ")
        assert blocking(problems)
        assert TEXT.key in messages(problems)

    def test_a_message_over_telegrams_limit_blocks_the_save(self):
        problems = check_value(TEXT, "я" * 4097)
        assert blocking(problems)
        assert "4096" in messages(problems)

    def test_a_button_label_over_its_limit_blocks_the_save(self):
        problems = check_value(BUTTON, "я" * (BUTTON_LABEL_LIMIT + 1))
        assert blocking(problems)


class TestButtonLabels:
    def test_a_newline_in_a_label_blocks_the_save(self):
        assert blocking(check_value(BUTTON, "Зареєст\nруватись"))

    def test_surrounding_space_is_flagged_but_allowed(self):
        problems = check_value(BUTTON, " Зареєструватись ")
        assert not blocking(problems)
        assert "Пробіли" in messages(problems)

    def test_a_label_another_button_already_uses_blocks_the_save(self):
        problems = check_value(
            BUTTON, "Розклад", other_labels={"SCHEDULE_BUTTON": "Розклад"}
        )
        assert blocking(problems)

    def test_the_clash_is_named_the_way_the_page_shows_it(self):
        problems = check_value(
            BUTTON, "Розклад", other_labels={"SCHEDULE_BUTTON": "Розклад"}
        )
        assert BY_KEY["SCHEDULE_BUTTON"].label_uk in messages(problems)

    def test_its_own_current_value_is_not_a_clash(self):
        assert check_value(BUTTON, "Зареєструватись",
                           other_labels={BUTTON.key: "Зареєструватись"}) == []

    def test_a_clash_ignores_case_and_padding(self):
        assert blocking(
            check_value(BUTTON, "розклад", other_labels={"SCHEDULE_BUTTON": " Розклад "})
        )


class TestOptionLists:
    def test_one_option_per_line(self):
        assert parse_options("1\r\n2\n\n  3  \n") == ["1", "2", "3"]

    def test_a_clean_list_passes(self):
        assert check_options(LIST, ["1", "2", "Школяр"]) == []

    def test_an_empty_list_blocks_the_save(self):
        problems = check_options(LIST, [])
        assert blocking(problems)

    def test_a_duplicate_option_blocks_the_save(self):
        problems = check_options(LIST, ["1", "2", "1"])
        assert blocking(problems)
        assert "двічі" in messages(problems)

    def test_a_duplicate_differing_only_in_case_blocks_the_save(self):
        assert blocking(check_options(LIST, ["Школяр", "школяр"]))

    def test_an_over_long_option_blocks_the_save(self):
        assert blocking(check_options(LIST, ["я" * 65]))

    def test_markup_in_an_option_is_only_a_warning(self):
        problems = check_options(LIST, ["<b>перший</b>"])
        assert problems and not blocking(problems)


def test_every_live_field_can_be_validated():
    """No field kind is missing a rule path -- a new Kind shows up here."""
    for field in BY_KEY.values():
        if field.deprecated:
            continue
        if field.kind is Kind.LIST:
            check_options(field, ["варіант"])
        else:
            value = "".join(f"текст {p}" for p in field.placeholders) or "текст"
            check_value(field, value)


@pytest.mark.parametrize("value", ["{", "}", "{0", "a}b"])
def test_no_brace_input_raises(value):
    """Formatter().parse() raises on these; the error must be a message."""
    assert blocking(check_value(TEXT, value))
