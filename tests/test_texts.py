import json

import pytest

import texts


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch):
    """Point the module at a temp file and reset all of its cache between tests.

    Every piece of module state has to be reset, not just _texts: a leaked
    _options or _version would make tests pass or fail depending on order.
    """
    import configstore

    path = tmp_path / "texts.json"
    monkeypatch.setattr(texts, "TEXTS_PATH", path)
    monkeypatch.setattr(texts, "_texts", {})
    monkeypatch.setattr(texts, "_options", {})
    monkeypatch.setattr(texts, "_loaded", False)
    monkeypatch.setattr(texts, "_version", None)
    # Default to "no database" so the JSON-mirror tests exercise that path;
    # the TestDatabaseBacked fixture points this at a real file.
    monkeypatch.setattr(configstore, "DB_PATH", tmp_path / "absent.sqlite3")
    return path


def _write(path, mapping):
    path.write_text(json.dumps(mapping, ensure_ascii=False), encoding="UTF-8")


def test_reads_a_key(isolated_cache):
    _write(isolated_cache, {"MENU": "Меню"})
    assert texts.get_text("MENU") == "Меню"


def test_missing_key_renders_a_visible_placeholder(isolated_cache):
    _write(isolated_cache, {})
    assert texts.get_text("NOPE") == "[NOPE]"


def test_loads_lazily_without_an_explicit_reload(isolated_cache):
    _write(isolated_cache, {"MENU": "Меню"})
    assert texts.get_text("MENU") == "Меню"  # no reload() call


def test_file_is_read_once_not_per_call(isolated_cache, monkeypatch):
    """Building the menu alone used to cost seven file reads."""
    import builtins

    _write(isolated_cache, {"A": "1", "B": "2"})
    texts.reload(isolated_cache)

    opened = []
    real_open = builtins.open

    def counting_open(file, *args, **kwargs):
        opened.append(str(file))
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", counting_open)
    for _ in range(10):
        texts.get_text("A")
        texts.get_list("B")
    assert opened == []


def test_reload_picks_up_changes(isolated_cache):
    _write(isolated_cache, {"MENU": "old"})
    texts.reload(isolated_cache)
    _write(isolated_cache, {"MENU": "new"})
    texts.reload(isolated_cache)
    assert texts.get_text("MENU") == "new"


def test_corrupt_file_keeps_the_previous_cache(isolated_cache):
    """A failed sync must degrade to stale strings, never to no strings."""
    _write(isolated_cache, {"MENU": "Меню"})
    texts.reload(isolated_cache)
    isolated_cache.write_text("{ this is not json", encoding="UTF-8")
    assert texts.reload(isolated_cache) is True
    assert texts.get_text("MENU") == "Меню"


def test_missing_file_keeps_the_previous_cache(isolated_cache):
    _write(isolated_cache, {"MENU": "Меню"})
    texts.reload(isolated_cache)
    isolated_cache.unlink()
    assert texts.reload(isolated_cache) is True
    assert texts.get_text("MENU") == "Меню"


def test_reload_reports_failure_when_nothing_was_ever_loaded(isolated_cache):
    assert texts.reload(isolated_cache) is False


def test_non_object_json_is_rejected(isolated_cache):
    _write(isolated_cache, ["not", "an", "object"])
    assert texts.reload(isolated_cache) is False


def test_save_writes_and_refreshes(isolated_cache):
    texts.save({"MENU": "Меню"}, isolated_cache)
    assert texts.get_text("MENU") == "Меню"
    assert json.loads(isolated_cache.read_text(encoding="UTF-8")) == {"MENU": "Меню"}


class TestGetList:
    def test_splits_option_cells(self, isolated_cache):
        _write(isolated_cache, {"ATTITUDES": "Позитивно; Негативно; Нейтрально"})
        assert texts.get_list("ATTITUDES") == ["Позитивно", "Негативно", "Нейтрально"]

    def test_drops_a_trailing_separator(self, isolated_cache):
        _write(isolated_cache, {"X": "a; b; "})
        assert texts.get_list("X") == ["a", "b"]

    def test_tolerates_a_missing_space_after_the_separator(self, isolated_cache):
        _write(isolated_cache, {"X": "a;b; c"})
        assert texts.get_list("X") == ["a", "b", "c"]

    def test_empty_cell_yields_no_options(self, isolated_cache):
        _write(isolated_cache, {"X": ""})
        assert texts.get_list("X") == []


class TestDatabaseBacked:
    """texts resolves from the config database, with the JSON mirror as fallback."""

    @pytest.fixture
    def db(self, tmp_path, monkeypatch):
        import configstore

        path = tmp_path / "config.sqlite3"
        monkeypatch.setattr(configstore, "DB_PATH", path)
        configstore.initialise(path)
        return path

    def test_reads_settings_from_the_database(self, isolated_cache, db):
        import configstore

        configstore.set_text("MENU", "Меню з бази", "tester")
        texts.reload()
        assert texts.get_text("MENU") == "Меню з бази"

    def test_the_database_wins_over_the_json_mirror(self, isolated_cache, db):
        import configstore

        _write(isolated_cache, {"MENU": "із файлу"})
        configstore.set_text("MENU", "із бази", "tester")
        texts.reload()
        assert texts.get_text("MENU") == "із бази"

    def test_falls_back_to_the_mirror_when_the_database_is_empty(self, isolated_cache, db):
        _write(isolated_cache, {"MENU": "із файлу"})
        texts.reload()
        assert texts.get_text("MENU") == "із файлу"

    def test_falls_back_to_the_mirror_when_the_database_read_fails(
        self, isolated_cache, db, monkeypatch
    ):
        """A database that cannot be read must degrade to the last export.

        The read is stubbed rather than the file corrupted: WAL mode keeps
        committed pages in the -wal sidecar, so overwriting the main file does
        not actually break the database -- SQLite recovers from the WAL.
        """
        import sqlite3

        import configstore

        configstore.set_text("MENU", "із бази", "tester")
        _write(isolated_cache, {"MENU": "із файлу"})

        def unreadable(*args, **kwargs):
            raise sqlite3.DatabaseError("file is not a database")

        monkeypatch.setattr(configstore, "all_texts", unreadable)
        assert texts.reload() is True
        assert texts.get_text("MENU") == "із файлу"

    def test_a_file_that_is_not_a_database_is_treated_as_absent(
        self, isolated_cache, tmp_path, monkeypatch
    ):
        import configstore

        junk = tmp_path / "junk.sqlite3"
        junk.write_bytes(b"definitely not sqlite")
        monkeypatch.setattr(configstore, "DB_PATH", junk)

        _write(isolated_cache, {"MENU": "із файлу"})
        assert texts.reload() is True
        assert texts.get_text("MENU") == "із файлу"

    def test_get_list_uses_real_option_rows(self, isolated_cache, db):
        import configstore

        configstore.set_options("COURSES", ["1", "2", "Школяр"], "tester")
        texts.reload()
        assert texts.get_list("COURSES") == ["1", "2", "Школяр"]

    def test_a_list_option_may_contain_a_semicolon(self, isolated_cache, db):
        """Impossible in the spreadsheet, where ';' was the separator."""
        import configstore

        configstore.set_options("ATTITUDES", ["так; але обережно", "ні"], "tester")
        texts.reload()
        assert texts.get_list("ATTITUDES") == ["так; але обережно", "ні"]

    def test_get_options_returns_stable_ids_from_the_database(self, isolated_cache, db):
        import configstore

        configstore.set_options("OUR_EVENTS", ["Квест", "Ніч"], "tester")
        texts.reload()
        first = {label: oid for oid, label in texts.get_options("OUR_EVENTS")}

        configstore.set_options("OUR_EVENTS", ["Ніч", "Квест"], "tester")
        texts.reload()
        second = {label: oid for oid, label in texts.get_options("OUR_EVENTS")}
        assert first["Квест"] == second["Квест"]

    def test_get_options_falls_back_to_positional_ids(self, isolated_cache):
        _write(isolated_cache, {"OUR_EVENTS": "Квест; Ніч"})
        texts.reload()
        assert texts.get_options("OUR_EVENTS") == [("0", "Квест"), ("1", "Ніч")]

    def test_refresh_if_stale_picks_up_an_edit(self, isolated_cache, db):
        """This is what lets a web-UI edit reach a running bot without a restart."""
        import configstore

        configstore.set_text("MENU", "перше", "tester")
        texts.reload()
        assert texts.get_text("MENU") == "перше"

        configstore.set_text("MENU", "друге", "editor")
        assert texts.refresh_if_stale() is True
        assert texts.get_text("MENU") == "друге"

    def test_a_first_load_is_not_reported_as_an_edit(self, isolated_cache, db):
        """The bot logs the return value; startup is not a change to announce."""
        import configstore

        configstore.set_text("MENU", "перше", "tester")
        texts._loaded = False
        texts._version = None
        assert texts.refresh_if_stale() is False
        assert texts.get_text("MENU") == "перше"

    def test_refresh_if_stale_is_a_no_op_when_nothing_changed(self, isolated_cache, db):
        import configstore

        configstore.set_text("MENU", "перше", "tester")
        texts.reload()
        assert texts.refresh_if_stale() is False

    def test_refresh_if_stale_does_nothing_without_a_database(self, isolated_cache):
        _write(isolated_cache, {"MENU": "із файлу"})
        texts.reload()
        assert texts.refresh_if_stale() is False
