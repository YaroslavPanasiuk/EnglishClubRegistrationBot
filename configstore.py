"""SQLite store for the bot's configuration.

Lives in the shared data volume so the bot (reader) and the config web UI
(writer) can both reach it. WAL mode is on, which is what makes a concurrent
reader safe while a write is in flight.

Two things are deliberate:

* Lists are **rows**, not a ``;``-joined cell. The spreadsheet had no way to
  express an ordered list, so option sets were packed into one cell and split in
  code; reordering or adding an option meant editing a long line of text by hand.
* Every option carries a stable ``option_id``. ``OUR_EVENTS`` inline buttons use
  it as callback data, so reordering the list cannot make a keyboard already
  sitting in someone's chat resolve to the wrong event.

``config_version`` is bumped on every write. The bot polls it rather than being
signalled, which keeps the two containers decoupled -- neither needs to know the
other is running.
"""

import json
import logging
import os
import sqlite3
import time
from collections.abc import Iterable, Mapping
from pathlib import Path

import registry
from registry import LIST_KEYS

logger = logging.getLogger(__name__)

DB_PATH = Path("data/config.sqlite3")

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by TEXT NOT NULL DEFAULT 'system'
);

CREATE TABLE IF NOT EXISTS options (
    key       TEXT NOT NULL,
    option_id TEXT NOT NULL,
    label     TEXT NOT NULL,
    position  INTEGER NOT NULL,
    PRIMARY KEY (key, option_id)
);
CREATE INDEX IF NOT EXISTS options_by_position ON options (key, position);

CREATE TABLE IF NOT EXISTS commands (
    command        TEXT PRIMARY KEY,
    description    TEXT NOT NULL,
    position       INTEGER NOT NULL,
    admin_only     INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS audit (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    changed_at TEXT NOT NULL,
    changed_by TEXT NOT NULL,
    key        TEXT NOT NULL,
    old_value  TEXT,
    new_value  TEXT
);
CREATE INDEX IF NOT EXISTS audit_by_time ON audit (changed_at DESC);

CREATE TABLE IF NOT EXISTS meta (
    name  TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _resolve(path: str | Path | None) -> Path:
    """Resolve DB_PATH at call time so reassigning the module constant works."""
    return Path(path) if path is not None else DB_PATH


def connect(path: str | Path | None = None, *, read_only: bool = False) -> sqlite3.Connection:
    """Open the store. Read-only connections never create or modify the file.

    That matters because sqlite3.connect() creates an empty database as a side
    effect: simply asking for the version on a machine that has not been
    migrated yet would otherwise litter an empty, schema-less file and then log
    an error on every subsequent read.
    """
    resolved = _resolve(path)
    if read_only:
        if not resolved.exists():
            raise sqlite3.OperationalError(f"{resolved} does not exist")
        connection = sqlite3.connect(
            f"file:{resolved}?mode=ro", uri=True, timeout=10, isolation_level=None
        )
        connection.row_factory = sqlite3.Row
        return connection

    os.makedirs(resolved.parent, exist_ok=True)
    connection = sqlite3.connect(resolved, timeout=10, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA synchronous=NORMAL")
    return connection


def initialise(path: str | Path | None = None) -> None:
    with connect(path) as connection:
        connection.executescript(SCHEMA)
        connection.execute(
            "INSERT OR IGNORE INTO meta (name, value) VALUES ('config_version', '0')"
        )


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())


def config_version(path: str | Path | None = None) -> int:
    """Monotonic counter the bot polls to notice edits.

    Returns 0 for a store that does not exist yet, without creating one and
    without logging: an unmigrated machine is an expected state, not a fault.
    """
    if not _resolve(path).exists():
        return 0
    try:
        with connect(path, read_only=True) as connection:
            row = connection.execute(
                "SELECT value FROM meta WHERE name = 'config_version'"
            ).fetchone()
            return int(row["value"]) if row else 0
    except sqlite3.Error as exc:
        logger.error("could not read config_version: %s", exc)
        return 0


def _bump_version(connection: sqlite3.Connection) -> None:
    connection.execute(
        "UPDATE meta SET value = CAST(CAST(value AS INTEGER) + 1 AS TEXT) "
        "WHERE name = 'config_version'"
    )


def exists(path: str | Path | None = None) -> bool:
    resolved = _resolve(path)
    if not resolved.exists():
        return False
    try:
        with connect(resolved, read_only=True) as connection:
            return bool(
                connection.execute("SELECT 1 FROM settings LIMIT 1").fetchone()
                or connection.execute("SELECT 1 FROM options LIMIT 1").fetchone()
            )
    except sqlite3.Error:
        return False


# --------------------------------------------------------------------- reads --


def all_texts(path: str | Path | None = None) -> dict[str, str]:
    """Every scalar setting, as the bot's text store wants it."""
    if not _resolve(path).exists():
        return {}
    with connect(path, read_only=True) as connection:
        return {
            row["key"]: row["value"]
            for row in connection.execute("SELECT key, value FROM settings")
        }


def all_options(path: str | Path | None = None) -> dict[str, list[tuple[str, str]]]:
    """``{key: [(option_id, label), ...]}`` in display order."""
    result: dict[str, list[tuple[str, str]]] = {}
    if not _resolve(path).exists():
        return result
    with connect(path, read_only=True) as connection:
        for row in connection.execute(
            "SELECT key, option_id, label FROM options ORDER BY key, position"
        ):
            result.setdefault(row["key"], []).append((row["option_id"], row["label"]))
    return result


def option_labels(key: str, path: str | Path | None = None) -> list[str]:
    return [label for _, label in all_options(path).get(key, [])]


def commands(path: str | Path | None = None) -> list[dict]:
    if not _resolve(path).exists():
        return []
    with connect(path, read_only=True) as connection:
        return [
            dict(row)
            for row in connection.execute(
                "SELECT command, description, admin_only, position "
                "FROM commands ORDER BY position"
            )
        ]


def audit_log(limit: int = 100, path: str | Path | None = None) -> list[dict]:
    if not _resolve(path).exists():
        return []
    with connect(path, read_only=True) as connection:
        return [
            dict(row)
            for row in connection.execute(
                "SELECT id, changed_at, changed_by, key, old_value, new_value "
                "FROM audit ORDER BY id DESC LIMIT ?",
                (limit,),
            )
        ]


def audit_entry(entry_id: int, path: str | Path | None = None) -> dict | None:
    """One recorded change, so a revert can be offered from the history page."""
    if not _resolve(path).exists():
        return None
    with connect(path, read_only=True) as connection:
        row = connection.execute(
            "SELECT id, changed_at, changed_by, key, old_value, new_value "
            "FROM audit WHERE id = ?",
            (entry_id,),
        ).fetchone()
        return dict(row) if row else None


# -------------------------------------------------------------------- writes --


def set_text(key: str, value: str, changed_by: str, path: str | Path | None = None) -> None:
    with connect(path) as connection:
        connection.execute("BEGIN")
        row = connection.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        old = row["value"] if row else None
        if old == value:
            connection.execute("ROLLBACK")
            return
        connection.execute(
            "INSERT INTO settings (key, value, updated_at, updated_by) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, "
            "updated_at=excluded.updated_at, updated_by=excluded.updated_by",
            (key, value, _now(), changed_by),
        )
        _record(connection, changed_by, key, old, value)
        _bump_version(connection)
        connection.execute("COMMIT")
    logger.info("%s changed %s", changed_by, key)


def set_options(
    key: str,
    labels: Iterable[str],
    changed_by: str,
    path: str | Path | None = None,
) -> None:
    """Replace a list's options, preserving option_ids for unchanged labels.

    Keeping the id stable across an edit is what lets ``OUR_EVENTS`` keyboards
    that are already in a chat keep resolving to the right event.
    """
    wanted = [label.strip() for label in labels if label.strip()]
    with connect(path) as connection:
        connection.execute("BEGIN")
        existing = {
            row["label"]: row["option_id"]
            for row in connection.execute(
                "SELECT option_id, label FROM options WHERE key = ?", (key,)
            )
        }
        old_repr = json.dumps(
            [
                row["label"]
                for row in connection.execute(
                    "SELECT label FROM options WHERE key = ? ORDER BY position", (key,)
                )
            ],
            ensure_ascii=False,
        )
        connection.execute("DELETE FROM options WHERE key = ?", (key,))
        used: set[str] = set()
        for position, label in enumerate(wanted):
            option_id = existing.get(label)
            if option_id is None or option_id in used:
                option_id = _mint_option_id(key, label, used)
            used.add(option_id)
            connection.execute(
                "INSERT INTO options (key, option_id, label, position) VALUES (?, ?, ?, ?)",
                (key, option_id, label, position),
            )
        new_repr = json.dumps(wanted, ensure_ascii=False)
        if old_repr != new_repr:
            _record(connection, changed_by, key, old_repr, new_repr)
            _bump_version(connection)
        connection.execute("COMMIT")


def set_commands(entries: Iterable[Mapping], path: str | Path | None = None) -> None:
    with connect(path) as connection:
        connection.execute("BEGIN")
        connection.execute("DELETE FROM commands")
        for position, entry in enumerate(entries):
            connection.execute(
                "INSERT INTO commands (command, description, admin_only, position) "
                "VALUES (?, ?, ?, ?)",
                (
                    str(entry["command"]).lstrip("/"),
                    str(entry["description"]),
                    int(bool(entry.get("admin_only"))),
                    position,
                ),
            )
        _bump_version(connection)
        connection.execute("COMMIT")


def _mint_option_id(key: str, label: str, used: set[str]) -> str:
    """A short stable id derived from the label, unique within the key."""
    import hashlib

    digest = hashlib.sha256(f"{key}:{label}".encode()).hexdigest()[:8]
    candidate = digest
    salt = 0
    while candidate in used:
        salt += 1
        candidate = hashlib.sha256(f"{key}:{label}:{salt}".encode()).hexdigest()[:8]
    return candidate


def _record(
    connection: sqlite3.Connection,
    changed_by: str,
    key: str,
    old: str | None,
    new: str | None,
) -> None:
    connection.execute(
        "INSERT INTO audit (changed_at, changed_by, key, old_value, new_value) "
        "VALUES (?, ?, ?, ?, ?)",
        (_now(), changed_by, key, old, new),
    )


# ------------------------------------------------------- import and export --


def import_mapping(
    mapping: Mapping[str, str],
    changed_by: str = "import",
    path: str | Path | None = None,
) -> tuple[int, int]:
    """Load a flat ``{key: value}`` mapping, splitting list keys into options.

    This is the migration path off the spreadsheet: the same flat shape the
    ``Репліки`` tab produces. Returns ``(scalars, lists)`` imported.
    """
    initialise(path)
    scalars = lists = 0
    for key, raw in mapping.items():
        value = "" if raw is None else str(raw)
        if key in LIST_KEYS:
            labels = [
                part.strip()
                for part in value.split(registry.LEGACY_LIST_SEPARATOR)
                if part.strip()
            ]
            set_options(key, labels, changed_by, path)
            lists += 1
        else:
            set_text(key, value, changed_by, path)
            scalars += 1
    logger.info("imported %d settings and %d lists", scalars, lists)
    return scalars, lists


def export_mapping(path: str | Path | None = None) -> dict[str, str]:
    """Flat ``{key: value}`` export, lists re-joined.

    This is the backup format and the fallback the bot's text store can read, so
    the database is never the only copy of the configuration.
    """
    mapping = dict(all_texts(path))
    separator = f"{registry.LEGACY_LIST_SEPARATOR} "
    for key, options in all_options(path).items():
        mapping[key] = separator.join(label for _, label in options)
    return mapping


def export_json(target: str | Path, path: str | Path | None = None) -> Path:
    destination = Path(target)
    os.makedirs(destination.parent, exist_ok=True)
    tmp = destination.with_suffix(destination.suffix + ".tmp")
    with open(tmp, "w", encoding="UTF-8") as handle:
        json.dump(export_mapping(path), handle, indent=4, ensure_ascii=False, sort_keys=True)
    os.replace(tmp, destination)
    return destination
