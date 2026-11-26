"""Bot state that must outlive the process.

``REGISTRATION_IS_CLOSED`` used to be a module-level global, so /close_registration
silently reverted on the next crash, redeploy, or /restart_bot -- and the bot
restarts itself on command. It lives in the mounted data directory instead.
"""

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional, Union

logger = logging.getLogger(__name__)

STATE_PATH = Path("data/state.json")

DEFAULTS: Dict[str, Any] = {"registration_closed": False}


def _resolve(path: Optional[Union[str, Path]]) -> Path:
    return Path(path) if path is not None else STATE_PATH


def _load(path: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    resolved = _resolve(path)
    try:
        with open(resolved, encoding="UTF-8") as handle:
            stored = json.load(handle)
    except FileNotFoundError:
        return dict(DEFAULTS)
    except (json.JSONDecodeError, OSError) as exc:
        logger.error("could not read %s (%s); using defaults", resolved, exc)
        return dict(DEFAULTS)
    if not isinstance(stored, dict):
        logger.error("%s is not a JSON object; using defaults", resolved)
        return dict(DEFAULTS)
    state = dict(DEFAULTS)
    state.update(stored)
    return state


def _save(state: Dict[str, Any], path: Optional[Union[str, Path]] = None) -> None:
    resolved = _resolve(path)
    os.makedirs(resolved.parent, exist_ok=True)
    tmp = resolved.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="UTF-8") as handle:
        json.dump(state, handle, indent=2)
    os.replace(tmp, resolved)


def registration_is_closed(path: Optional[Union[str, Path]] = None) -> bool:
    return bool(_load(path).get("registration_closed", False))


def set_registration_closed(closed: bool, path: Optional[Union[str, Path]] = None) -> None:
    state = _load(path)
    state["registration_closed"] = bool(closed)
    _save(state, path)
    logger.info("registration is now %s", "closed" if closed else "open")
