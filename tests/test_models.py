import pytest

from models import FIELDS, Student, normalize_id, row_from_user_data


def _answers(**overrides):
    data = {field: f"value-{field}" for field in FIELDS}
    data["id"] = 12345
    data.update(overrides)
    return data


class TestNormalizeId:
    @pytest.mark.parametrize(
        "value,expected",
        [
            (12345, "12345"),
            ("12345", "12345"),
            ("  12345 ", "12345"),
            (12345.0, "12345"),  # pandas promotes an int column to float64 on any blank row
            (None, ""),
        ],
    )
    def test_renders_ids_the_way_the_sheet_stores_them(self, value, expected):
        assert normalize_id(value) == expected

    def test_int_and_str_ids_compare_equal(self):
        """The bug that made find_student always return None."""
        assert normalize_id(388098248) == normalize_id("388098248")


class TestStudentFromRow:
    def test_parses_a_full_row(self):
        row = [str(i) for i in range(len(FIELDS))]
        student = Student.from_row(row)
        assert student.id == "0"
        assert student.registration_time == str(len(FIELDS) - 1)

    def test_pads_short_rows(self):
        """Sheets omits trailing empty cells, so short rows are normal."""
        student = Student.from_row(["999", "Ivan Petrov", "380991112233"])
        assert student.phone == "380991112233"
        assert student.religious == ""
        assert student.registration_time == ""

    def test_rejects_rows_longer_than_the_schema(self):
        with pytest.raises(ValueError, match="columns"):
            Student.from_row([""] * (len(FIELDS) + 1))

    def test_coerces_nulls_to_empty_strings(self):
        nan = float("nan")
        student = Student.from_row(["1", None, nan])
        assert student.name == ""
        assert student.phone == ""

    def test_round_trips_through_a_row(self):
        student = Student.from_row([str(i) for i in range(len(FIELDS))])
        assert Student.from_row(student.to_row()) == student

    def test_every_field_is_populated(self):
        """A short row used to leave eleven attributes unset entirely."""
        student = Student.from_row(["1", "name"])
        for field in FIELDS:
            assert isinstance(getattr(student, field), str)


class TestRowFromUserData:
    def test_orders_answers_by_schema_not_insertion_order(self):
        shuffled = dict(reversed(list(_answers().items())))
        assert row_from_user_data(shuffled) == row_from_user_data(_answers())

    def test_row_matches_column_span(self):
        assert len(row_from_user_data(_answers())) == len(FIELDS)

    def test_id_is_normalized(self):
        assert row_from_user_data(_answers(id=777))[0] == "777"

    def test_missing_answer_raises_instead_of_shifting_columns(self):
        incomplete = _answers()
        del incomplete["english_level"]
        with pytest.raises(KeyError, match="english_level"):
            row_from_user_data(incomplete)

    def test_row_feeds_straight_back_into_student(self):
        student = Student.from_row(row_from_user_data(_answers()))
        assert student.id == "12345"
        assert student.name == "value-name"
