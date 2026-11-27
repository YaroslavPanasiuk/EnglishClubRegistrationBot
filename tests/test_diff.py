"""The line diff shown on the review step."""

from webapp.diff import CONTEXT_LINES, is_single_line, rows

TEN = "\n".join(f"рядок {i}" for i in range(1, 11))


def kinds(result):
    return [row.kind for row in result]


def texts_of(result, kind):
    return [row.text for row in result if row.kind == kind]


class TestWhatIsShown:
    def test_a_changed_line_appears_as_a_removal_and_an_addition(self):
        result = rows("один\nдва", "один\nДВА")
        assert texts_of(result, "removed") == ["два"]
        assert texts_of(result, "added") == ["ДВА"]

    def test_an_appended_line_keeps_the_line_above_it(self):
        result = rows("один\nдва", "один\nдва\nтри")
        assert kinds(result) == ["same", "same", "added"]

    def test_a_prepended_line_keeps_the_line_below_it(self):
        result = rows("два\nтри", "один\nдва\nтри")
        assert kinds(result) == ["added", "same", "same"]

    def test_a_deleted_line_is_marked_removed(self):
        result = rows("один\nдва\nтри", "один\nтри")
        assert texts_of(result, "removed") == ["два"]
        assert texts_of(result, "added") == []

    def test_a_blank_line_added_is_visible_as_a_change(self):
        """Paragraph spacing is a real edit in a Telegram message."""
        result = rows("один\nдва", "один\n\nдва")
        assert "added" in kinds(result)


class TestCollapsing:
    def test_untouched_lines_far_from_the_change_are_collapsed(self):
        result = rows(TEN, TEN.replace("рядок 5", "ЗМІНЕНО"))
        assert "рядок 1" not in texts_of(result, "same")
        assert "рядок 4" in texts_of(result, "same")

    def test_the_collapsed_row_says_how_many_lines_it_hides(self):
        result = rows(TEN, TEN.replace("рядок 5", "ЗМІНЕНО"))
        hidden = [row.count for row in result if row.kind == "skipped"]
        assert hidden == [2, 3]
        assert sum(hidden) + len(texts_of(result, "same")) == 9

    def test_context_either_side_is_kept(self):
        result = rows(TEN, TEN.replace("рядок 5", "ЗМІНЕНО"))
        above = texts_of(result, "same")[:CONTEXT_LINES]
        assert above == ["рядок 3", "рядок 4"]

    def test_a_short_value_is_not_collapsed_at_all(self):
        result = rows("один\nдва\nтри", "один\nДВА\nтри")
        assert "skipped" not in kinds(result)


class TestEdges:
    def test_two_unrelated_values_are_a_full_replacement(self):
        result = rows("старий текст", "новий текст")
        assert kinds(result) == ["removed", "added"]

    def test_an_empty_old_value_is_all_additions(self):
        result = rows("", "один\nдва")
        assert texts_of(result, "added") == ["один", "два"]

    def test_no_line_content_is_lost(self):
        """Every line of the new value appears, as added or as context."""
        new = TEN.replace("рядок 5", "ЗМІНЕНО").replace("рядок 9", "ТЕЖ")
        result = rows(TEN, new)
        shown = set(texts_of(result, "added")) | set(texts_of(result, "same"))
        hidden = sum(row.count for row in result if row.kind == "skipped")
        assert len(shown) + hidden == len(new.split("\n"))

    def test_windows_line_endings_do_not_read_as_changes(self):
        assert rows("один\r\nдва", "один\ndва".replace("dва", "два")) == rows(
            "один\nдва", "один\nдва"
        )


class TestSingleLine:
    def test_two_one_line_values_need_no_diff(self):
        assert is_single_line("Розклад", "Графік") is True

    def test_a_multi_line_value_does(self):
        assert is_single_line("один\nдва", "один") is False
        assert is_single_line("один", "один\nдва") is False
