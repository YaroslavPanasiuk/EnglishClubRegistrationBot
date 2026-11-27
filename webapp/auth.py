"""Telegram Login Widget verification and session cookies.

The widget hands back a signed payload. Verification follows Telegram's rule:
build a newline-joined ``key=value`` string of every field except ``hash``, in
alphabetical order, and compare an HMAC-SHA256 of it -- keyed by the SHA256 of
the bot token -- against the ``hash`` field.

Three checks matter, and skipping any one of them makes the whole thing
decorative:

* the signature, or anyone could post ``?id=<an admin's id>`` and be let in;
* ``auth_date`` freshness, or a captured login URL works forever;
* membership of the admin list, or any Telegram user with a valid signature is
  an editor.

Sessions are a signed, timestamped cookie rather than server state, so the
container can restart without logging everyone out. The cookie carries only the
chat id, which is re-checked on every request -- revoking access locks someone
out immediately rather than when their cookie expires.

This is also where an invitation is claimed. A bot cannot turn @someone into a
chat id; the Bot API has no call for it. The login payload is the only place
the two arrive together, so a username invited from the web UI becomes a real
admin here, on their first sign-in, and the invitation is consumed.
"""

import hashlib
import hmac
import logging
import os
import time
from dataclasses import dataclass

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

import admins as admin_list
import configstore
from config import ADMIN_CHAT_IDS, BOT_TOKEN

logger = logging.getLogger(__name__)

SESSION_COOKIE = "ec_session"
#: How long a login stays valid before the widget has to be used again.
SESSION_MAX_AGE = 12 * 60 * 60
#: How old the widget's payload may be. The redirect is immediate, so this only
#: needs to cover a slow hop; a captured URL stops working quickly.
AUTH_DATE_MAX_AGE = 300

#: Fields the widget sends. Anything else in the query string is ignored rather
#: than folded into the check string, so an attacker cannot pad the payload.
WIDGET_FIELDS = (
    "auth_date",
    "first_name",
    "id",
    "last_name",
    "photo_url",
    "username",
)


class AuthError(Exception):
    """Login could not be verified. The message is safe to show a user."""


def env_admin_ids() -> frozenset[int]:
    """The ids from ADMIN_IDS, as *this* module sees them.

    The pages read the list through here rather than from ``config`` directly,
    so what the Доступи page shows and what the door actually checks can never
    be two different answers.
    """
    return ADMIN_CHAT_IDS


def all_admin_ids() -> frozenset[int]:
    return env_admin_ids() | admin_list.granted_ids()


def _is_admin(chat_id: int) -> bool:
    """Membership, including admins granted from the web UI.

    The granted list is read from the store on every call, which is what makes
    a revocation take effect on the revoked admin's next request.
    """
    return chat_id in env_admin_ids() or chat_id in admin_list.granted_ids()


@dataclass(frozen=True, slots=True)
class Admin:
    chat_id: int
    username: str
    first_name: str

    @property
    def display_name(self) -> str:
        return self.first_name or self.username or str(self.chat_id)


def _session_secret() -> str:
    """Key for signing session cookies.

    Derived from the bot token when SESSION_SECRET is unset, so the app works
    without extra configuration. It is a separate value from the token itself:
    a leaked session key must not be usable against the Telegram API.
    """
    configured = os.getenv("SESSION_SECRET")
    if configured:
        return configured
    if not BOT_TOKEN:
        raise AuthError("neither SESSION_SECRET nor BOT_TOKEN is configured")
    return hmac.new(
        BOT_TOKEN.encode(), b"english-club-config-session", hashlib.sha256
    ).hexdigest()


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(_session_secret(), salt="ec-config-session")


def verify_widget_payload(params: dict[str, str], *, now: float | None = None) -> Admin:
    """Check a Telegram Login Widget payload and return the admin it belongs to."""
    if not BOT_TOKEN:
        raise AuthError("BOT_TOKEN is not configured, so logins cannot be verified")

    received_hash = params.get("hash")
    if not received_hash:
        raise AuthError("Відповідь Telegram не містить підпису.")

    pairs = [f"{name}={params[name]}" for name in WIDGET_FIELDS if params.get(name)]
    if not pairs:
        raise AuthError("Відповідь Telegram порожня.")
    check_string = "\n".join(pairs)

    secret_key = hashlib.sha256(BOT_TOKEN.encode()).digest()
    expected = hmac.new(secret_key, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received_hash):
        logger.warning("rejected a login with a bad signature")
        raise AuthError("Підпис Telegram не підтверджено.")

    try:
        auth_date = int(params["auth_date"])
    except (KeyError, ValueError) as exc:
        raise AuthError("Некоректна дата входу.") from exc

    age = (time.time() if now is None else now) - auth_date
    if age > AUTH_DATE_MAX_AGE:
        raise AuthError("Термін дії входу вичерпано. Спробуйте ще раз.")
    if age < -AUTH_DATE_MAX_AGE:
        raise AuthError("Дата входу в майбутньому. Перевірте годинник.")

    try:
        chat_id = int(params["id"])
    except (KeyError, ValueError) as exc:
        raise AuthError("Некоректний ідентифікатор користувача.") from exc

    username = params.get("username", "")
    if not _may_sign_in(chat_id, username, params.get("first_name", "")):
        logger.warning("rejected a verified login from non-admin %s", chat_id)
        raise AuthError(
            "Цей акаунт не має доступу до налаштувань. Попросіть адміністратора "
            "додати ваш нік у Telegram."
        )

    admin = Admin(
        chat_id=chat_id,
        username=username,
        first_name=params.get("first_name", ""),
    )
    logger.info("admin %s signed in", admin.chat_id)
    return admin


def _may_sign_in(chat_id: int, username: str, first_name: str) -> bool:
    """Already an admin, or holding an invitation for this username."""
    if _is_admin(chat_id):
        return True
    try:
        return configstore.claim_invite(chat_id, username, first_name)
    except Exception:
        logger.exception("could not check the invitations for @%s", username)
        return False


def issue_session(admin: Admin) -> str:
    return _serializer().dumps({"id": admin.chat_id, "u": admin.username,
                                "n": admin.first_name})


def read_session(cookie: str | None) -> Admin | None:
    """Return the signed-in admin, or None.

    Admin membership is re-checked here rather than trusted from the cookie, so
    revoking someone's access takes effect on their next request.
    """
    if not cookie:
        return None
    try:
        data = _serializer().loads(cookie, max_age=SESSION_MAX_AGE)
    except SignatureExpired:
        return None
    except BadSignature:
        logger.warning("discarded a session cookie with an invalid signature")
        return None
    except AuthError:
        return None

    chat_id = data.get("id")
    if not isinstance(chat_id, int) or not _is_admin(chat_id):
        return None
    return Admin(chat_id=chat_id, username=data.get("u", ""), first_name=data.get("n", ""))


#: Lifetime of a form token. Long enough to write a message, short enough that
#: a token left in an abandoned tab stops working.
CSRF_MAX_AGE = 2 * 60 * 60


def _csrf_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(_session_secret(), salt="ec-config-csrf")


def issue_csrf(admin: Admin) -> str:
    """A token tying a form to the admin who was shown it.

    SameSite=Lax already stops a cross-site POST from carrying the session
    cookie, so this is a second lock on the same door -- cheap, and it means the
    write path does not depend on one cookie attribute being right.
    """
    return _csrf_serializer().dumps(admin.chat_id)


def csrf_is_valid(token: str | None, admin: Admin) -> bool:
    if not token:
        return False
    try:
        return _csrf_serializer().loads(token, max_age=CSRF_MAX_AGE) == admin.chat_id
    except (BadSignature, SignatureExpired, AuthError):
        return False


def sign_widget_payload(params: dict[str, str], bot_token: str) -> str:
    """Produce the hash Telegram would send. For tests and local development."""
    pairs = [f"{name}={params[name]}" for name in WIDGET_FIELDS if params.get(name)]
    secret_key = hashlib.sha256(bot_token.encode()).digest()
    return hmac.new(secret_key, "\n".join(pairs).encode(), hashlib.sha256).hexdigest()
