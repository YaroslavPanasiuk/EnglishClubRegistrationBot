import pytest

import keyboards
import texts


@pytest.fixture(autouse=True)
def stub_texts(monkeypatch):
    monkeypatch.setattr(texts, "_texts", {}, raising=False)
    monkeypatch.setattr(texts, "_loaded", True, raising=False)
    return texts._texts


class TestChunk:
    def test_evenly_divisible_list_has_no_trailing_empty_row(self):
        """(['a','b'], 2) used to return [['a','b'], []]."""
        assert keyboards.chunk(["a", "b"], 2) == [["a", "b"]]

    def test_remainder_goes_in_a_final_row(self):
        assert keyboards.chunk(["a", "b", "c"], 2) == [["a", "b"], ["c"]]

    def test_single_column_is_one_item_per_row(self):
        assert keyboards.chunk(["a", "b"]) == [["a"], ["b"]]

    def test_empty_input_yields_no_rows(self):
        assert keyboards.chunk([], 2) == []

    @pytest.mark.parametrize("count,columns", [(n, c) for n in range(7) for c in (1, 2, 3)])
    def test_never_produces_an_empty_row(self, count, columns):
        rows = keyboards.chunk([str(i) for i in range(count)], columns)
        assert all(rows), f"empty row in {rows}"

    @pytest.mark.parametrize("count,columns", [(n, c) for n in range(7) for c in (1, 2, 3)])
    def test_preserves_every_item_in_order(self, count, columns):
        items = [str(i) for i in range(count)]
        flat = [item for row in keyboards.chunk(items, columns) for item in row]
        assert flat == items

    def test_rejects_zero_columns(self):
        with pytest.raises(ValueError):
            keyboards.chunk(["a"], 0)


class TestExactMatch:
    def test_anchors_the_label(self, stub_texts):
        stub_texts["B"] = "Меню"
        assert keyboards.exact_match("B") == "^Меню$"

    def test_escapes_regex_metacharacters(self, stub_texts):
        """Labels are edited in a spreadsheet by non-technical people."""
        import re

        stub_texts["B"] = "Запис (новий)?"
        pattern = keyboards.exact_match("B")
        assert re.match(pattern, "Запис (новий)?")
        assert not re.match(pattern, "Запис новий")

    def test_a_label_with_brackets_compiles(self, stub_texts):
        import re

        stub_texts["B"] = "Хто ми [про нас]"
        re.compile(keyboards.exact_match("B"))  # would raise before escaping


class TestMarkups:
    def test_menu_has_all_buttons_two_per_row(self, stub_texts):
        for key in keyboards.MENU_BUTTON_KEYS:
            stub_texts[key] = key
        rows = keyboards.menu_markup().keyboard
        labels = [button.text for row in rows for button in row]
        assert labels == list(keyboards.MENU_BUTTON_KEYS)
        assert all(len(row) <= 2 for row in rows)
        assert all(row for row in rows)

    def test_inline_keyboard_pairs_labels_with_callbacks(self):
        markup = keyboards.inline_keyboard(["a", "b", "c"], range(3), 2)
        flat = [b for row in markup.inline_keyboard for b in row]
        assert [(b.text, b.callback_data) for b in flat] == [("a", "0"), ("b", "1"), ("c", "2")]

    def test_inline_keyboard_rejects_mismatched_lengths(self):
        with pytest.raises(ValueError):
            keyboards.inline_keyboard(["a", "b"], [0], 2)

    def test_reply_keyboard_forwards_markup_options(self):
        markup = keyboards.reply_keyboard(["a"], 1, resize_keyboard=True, one_time_keyboard=True)
        assert markup.resize_keyboard and markup.one_time_keyboard
