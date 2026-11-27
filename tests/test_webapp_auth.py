"""Login verification.

Each of these guards a way in. A login that is accepted without a valid
signature, without a freshness check, or without an admin-membership check is
not a login at all -- it is an open door with a form in front of it.
"""

import time

import pytest

from webapp import auth

TOKEN = "123456:TEST-TOKEN-abcdefghijklmnopqrstuvwxyz"
ADMIN = 388098248
OUTSIDER = 999999


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setattr(auth, "BOT_TOKEN", TOKEN)
    monkeypatch.setattr(auth, "ADMIN_CHAT_IDS", frozenset({ADMIN, 307268401}))
    monkeypatch.delenv("SESSION_SECRET", raising=False)


def payload(**overrides) -> dict[str, str]:
    data = {
        "id": str(ADMIN),
        "first_name": "Ярослав",
        "username": "yarosiuk",
        "auth_date": str(int(time.time())),
    }
    data.update({k: str(v) for k, v in overrides.items()})
    data["hash"] = auth.sign_widget_payload(data, TOKEN)
    return data


class TestSignature:
    def test_accepts_a_correctly_signed_payload(self):
        admin = auth.verify_widget_payload(payload())
        assert admin.chat_id == ADMIN
        assert admin.username == "yarosiuk"

    def test_rejects_a_missing_hash(self):
        data = payload()
        del data["hash"]
        with pytest.raises(auth.AuthError, match=r"(?i)підпис"):
            auth.verify_widget_payload(data)

    def test_rejects_a_wrong_hash(self):
        data = payload()
        data["hash"] = "0" * 64
        with pytest.raises(auth.AuthError, match=r"(?i)підпис"):
            auth.verify_widget_payload(data)

    def test_rejects_a_payload_signed_with_a_different_token(self):
        """A rotated token must invalidate anything signed with the old one."""
        data = {
            "id": str(ADMIN),
            "first_name": "Ярослав",
            "auth_date": str(int(time.time())),
        }
        data["hash"] = auth.sign_widget_payload(data, "999:OTHER-TOKEN")
        with pytest.raises(auth.AuthError, match=r"(?i)підпис"):
            auth.verify_widget_payload(data)

    def test_tampering_with_the_id_invalidates_the_signature(self):
        """The attack this exists to stop: claim an admin's id."""
        data = payload(id=OUTSIDER)
        data["id"] = str(ADMIN)  # same hash, different id
        with pytest.raises(auth.AuthError, match=r"(?i)підпис"):
            auth.verify_widget_payload(data)

    def test_tampering_with_the_auth_date_invalidates_the_signature(self):
        data = payload()
        data["auth_date"] = str(int(time.time()) + 10_000)
        with pytest.raises(auth.AuthError, match=r"(?i)підпис"):
            auth.verify_widget_payload(data)

    def test_extra_query_parameters_are_ignored_not_signed(self):
        """Padding the query string must not change the check string."""
        data = payload()
        data["next"] = "/config"
        data["utm_source"] = "whatever"
        assert auth.verify_widget_payload(data).chat_id == ADMIN

    def test_an_empty_payload_is_rejected(self):
        with pytest.raises(auth.AuthError):
            auth.verify_widget_payload({"hash": "0" * 64})

    def test_logins_cannot_be_verified_without_a_bot_token(self, monkeypatch):
        monkeypatch.setattr(auth, "BOT_TOKEN", None)
        with pytest.raises(auth.AuthError, match="BOT_TOKEN"):
            auth.verify_widget_payload(payload())


class TestFreshness:
    def test_rejects_a_stale_login(self):
        """Otherwise a captured login URL works forever."""
        old = int(time.time()) - auth.AUTH_DATE_MAX_AGE - 60
        with pytest.raises(auth.AuthError, match="Термін дії"):
            auth.verify_widget_payload(payload(auth_date=old))

    def test_accepts_a_login_just_inside_the_window(self):
        recent = int(time.time()) - auth.AUTH_DATE_MAX_AGE + 30
        assert auth.verify_widget_payload(payload(auth_date=recent)).chat_id == ADMIN

    def test_rejects_a_login_dated_in_the_future(self):
        ahead = int(time.time()) + auth.AUTH_DATE_MAX_AGE + 60
        with pytest.raises(auth.AuthError, match=r"(?i)майбутньому"):
            auth.verify_widget_payload(payload(auth_date=ahead))

    def test_rejects_a_non_numeric_auth_date(self):
        data = {"id": str(ADMIN), "first_name": "Я", "auth_date": "nope"}
        data["hash"] = auth.sign_widget_payload(data, TOKEN)
        with pytest.raises(auth.AuthError, match=r"(?i)дата"):
            auth.verify_widget_payload(data)


class TestAdminMembership:
    def test_rejects_a_verified_non_admin(self):
        """A valid Telegram signature is not authorisation."""
        with pytest.raises(auth.AuthError, match=r"(?i)доступу"):
            auth.verify_widget_payload(payload(id=OUTSIDER))

    def test_rejects_everyone_when_no_admins_are_configured(self, monkeypatch):
        monkeypatch.setattr(auth, "ADMIN_CHAT_IDS", frozenset())
        with pytest.raises(auth.AuthError, match=r"(?i)доступу"):
            auth.verify_widget_payload(payload())

    def test_rejects_a_non_numeric_id(self):
        data = {"id": "abc", "first_name": "Я", "auth_date": str(int(time.time()))}
        data["hash"] = auth.sign_widget_payload(data, TOKEN)
        with pytest.raises(auth.AuthError, match=r"(?i)ідентифікатор"):
            auth.verify_widget_payload(data)


class TestSessions:
    def test_a_session_round_trips(self):
        admin = auth.verify_widget_payload(payload())
        restored = auth.read_session(auth.issue_session(admin))
        assert restored.chat_id == admin.chat_id
        assert restored.username == admin.username

    def test_no_cookie_means_no_session(self):
        assert auth.read_session(None) is None
        assert auth.read_session("") is None

    def test_a_tampered_cookie_is_rejected(self):
        cookie = auth.issue_session(auth.verify_widget_payload(payload()))
        assert auth.read_session(cookie[:-4] + "AAAA") is None

    def test_an_unsigned_cookie_is_rejected(self):
        assert auth.read_session("eyJpZCI6IDM4ODA5ODI0OH0") is None

    def test_an_expired_cookie_is_rejected(self, monkeypatch):
        cookie = auth.issue_session(auth.verify_widget_payload(payload()))
        monkeypatch.setattr(auth, "SESSION_MAX_AGE", -1)
        assert auth.read_session(cookie) is None

    def test_revoking_admin_access_invalidates_an_existing_session(self, monkeypatch):
        """Removing someone from ADMIN_IDS must lock them out at once, not when
        their cookie happens to expire."""
        cookie = auth.issue_session(auth.verify_widget_payload(payload()))
        assert auth.read_session(cookie) is not None

        monkeypatch.setattr(auth, "ADMIN_CHAT_IDS", frozenset({307268401}))
        assert auth.read_session(cookie) is None

    def test_a_cookie_signed_with_another_secret_is_rejected(self, monkeypatch):
        monkeypatch.setenv("SESSION_SECRET", "secret-one")
        cookie = auth.issue_session(auth.Admin(ADMIN, "u", "n"))
        monkeypatch.setenv("SESSION_SECRET", "secret-two")
        assert auth.read_session(cookie) is None

    def test_rotating_the_bot_token_invalidates_sessions(self, monkeypatch):
        """The derived secret depends on the token, so a rotation signs everyone out."""
        cookie = auth.issue_session(auth.Admin(ADMIN, "u", "n"))
        monkeypatch.setattr(auth, "BOT_TOKEN", "999:A-DIFFERENT-TOKEN")
        assert auth.read_session(cookie) is None

    def test_the_session_secret_is_not_the_bot_token(self):
        """A leaked session key must not be usable against the Telegram API."""
        assert auth._session_secret() != TOKEN
        assert TOKEN not in auth._session_secret()

    def test_an_explicit_session_secret_is_preferred(self, monkeypatch):
        monkeypatch.setenv("SESSION_SECRET", "chosen-by-hand")
        assert auth._session_secret() == "chosen-by-hand"


class TestAdminDisplay:
    @pytest.mark.parametrize(
        "first,username,expected",
        [
            ("Ярослав", "yarosiuk", "Ярослав"),
            ("", "yarosiuk", "yarosiuk"),
            ("", "", "388098248"),
        ],
    )
    def test_display_name_falls_back_sensibly(self, first, username, expected):
        assert auth.Admin(ADMIN, username, first).display_name == expected
