"""In-memory store for the bot's user-facing strings.

Values come from the config database (``configstore``), which the config web UI
writes. ``data/texts.json`` is the fallback: it is the export the database
produces, and historically the mirror of the spreadsheet, so a database that is
missing or unreadable degrades to the last known-good copy rather than to
nothing. ``FALLBACKS`` below is the last resort.

Lookups are served from a module-level dict. The file used to be opened and
JSON-parsed on *every* ``get_text`` call -- building the main menu alone cost
seven reads, on every menu display.

Call ``reload()`` after the configuration changes; ``refresh_if_stale()`` does
that automatically when the database's version counter has moved, which is how
an edit in the web UI reaches a running bot without a restart.
"""

import json
import logging
import os
from collections.abc import Mapping
from pathlib import Path

import configstore

logger = logging.getLogger(__name__)

TEXTS_PATH = Path("data/texts.json")

#: Strings the code needs that are not yet in the spreadsheet.
#:
#: The spreadsheet stays the source of truth: anything defined there wins. These
#: exist only so a newly added string does not surface as a "[KEY]" placeholder
#: in chat before someone adds the row. Add the row, and the fallback is
#: ignored -- these two are placeholder wording and want a native review.
FALLBACKS: dict[str, str] = {
    "INVALID_PHONE": (
        "Не вдалося розпізнати номер телефону. "
        "Введи його у форматі 380XXXXXXXXX або 0XXXXXXXXX."
    ),
    "UNEXPECTED_ERROR": (
        "Щось пішло не так. Спробуй ще раз або звернись до організаторів."
    ),
}

_texts: dict[str, str] = {}
_options: dict[str, list[tuple[str, str]]] = {}
_loaded = False
_version: int | None = None


def reload(path: Path | None = None) -> bool:
    """Re-read the texts file into the cache. Returns True if anything loaded.

    A missing or corrupt file leaves the previous cache in place: a failed
    spreadsheet sync should degrade to stale strings, never to no strings.

    ``path`` defaults to TEXTS_PATH, looked up at call time so that reassigning
    the module constant (tests, or a future --data-dir flag) actually takes
    effect. A default argument would have frozen it at import.
    """
    global _loaded, _version
    path = Path(path) if path is not None else TEXTS_PATH

    if configstore.exists():
        try:
            from_db = configstore.all_texts()
            options = configstore.all_options()
        except Exception as exc:  # sqlite errors, a corrupt file, a bad schema
            logger.error("could not read the config database (%s); falling back to %s", exc, path)
        else:
            _texts.clear()
            _texts.update(from_db)
            _options.clear()
            _options.update(options)
            for key, entries in options.items():
                _texts[key] = "; ".join(label for _, label in entries)
            _loaded = True
            _version = configstore.config_version()
            logger.info(
                "loaded %d settings and %d lists from the config database",
                len(from_db), len(options),
            )
            return bool(_texts)

    try:
        with open(path, encoding="UTF-8") as handle:
            content = json.load(handle)
    except FileNotFoundError:
        logger.warning("texts file %s not found; keeping %d cached texts", path, len(_texts))
        _loaded = True
        return bool(_texts)
    except (json.JSONDecodeError, OSError) as exc:
        logger.error("could not read texts from %s (%s); keeping cached texts", path, exc)
        _loaded = True
        return bool(_texts)

    if not isinstance(content, dict):
        logger.error("texts file %s is not a JSON object; keeping cached texts", path)
        _loaded = True
        return bool(_texts)

    _texts.clear()
    _texts.update({str(k): "" if v is None else str(v) for k, v in content.items()})
    _options.clear()
    _loaded = True
    _version = None
    logger.info("loaded %d texts from %s", len(_texts), path)
    return bool(_texts)


def save(mapping: Mapping[str, str], path: Path | None = None) -> None:
    """Persist texts fetched from the spreadsheet, then refresh the cache."""
    path = Path(path) if path is not None else TEXTS_PATH
    os.makedirs(path.parent, exist_ok=True)
    with open(path, "w", encoding="UTF-8") as handle:
        json.dump(dict(mapping), handle, indent=4, ensure_ascii=False)
    reload(path)


def get_text(key: str) -> str:
    """Return the string for ``key``, or ``[KEY]`` if it is not defined.

    The placeholder is deliberate: a missing string shows up visibly in the
    chat instead of crashing a handler mid-conversation.
    """
    if not _loaded:
        reload()
    value = _texts.get(key)
    if value is not None:
        return value
    fallback = FALLBACKS.get(key)
    if fallback is not None:
        logger.info("text key %r is not in the spreadsheet; using the built-in fallback", key)
        return fallback
    logger.warning("missing text key %r", key)
    return f"[{key}]"


def get_list(key: str) -> list[str]:
    """The options for a multiple-choice question, in display order.

    Served from real option rows when the database is in use. The split is the
    fallback path, for values that came from the flat JSON mirror where a list
    is one ``"; "``-joined cell; blanks are dropped so a trailing separator
    cannot produce an empty button.
    """
    if not _loaded:
        reload()
    if key in _options:
        return [label for _, label in _options[key]]
    raw = get_text(key)
    return [part.strip() for part in raw.split(";") if part.strip()]


def get_options(key: str) -> list[tuple[str, str]]:
    """``(option_id, label)`` pairs, for callback data that survives reordering.

    Falls back to positional ids when only the flat mirror is available, which
    is the old behaviour.
    """
    if not _loaded:
        reload()
    if key in _options:
        return list(_options[key])
    return [(str(index), label) for index, label in enumerate(get_list(key))]


def refresh_if_stale() -> bool:
    """Reload when the config database reports a newer version.

    This is how an edit in the web UI reaches a running bot.

    Returns True only when an already-loaded configuration was replaced. A
    first load is not an edit, and reporting it as one sends whoever reads the
    log on startup looking for a change nobody made.
    """
    if not configstore.exists():
        return False
    current = configstore.config_version()
    if _loaded and current == _version:
        return False
    was_loaded = _loaded
    reload()
    return was_loaded


def known_keys() -> frozenset[str]:
    if not _loaded:
        reload()
    return frozenset(_texts)
