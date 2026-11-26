import json

import pytest

import state


@pytest.fixture
def path(tmp_path, monkeypatch):
    target = tmp_path / "state.json"
    monkeypatch.setattr(state, "STATE_PATH", target)
    return target


def test_defaults_to_registration_open(path):
    assert state.registration_is_closed() is False


def test_closing_persists_across_a_restart(path):
    """The old module-level global reverted on every restart."""
    state.set_registration_closed(True)
    assert state.registration_is_closed() is True
    # A fresh read, as a restarted process would do.
    assert json.loads(path.read_text(encoding="UTF-8"))["registration_closed"] is True


def test_reopening_persists(path):
    state.set_registration_closed(True)
    state.set_registration_closed(False)
    assert state.registration_is_closed() is False


def test_corrupt_file_falls_back_to_defaults(path):
    path.write_text("{ not json", encoding="UTF-8")
    assert state.registration_is_closed() is False


def test_non_object_json_falls_back_to_defaults(path):
    path.write_text("[1, 2, 3]", encoding="UTF-8")
    assert state.registration_is_closed() is False


def test_unknown_keys_are_preserved(path):
    path.write_text(json.dumps({"registration_closed": True, "future": "x"}), encoding="UTF-8")
    state.set_registration_closed(False)
    stored = json.loads(path.read_text(encoding="UTF-8"))
    assert stored["future"] == "x"
    assert stored["registration_closed"] is False


def test_missing_keys_are_filled_from_defaults(path):
    path.write_text(json.dumps({"other": 1}), encoding="UTF-8")
    assert state.registration_is_closed() is False


def test_write_is_atomic_and_leaves_no_temp_file(path):
    state.set_registration_closed(True)
    assert [p.name for p in path.parent.iterdir()] == ["state.json"]


def test_creates_the_data_directory(tmp_path, monkeypatch):
    target = tmp_path / "nested" / "dir" / "state.json"
    monkeypatch.setattr(state, "STATE_PATH", target)
    state.set_registration_closed(True)
    assert target.exists()
