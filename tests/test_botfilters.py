"""The filters that replaced the compiled regexes.

The regexes were built while handlers were being registered, so a label edit
needed a bot restart to take effect, and a label with regex metacharacters went
straight into a pattern. These resolve per message instead.
"""

import pytest

import texts
from botfilters import TextEquals, TextInList


@pytest.fixture(autouse=True)
def stubbed_texts(monkeypatch, tmp_path):
    """Serve texts from an in-memory dict, with no database behind it."""
    import configstore

    store: dict[str, str] = {}
    monkeypatch.setattr(configstore, "DB_PATH", tmp_path / "absent.sqlite3")
    monkeypatch.setattr(texts, "_texts", store)
    monkeypatch.setattr(texts, "_options", {})
    monkeypatch.setattr(texts, "_loaded", True)
    monkeypatch.setattr(texts, "_version", None)
    return store


class FakeMessage:
    def __init__(self, text):
        self.text = text


class TestTextEquals:
    def test_matches_the_current_label(self, stubbed_texts):
        stubbed_texts["LOCATION_BUTTON"] = "Локація 🧭"
        assert TextEquals("LOCATION_BUTTON").filter(FakeMessage("Локація 🧭"))

    def test_rejects_anything_else(self, stubbed_texts):
        stubbed_texts["LOCATION_BUTTON"] = "Локація 🧭"
        assert not TextEquals("LOCATION_BUTTON").filter(FakeMessage("Локація"))
        assert not TextEquals("LOCATION_BUTTON").filter(FakeMessage("щось інше"))

    def test_requires_an_exact_match_not_a_substring(self, stubbed_texts):
        stubbed_texts["B"] = "Локація"
        assert not TextEquals("B").filter(FakeMessage("Локація поруч"))
        assert not TextEquals("B").filter(FakeMessage("а ось Локація"))

    def test_a_non_text_message_never_matches(self, stubbed_texts):
        stubbed_texts["B"] = "Локація"
        assert not TextEquals("B").filter(FakeMessage(None))

    def test_an_edited_label_takes_effect_without_rebuilding_the_filter(self, stubbed_texts):
        """The whole point: this is what removes the restart requirement."""
        stubbed_texts["B"] = "старий підпис"
        handler_filter = TextEquals("B")
        assert handler_filter.filter(FakeMessage("старий підпис"))

        stubbed_texts["B"] = "новий підпис"
        assert handler_filter.filter(FakeMessage("новий підпис"))
        assert not handler_filter.filter(FakeMessage("старий підпис"))

    @pytest.mark.parametrize(
        "label",
        ["Запис (новий)?", "Хто ми [про нас]", "a|b", "вартість $5", "100% готово", "a.b*c+"],
    )
    def test_regex_metacharacters_are_matched_literally(self, stubbed_texts, label):
        """These either broke matching or raised at startup as a regex."""
        stubbed_texts["B"] = label
        assert TextEquals("B").filter(FakeMessage(label))

    def test_a_metacharacter_label_does_not_match_its_regex_meaning(self, stubbed_texts):
        stubbed_texts["B"] = "a.c"
        assert TextEquals("B").filter(FakeMessage("a.c"))
        assert not TextEquals("B").filter(FakeMessage("abc"))

    def test_a_missing_key_matches_only_its_placeholder(self, stubbed_texts):
        """get_text returns "[KEY]", so nothing a user plausibly types matches."""
        handler_filter = TextEquals("NOPE")
        assert not handler_filter.filter(FakeMessage("будь-що"))
        assert handler_filter.filter(FakeMessage("[NOPE]"))

    def test_the_filter_has_a_readable_name(self, stubbed_texts):
        assert "LOCATION_BUTTON" in TextEquals("LOCATION_BUTTON").name


class TestTextInList:
    def test_matches_any_current_option(self, stubbed_texts):
        stubbed_texts["ATTITUDES"] = "Позитивно; Негативно; Нейтрально"
        in_list = TextInList("ATTITUDES")
        assert in_list.filter(FakeMessage("Позитивно"))
        assert in_list.filter(FakeMessage("Нейтрально"))

    def test_rejects_a_value_not_in_the_list(self, stubbed_texts):
        stubbed_texts["ATTITUDES"] = "Позитивно; Негативно"
        assert not TextInList("ATTITUDES").filter(FakeMessage("Нейтрально"))

    def test_a_non_text_message_never_matches(self, stubbed_texts):
        stubbed_texts["ATTITUDES"] = "Позитивно"
        assert not TextInList("ATTITUDES").filter(FakeMessage(None))

    def test_an_added_option_takes_effect_immediately(self, stubbed_texts):
        stubbed_texts["ATTITUDES"] = "Позитивно"
        in_list = TextInList("ATTITUDES")
        assert not in_list.filter(FakeMessage("Нейтрально"))

        stubbed_texts["ATTITUDES"] = "Позитивно; Нейтрально"
        assert in_list.filter(FakeMessage("Нейтрально"))

    def test_reads_real_option_rows_when_present(self, stubbed_texts, monkeypatch):
        monkeypatch.setattr(texts, "_options", {"ATTITUDES": [("a1", "Позитивно")]})
        assert TextInList("ATTITUDES").filter(FakeMessage("Позитивно"))
