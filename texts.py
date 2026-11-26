"""In-memory store for the bot's user-facing strings.

Every string the bot says lives in the spreadsheet, is mirrored to
``data/texts.json`` by the startup sync, and is read from here.

The file used to be opened and JSON-parsed on *every* ``get_text`` call --
building the main menu alone cost seven reads, on every menu display. It is now
parsed once into a module-level dict; call ``reload()`` after rewriting the file.
"""

import json
import logging
import os
from pathlib import Path
from typing import Dict, List, Mapping, Optional

logger = logging.getLogger(__name__)

TEXTS_PATH = Path("data/texts.json")

#: Strings the code needs that are not yet in the spreadsheet.
#:
#: The spreadsheet stays the source of truth: anything defined there wins. These
#: exist only so a newly added string does not surface as a "[KEY]" placeholder
#: in chat before someone adds the row. Add the row, and the fallback is
#: ignored -- these two are placeholder wording and want a native review.
FALLBACKS: Dict[str, str] = {
    "INVALID_PHONE": (
        "Не вдалося розпізнати номер телефону. "
        "Введи його у форматі 380XXXXXXXXX або 0XXXXXXXXX."
    ),
    "UNEXPECTED_ERROR": (
        "Щось пішло не так. Спробуй ще раз або звернись до організаторів."
    ),
}

_texts: Dict[str, str] = {}
_loaded = False


def reload(path: Optional[Path] = None) -> bool:
    """Re-read the texts file into the cache. Returns True if anything loaded.

    A missing or corrupt file leaves the previous cache in place: a failed
    spreadsheet sync should degrade to stale strings, never to no strings.

    ``path`` defaults to TEXTS_PATH, looked up at call time so that reassigning
    the module constant (tests, or a future --data-dir flag) actually takes
    effect. A default argument would have frozen it at import.
    """
    global _loaded
    path = Path(path) if path is not None else TEXTS_PATH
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
    _loaded = True
    logger.info("loaded %d texts from %s", len(_texts), path)
    return bool(_texts)


def save(mapping: Mapping[str, str], path: Optional[Path] = None) -> None:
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


def get_list(key: str) -> List[str]:
    """Split a multiple-choice cell into its options.

    Option sets (universities, courses, English levels, ...) are stored as a
    single cell separated by ``"; "``. Blank entries are dropped so a trailing
    separator in the spreadsheet cannot produce an empty button.
    """
    raw = get_text(key)
    return [part.strip() for part in raw.split(";") if part.strip()]


def known_keys() -> frozenset[str]:
    if not _loaded:
        reload()
    return frozenset(_texts)
