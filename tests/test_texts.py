import json

import pytest

import texts


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch):
    """Point the module at a temp file and reset its cache between tests."""
    path = tmp_path / "texts.json"
    monkeypatch.setattr(texts, "TEXTS_PATH", path)
    monkeypatch.setattr(texts, "_texts", {})
    monkeypatch.setattr(texts, "_loaded", False)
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
