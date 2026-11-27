import json
import typing

import pytest

import configstore


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "config.sqlite3"
    monkeypatch.setattr(configstore, "DB_PATH", path)
    configstore.initialise(path)
    return path


class TestSetup:
    def test_initialise_is_idempotent(self, db):
        configstore.initialise(db)
        configstore.initialise(db)
        assert configstore.config_version(db) == 0

    def test_exists_is_false_until_something_is_written(self, db):
        assert configstore.exists(db) is False
        configstore.set_text("MENU", "Меню", "tester", db)
        assert configstore.exists(db) is True

    def test_exists_is_false_for_a_missing_file(self, tmp_path):
        assert configstore.exists(tmp_path / "nope.sqlite3") is False

    def test_exists_is_false_for_a_file_that_is_not_a_database(self, tmp_path):
        junk = tmp_path / "junk.sqlite3"
        junk.write_text("definitely not sqlite", encoding="UTF-8")
        assert configstore.exists(junk) is False

    def test_version_of_a_missing_database_is_zero(self, tmp_path):
        assert configstore.config_version(tmp_path / "nope.sqlite3") == 0


class TestTexts:
    def test_writes_and_reads_back(self, db):
        configstore.set_text("MENU", "Меню", "tester", db)
        assert configstore.all_texts(db)["MENU"] == "Меню"

    def test_overwrites_an_existing_value(self, db):
        configstore.set_text("MENU", "старе", "tester", db)
        configstore.set_text("MENU", "нове", "tester", db)
        assert configstore.all_texts(db)["MENU"] == "нове"

    def test_each_change_bumps_the_version(self, db):
        before = configstore.config_version(db)
        configstore.set_text("MENU", "a", "tester", db)
        configstore.set_text("MENU", "b", "tester", db)
        assert configstore.config_version(db) == before + 2

    def test_writing_the_same_value_is_a_no_op(self, db):
        """Otherwise an idle save in the UI would make the bot reload for nothing."""
        configstore.set_text("MENU", "Меню", "tester", db)
        version = configstore.config_version(db)
        entries = len(configstore.audit_log(path=db))
        configstore.set_text("MENU", "Меню", "tester", db)
        assert configstore.config_version(db) == version
        assert len(configstore.audit_log(path=db)) == entries

    def test_an_empty_value_is_allowed(self, db):
        configstore.set_text("MENU", "", "tester", db)
        assert configstore.all_texts(db)["MENU"] == ""


class TestOptions:
    def test_preserves_order(self, db):
        configstore.set_options("COURSES", ["1", "2", "Школяр"], "tester", db)
        assert configstore.option_labels("COURSES", db) == ["1", "2", "Школяр"]

    def test_drops_blank_entries(self, db):
        configstore.set_options("COURSES", ["1", "  ", "", "2"], "tester", db)
        assert configstore.option_labels("COURSES", db) == ["1", "2"]

    def test_trims_whitespace(self, db):
        configstore.set_options("COURSES", ["  1  "], "tester", db)
        assert configstore.option_labels("COURSES", db) == ["1"]

    def test_ids_are_unique(self, db):
        configstore.set_options("OUR_EVENTS", [f"event {i}" for i in range(12)], "tester", db)
        ids = [i for i, _ in configstore.all_options(db)["OUR_EVENTS"]]
        assert len(set(ids)) == len(ids)

    def test_duplicate_labels_still_get_distinct_ids(self, db):
        configstore.set_options("OUR_EVENTS", ["Квест", "Квест"], "tester", db)
        ids = [i for i, _ in configstore.all_options(db)["OUR_EVENTS"]]
        assert len(set(ids)) == 2

    def test_an_option_id_survives_reordering(self, db):
        """The point of stable ids: inline keyboards already sitting in a chat
        use the id as callback data, so reordering must not repoint them."""
        configstore.set_options("OUR_EVENTS", ["Квест", "Звана вечеря", "Ніч"], "tester", db)
        before = {label: oid for oid, label in configstore.all_options(db)["OUR_EVENTS"]}

        configstore.set_options("OUR_EVENTS", ["Ніч", "Квест", "Звана вечеря"], "tester", db)
        after = {label: oid for oid, label in configstore.all_options(db)["OUR_EVENTS"]}

        assert after["Квест"] == before["Квест"]
        assert after["Ніч"] == before["Ніч"]
        assert configstore.option_labels("OUR_EVENTS", db) == ["Ніч", "Квест", "Звана вечеря"]

    def test_an_option_id_survives_an_unrelated_insertion(self, db):
        configstore.set_options("OUR_EVENTS", ["Квест"], "tester", db)
        before = configstore.all_options(db)["OUR_EVENTS"][0][0]
        configstore.set_options("OUR_EVENTS", ["Новий", "Квест"], "tester", db)
        after = {label: oid for oid, label in configstore.all_options(db)["OUR_EVENTS"]}
        assert after["Квест"] == before

    def test_removing_every_option_leaves_an_empty_list(self, db):
        configstore.set_options("COURSES", ["1"], "tester", db)
        configstore.set_options("COURSES", [], "tester", db)
        assert configstore.option_labels("COURSES", db) == []

    def test_an_unchanged_list_is_a_no_op(self, db):
        configstore.set_options("COURSES", ["1", "2"], "tester", db)
        version = configstore.config_version(db)
        configstore.set_options("COURSES", ["1", "2"], "tester", db)
        assert configstore.config_version(db) == version

    def test_lists_do_not_bleed_into_each_other(self, db):
        configstore.set_options("COURSES", ["1"], "tester", db)
        configstore.set_options("ATTITUDES", ["Позитивно"], "tester", db)
        assert configstore.option_labels("COURSES", db) == ["1"]
        assert configstore.option_labels("ATTITUDES", db) == ["Позитивно"]


class TestAudit:
    def test_records_who_changed_what(self, db):
        configstore.set_text("MENU", "нове", "yaros", db)
        entry = configstore.audit_log(path=db)[0]
        assert entry["key"] == "MENU"
        assert entry["changed_by"] == "yaros"
        assert entry["new_value"] == "нове"

    def test_records_the_previous_value_so_a_change_can_be_reverted(self, db):
        configstore.set_text("MENU", "старе", "tester", db)
        configstore.set_text("MENU", "нове", "tester", db)
        entry = configstore.audit_log(path=db)[0]
        assert entry["old_value"] == "старе"
        assert entry["new_value"] == "нове"

    def test_first_write_has_no_previous_value(self, db):
        configstore.set_text("MENU", "перше", "tester", db)
        assert configstore.audit_log(path=db)[0]["old_value"] is None

    def test_newest_first(self, db):
        for value in ("a", "b", "c"):
            configstore.set_text("MENU", value, "tester", db)
        assert [e["new_value"] for e in configstore.audit_log(path=db)] == ["c", "b", "a"]

    def test_respects_the_limit(self, db):
        for i in range(10):
            configstore.set_text("MENU", str(i), "tester", db)
        assert len(configstore.audit_log(limit=3, path=db)) == 3

    def test_list_changes_are_audited_readably(self, db):
        configstore.set_options("COURSES", ["1", "2"], "tester", db)
        entry = configstore.audit_log(path=db)[0]
        assert json.loads(entry["new_value"]) == ["1", "2"]


class TestCommands:
    def test_stores_commands_in_order(self, db):
        configstore.set_commands(
            [
                {"command": "/menu", "description": "меню", "admin_only": False},
                {"command": "spam_message", "description": "розсилка", "admin_only": True},
            ],
            db,
        )
        stored = configstore.commands(db)
        assert [c["command"] for c in stored] == ["menu", "spam_message"]
        assert stored[0]["admin_only"] == 0
        assert stored[1]["admin_only"] == 1

    def test_replaces_the_previous_set(self, db):
        configstore.set_commands([{"command": "a", "description": "x"}], db)
        configstore.set_commands([{"command": "b", "description": "y"}], db)
        assert [c["command"] for c in configstore.commands(db)] == ["b"]

    def test_leading_slash_is_stripped(self, db):
        configstore.set_commands([{"command": "/menu", "description": "меню"}], db)
        assert configstore.commands(db)[0]["command"] == "menu"


class TestImportExport:
    MIRROR: typing.ClassVar[dict[str, str]] = {
        "MENU": "Меню",
        "ASK_NAME": "Напиши ім'я",
        "COURSES": "1; 2; 3; Школяр",
        "ATTITUDES": "Позитивно; Негативно",
    }

    def test_import_splits_declared_lists_into_options(self, db):
        scalars, lists = configstore.import_mapping(self.MIRROR, "import", db)
        assert (scalars, lists) == (2, 2)
        assert configstore.option_labels("COURSES", db) == ["1", "2", "3", "Школяр"]
        assert configstore.all_texts(db)["MENU"] == "Меню"

    def test_import_does_not_leave_a_joined_string_for_a_list(self, db):
        configstore.import_mapping(self.MIRROR, "import", db)
        assert "COURSES" not in configstore.all_texts(db)

    def test_export_rejoins_lists_for_the_flat_backup(self, db):
        configstore.import_mapping(self.MIRROR, "import", db)
        exported = configstore.export_mapping(db)
        assert exported["COURSES"] == "1; 2; 3; Школяр"
        assert exported["MENU"] == "Меню"

    def test_round_trip_is_lossless(self, db):
        configstore.import_mapping(self.MIRROR, "import", db)
        assert configstore.export_mapping(db) == self.MIRROR

    def test_import_tolerates_a_null_value(self, db):
        configstore.import_mapping({"MENU": None}, "import", db)
        assert configstore.all_texts(db)["MENU"] == ""

    def test_import_tolerates_a_trailing_separator(self, db):
        configstore.import_mapping({"COURSES": "1; 2; "}, "import", db)
        assert configstore.option_labels("COURSES", db) == ["1", "2"]

    def test_export_json_writes_a_readable_file(self, db, tmp_path):
        configstore.import_mapping(self.MIRROR, "import", db)
        target = configstore.export_json(tmp_path / "out" / "texts.json", db)
        assert json.loads(target.read_text(encoding="UTF-8")) == self.MIRROR

    def test_export_json_leaves_no_temp_file(self, db, tmp_path):
        configstore.import_mapping(self.MIRROR, "import", db)
        out = tmp_path / "out"
        configstore.export_json(out / "texts.json", db)
        assert [p.name for p in out.iterdir()] == ["texts.json"]

    def test_reimport_is_idempotent(self, db):
        configstore.import_mapping(self.MIRROR, "import", db)
        version = configstore.config_version(db)
        configstore.import_mapping(self.MIRROR, "import", db)
        assert configstore.config_version(db) == version
        assert configstore.export_mapping(db) == self.MIRROR
