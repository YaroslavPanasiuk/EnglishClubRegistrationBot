"""Who counts as an admin.

There are two sources and they are deliberately different in kind:

* ``ADMIN_IDS`` in ``.env`` -- set when the bot is deployed, not editable from
  the web, and therefore the way back in if the database is ever emptied by
  mistake or a grant goes wrong;
* the ``admins`` table in the config store -- granted from the web UI by
  inviting a username.

Every check goes through here so the bot and the web UI cannot drift into
disagreeing about who may do what. Both sources are read through their module
rather than copied into a local name at import time: a snapshot of
``ADMIN_CHAT_IDS`` taken when this module loaded is a second answer to a
question that must only have one. The store is read on each call rather than
cached: revoking someone's access has to take effect now, not at the next
restart, and these checks happen on admin actions only -- a handful per day,
against a local SQLite file.
"""

import logging

import config
import configstore

logger = logging.getLogger(__name__)


def granted_ids() -> frozenset[int]:
    """Admins added from the web UI. Empty if the store cannot be read."""
    try:
        return configstore.admin_ids()
    except Exception:
        # A broken store must not lock out the admins named in .env.
        logger.exception("could not read the granted admin list")
        return frozenset()


def all_ids() -> frozenset[int]:
    return config.ADMIN_CHAT_IDS | granted_ids()


def is_admin(chat_id: int | None) -> bool:
    if chat_id is None:
        return False
    return chat_id in config.ADMIN_CHAT_IDS or chat_id in granted_ids()


def is_from_env(chat_id: int) -> bool:
    """True for an id in ADMIN_IDS, which the web UI must not be able to revoke."""
    return chat_id in config.ADMIN_CHAT_IDS


def is_super_admin(chat_id: int) -> bool:
    return (
        config.SUPER_ADMIN_CHAT_ID is not None
        and chat_id == config.SUPER_ADMIN_CHAT_ID
    )
