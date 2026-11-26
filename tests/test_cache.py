import csv

import cache
from models import FIELDS, Student

UKRAINIAN_HEADER = [
    "id", "Ім'я прізвище", "Номер телефону", "Нікнейм в тг", "Стать",
    "Навчальний заклад", "Курс", "Чи відвідував події", "Які саме події",
    "Як дізнався про ак", "Рівень англійської", "Ставлення", "Час реєстрації",
]


def _write(path, rows):
    with open(path, "w", newline="", encoding="UTF-8") as handle:
        csv.writer(handle).writerows(rows)


def test_reads_the_legacy_ukrainian_header_schema(tmp_path):
    path = tmp_path / "students.csv"
    _write(path, [UKRAINIAN_HEADER, ["388098248", "Ярослав Панасюк", "380684087148"]])
    students = cache.read_students(path)
    assert len(students) == 1
    assert students[0].name == "Ярослав Панасюк"


def test_reads_the_new_english_header_schema(tmp_path):
    path = tmp_path / "students.csv"
    _write(path, [list(FIELDS), ["1", "Ivan Petrov"]])
    assert cache.read_students(path)[0].name == "Ivan Petrov"


def test_missing_file_is_not_an_error(tmp_path):
    assert cache.read_students(tmp_path / "nope.csv") == []


def test_writes_fields_as_the_header(tmp_path):
    path = tmp_path / "students.csv"
    cache.write_students([Student.from_row(["1", "Ivan"])], path)
    with open(path, encoding="UTF-8") as handle:
        assert next(csv.reader(handle)) == list(FIELDS)


def test_append_creates_the_header_on_a_fresh_volume(tmp_path):
    """The old fallback wrote 12 column names for 13 values and crashed here."""
    path = tmp_path / "students.csv"
    cache.append_student(Student.from_row(["1", "Ivan"]), path)
    students = cache.read_students(path)
    assert len(students) == 1 and students[0].name == "Ivan"


def test_append_after_write_keeps_one_header(tmp_path):
    path = tmp_path / "students.csv"
    cache.write_students([Student.from_row(["1", "Ivan"])], path)
    cache.append_student(Student.from_row(["2", "Olha"]), path)
    assert [s.name for s in cache.read_students(path)] == ["Ivan", "Olha"]


def test_write_rows_drops_sheet_padding_rows(tmp_path):
    """backup_table/remove_student pad their ranges with blank rows."""
    path = tmp_path / "students.csv"
    cache.write_rows([["1", "Ivan"], [""] * 13, ["2", "Olha"], []], path)
    assert [s.name for s in cache.read_students(path)] == ["Ivan", "Olha"]


def test_find_student_matches_int_and_str_ids(tmp_path):
    path = tmp_path / "students.csv"
    cache.write_rows([["388098248", "Ярослав"]], path)
    assert cache.find_student(388098248, path).name == "Ярослав"
    assert cache.find_student("388098248", path).name == "Ярослав"
    assert cache.find_student(111, path) is None


def test_find_student_rejects_a_blank_id(tmp_path):
    path = tmp_path / "students.csv"
    cache.write_rows([["1", "Ivan"]], path)
    assert cache.find_student(None, path) is None
    assert cache.find_student("", path) is None


def test_write_is_atomic_and_leaves_no_temp_file(tmp_path):
    path = tmp_path / "students.csv"
    cache.write_students([Student.from_row(["1", "Ivan"])], path)
    assert list(p.name for p in tmp_path.iterdir()) == ["students.csv"]
