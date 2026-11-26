import pytest

from sheets import SheetRange, _quote_sheet


class TestParse:
    def test_parses_a_bounded_range(self):
        parsed = SheetRange.parse("Реєстрація!A1:M1000")
        assert parsed.sheet == "Реєстрація"
        assert (parsed.start_col, parsed.start_row) == ("A", 1)
        assert (parsed.end_col, parsed.end_row) == ("M", 1000)

    def test_parses_a_sheet_name_with_spaces(self):
        assert SheetRange.parse("Users to spam!A1:B1000").sheet == "Users to spam"

    def test_parses_an_already_quoted_sheet_name(self):
        assert SheetRange.parse("'Users to spam'!A1:B1000").sheet == "Users to spam"

    def test_parses_an_open_ended_range(self):
        parsed = SheetRange.parse("Sheet1!A2:M")
        assert parsed.end_row is None
        assert parsed.start_row == 2

    @pytest.mark.parametrize(
        "bad",
        [
            "A1:M1000",      # the add_student bug: no sheet, so it hit the first tab
            "Registration",  # no cell range
            "",
            None,
            "Registration!",
        ],
    )
    def test_rejects_ranges_that_are_not_sheet_qualified(self, bad):
        with pytest.raises(ValueError, match="sheet-qualified"):
            SheetRange.parse(bad)

    def test_tolerates_surrounding_whitespace(self):
        assert SheetRange.parse("  Sheet1!A1:B2  ").sheet == "Sheet1"


class TestQuoting:
    @pytest.mark.parametrize("name", ["Sheet1", "Reserve", "my_tab", "A1"])
    def test_plain_names_are_left_alone(self, name):
        assert _quote_sheet(name) == name

    @pytest.mark.parametrize("name", ["Users to spam", "Реєстрація", "Репліки", "a-b"])
    def test_names_needing_quotes_get_them(self, name):
        assert _quote_sheet(name) == f"'{name}'"

    def test_an_apostrophe_is_doubled(self):
        assert _quote_sheet("Ivan's tab") == "'Ivan''s tab'"


class TestRebased:
    def test_keeps_the_columns_and_the_end_row(self):
        parsed = SheetRange.parse("Реєстрація!A1:M1000")
        assert parsed.rebased(5) == "'Реєстрація'!A5:M1000"

    def test_quotes_a_spaced_sheet_name(self):
        parsed = SheetRange.parse("Users to spam!A1:B1000")
        assert parsed.rebased(10) == "'Users to spam'!A10:B1000"

    def test_open_ended_range_stays_open_ended(self):
        assert SheetRange.parse("Sheet1!A1:M").rebased(3) == "Sheet1!A3:M"

    def test_round_trips_through_str(self):
        for text in ["Sheet1!A1:M1000", "Users to spam!A1:B1000"]:
            parsed = SheetRange.parse(text)
            assert SheetRange.parse(str(parsed)).sheet == parsed.sheet
