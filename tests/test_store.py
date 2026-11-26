import pytest

import cache
import sheets as real_sheets
import store
import texts
from models import FIELDS

HEADER = ["id", "Ім'я прізвище", "Номер телефону"]


class FakeSheets:
    """Stands in for the Sheets client, recording writes."""

    SheetsError = real_sheets.SheetsError

    def __init__(self, ranges=None, fail_on_read=False):
        self.ranges = ranges or {}
        self.appended = []
        self.replaced = {}
        self.fail_on_read = fail_on_read

    def read_range(self, name):
        if self.fail_on_read:
            raise real_sheets.SheetsError("boom")
        return [list(row) for row in self.ranges.get(name, [])]

    def append_row(self, name, values):
        self.appended.append((name, list(values)))
        self.ranges.setdefault(name, []).append(list(values))

    def replace_range(self, name, rows):
        self.replaced[name] = [list(row) for row in rows]
        self.ranges[name] = [list(row) for row in rows]

    def read_key_values(self, name):
        return {row[0]: row[1] for row in self.read_range(name) if len(row) >= 2}


@pytest.fixture
def fake(monkeypatch, tmp_path):
    client = FakeSheets()
    monkeypatch.setattr(store, "sheets", client)
    monkeypatch.setattr(cache, "CACHE_PATH", tmp_path / "students.csv")
    monkeypatch.setattr(texts, "TEXTS_PATH", tmp_path / "texts.json")
    monkeypatch.setattr(texts, "_texts", {})
    monkeypatch.setattr(texts, "_loaded", False)
    monkeypatch.setattr(store, "REGISTRATION_RANGE_NAME", "REG")
    monkeypatch.setattr(store, "RESERVE_RANGE_NAME", "RES")
    monkeypatch.setattr(store, "SPAM_RANGE_NAME", "SPAM")
    monkeypatch.setattr(store, "TEXTS_RANGE_NAME", "TXT")
    return client


class TestSplitHeader:
    def test_detects_a_header_row(self, fake):
        header, rows = store._split_header([HEADER, ["1", "Ivan"]])
        assert header == HEADER
        assert rows == [["1", "Ivan"]]

    def test_treats_a_headerless_sheet_as_all_data(self, fake):
        header, rows = store._split_header([["1", "Ivan"]])
        assert header == list(FIELDS)
        assert rows == [["1", "Ivan"]]

    def test_drops_padding_rows(self, fake):
        """The old writers padded ranges with blank rows to clear stale data."""
        _, rows = store._split_header([HEADER, ["1", "Ivan"], ["", "", ""], [], ["2", "Olha"]])
        assert rows == [["1", "Ivan"], ["2", "Olha"]]

    def test_empty_sheet_yields_the_default_header(self, fake):
        header, rows = store._split_header([])
        assert header == list(FIELDS) and rows == []


class TestReads:
    def test_registered_students_skips_the_header(self, fake):
        fake.ranges["REG"] = [HEADER, ["1", "Ivan"], ["2", "Olha"]]
        assert [s.name for s in store.registered_students()] == ["Ivan", "Olha"]

    def test_an_overwide_row_is_truncated_and_logged_not_dropped(self, fake, caplog):
        """Losing a student outright would be worse than losing a column."""
        fake.ranges["REG"] = [HEADER, ["1", "Ivan"], ["x"] * (len(FIELDS) + 5)]
        with caplog.at_level("WARNING"):
            students = store.registered_students()
        assert len(students) == 2
        assert students[1].registration_time == "x"
        assert "ignoring the extra ones" in caplog.text

    def test_a_short_row_is_padded(self, fake):
        fake.ranges["REG"] = [HEADER, ["1", "Ivan"]]
        assert store.registered_students()[0].religious == ""

    def test_spam_recipients_skips_blank_ids(self, fake):
        fake.ranges["SPAM"] = [["id", "name"], ["1", "Ivan"], ["", "ghost"], ["2", "Olha"]]
        assert store.spam_recipients() == [("1", "Ivan"), ("2", "Olha")]

    def test_spam_recipient_without_a_name_falls_back_to_the_id(self, fake):
        fake.ranges["SPAM"] = [["id", "name"], ["7"]]
        assert store.spam_recipients() == [("7", "7")]


class TestFindStudent:
    def test_matches_an_int_chat_id_against_string_cells(self, fake):
        fake.ranges["REG"] = [HEADER, ["388098248", "Ярослав"]]
        assert store.find_student(388098248).name == "Ярослав"

    def test_falls_back_to_the_broadcast_tab(self, fake):
        fake.ranges["REG"] = [HEADER]
        fake.ranges["SPAM"] = [["id", "name"], ["55", "Olha"]]
        assert store.find_student(55).name == "Olha"

    def test_returns_none_when_absent(self, fake):
        fake.ranges["REG"] = [HEADER, ["1", "Ivan"]]
        assert store.find_student(999) is None

    def test_blank_id_never_matches(self, fake):
        fake.ranges["REG"] = [HEADER, ["", "ghost"]]
        assert store.find_student("") is None
        assert store.find_student(None) is None


class TestRegister:
    def test_appends_to_the_sheet_and_the_cache(self, fake):
        row = [str(i) for i in range(len(FIELDS))]
        store.register(row)
        assert fake.appended == [("REG", row)]
        assert [s.id for s in cache.read_students()] == ["0"]


class TestUnregister:
    def test_removes_only_the_matching_row(self, fake):
        fake.ranges["REG"] = [HEADER, ["1", "Ivan"], ["2", "Olha"], ["3", "Petro"]]
        assert store.unregister(2) is True
        assert fake.replaced["REG"] == [HEADER, ["1", "Ivan"], ["3", "Petro"]]

    def test_preserves_the_spreadsheet_header(self, fake):
        fake.ranges["REG"] = [HEADER, ["1", "Ivan"]]
        store.unregister(1)
        assert fake.replaced["REG"][0] == HEADER

    def test_reports_when_nothing_matched_and_writes_nothing(self, fake):
        fake.ranges["REG"] = [HEADER, ["1", "Ivan"]]
        assert store.unregister(999) is False
        assert fake.replaced == {}

    def test_updates_the_local_cache(self, fake):
        fake.ranges["REG"] = [HEADER, ["1", "Ivan"], ["2", "Olha"]]
        store.unregister(1)
        assert [s.name for s in cache.read_students()] == ["Olha"]

    def test_removes_every_duplicate_of_an_id(self, fake):
        fake.ranges["REG"] = [HEADER, ["1", "Ivan"], ["1", "Ivan again"]]
        assert store.unregister(1) is True
        assert fake.replaced["REG"] == [HEADER]


class TestBackup:
    def test_merges_both_tabs_with_the_live_row_winning(self, fake):
        fake.ranges["RES"] = [HEADER, ["1", "Ivan old"], ["9", "Archived"]]
        fake.ranges["REG"] = [HEADER, ["1", "Ivan new"], ["2", "Olha"]]
        assert store.backup() == 3
        written = fake.replaced["RES"]
        assert written[0] == HEADER
        assert ["1", "Ivan new"] in written
        assert ["9", "Archived"] in written
        assert ["1", "Ivan old"] not in written

    def test_deduplicates_by_id(self, fake):
        fake.ranges["RES"] = [HEADER]
        fake.ranges["REG"] = [HEADER, ["1", "a"], ["1", "b"]]
        store.backup()
        assert fake.replaced["RES"] == [HEADER, ["1", "b"]]

    def test_refuses_to_overwrite_the_backup_from_an_empty_sheet(self, fake):
        """Losing the archive to a transient empty read would be unrecoverable."""
        fake.ranges["RES"] = [HEADER, ["9", "Archived"]]
        fake.ranges["REG"] = [HEADER]
        assert store.backup() == 0
        assert fake.replaced == {}


class TestSyncCache:
    def test_writes_students_to_the_cache(self, fake):
        fake.ranges["REG"] = [HEADER, ["1", "Ivan"]]
        assert store.sync_cache() == 1
        assert [s.name for s in cache.read_students()] == ["Ivan"]

    def test_an_empty_read_leaves_the_cache_untouched(self, fake):
        """A failed fetch used to silently empty the duplicate-check cache."""
        fake.ranges["REG"] = [HEADER, ["1", "Ivan"]]
        store.sync_cache()
        fake.ranges["REG"] = [HEADER]
        assert store.sync_cache() == 0
        assert [s.name for s in cache.read_students()] == ["Ivan"]


class TestRefreshTexts:
    def test_saves_texts_from_the_sheet(self, fake):
        fake.ranges["TXT"] = [["MENU", "Меню"], ["YES", "Так"]]
        assert store.refresh_texts() == 2
        assert texts.get_text("MENU") == "Меню"

    def test_falls_back_to_the_cached_copy_on_failure(self, fake):
        fake.ranges["TXT"] = [["MENU", "Меню"]]
        store.refresh_texts()
        fake.fail_on_read = True
        assert store.refresh_texts() == 1
        assert texts.get_text("MENU") == "Меню"

    def test_an_empty_tab_does_not_wipe_the_cached_texts(self, fake):
        fake.ranges["TXT"] = [["MENU", "Меню"]]
        store.refresh_texts()
        fake.ranges["TXT"] = []
        assert store.refresh_texts() == 1
        assert texts.get_text("MENU") == "Меню"
