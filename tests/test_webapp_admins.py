"""The Доступи page, and the login path that turns an invitation into access.

Granting admin access is the most consequential thing this UI can do, so the
tests are weighted towards refusals: a valid Telegram signature from an
uninvited account, an invitation claimed by the wrong username, a revoked
admin whose cookie is still in their browser.
"""

import re
import time
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient

import configstore
import registry
import texts
from webapp import auth
from webapp.app import app

TOKEN = "123456:TEST-TOKEN-abcdefghijklmnopqrstuvwxyz"
ADMIN = 388098248
GUEST = 555000555


@pytest.fixture(autouse=True)
def environment(tmp_path, monkeypatch):
    db = tmp_path / "config.sqlite3"
    monkeypatch.setattr(configstore, "DB_PATH", db)
    monkeypatch.setattr(texts, "TEXTS_PATH", tmp_path / "texts.json")
    monkeypatch.setattr(texts, "_texts", {})
    monkeypatch.setattr(texts, "_options", {})
    monkeypatch.setattr(texts, "_loaded", False)
    monkeypatch.setattr(texts, "_version", None)
    monkeypatch.setattr(auth, "BOT_TOKEN", TOKEN)
    monkeypatch.setattr(auth, "ADMIN_CHAT_IDS", frozenset({ADMIN}))
    monkeypatch.setenv("BOT_USERNAME", "EnglishClubTestBot")
    monkeypatch.delenv("SESSION_SECRET", raising=False)

    seed = {f.key: f"значення {f.key}" for f in registry.FIELDS}
    for key in registry.LIST_KEYS:
        seed[key] = "Перший; Другий"
    configstore.import_mapping(seed, "fixture")
    texts.reload()
    return db


@pytest.fixture
def client():
    return TestClient(app, base_url="https://testserver")


def login(client, chat_id, username="", first_name="Хтось"):
    data = {"id": str(chat_id), "first_name": first_name,
            "auth_date": str(int(time.time()))}
    if username:
        data["username"] = username
    data["hash"] = auth.sign_widget_payload(data, TOKEN)
    return client.get("/auth/telegram", params=data, follow_redirects=False)


@pytest.fixture
def signed_in(client):
    assert login(client, ADMIN, "yarosiuk", "Ярослав").status_code == 303
    return client


def token_from(body: str) -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', body)
    assert match, "the form carries no token"
    return match.group(1)


def invite(client, username: str):
    page = client.get("/admins").text
    return client.post(
        "/admins/invite",
        data={"username": username, "csrf": token_from(page)},
        follow_redirects=False,
    )


class TestThePage:
    def test_lists_the_admins_from_the_env_file(self, signed_in):
        body = signed_in.get("/admins").text
        assert str(ADMIN) in body
        assert ".env" in body

    def test_says_the_env_admins_cannot_be_removed_here(self, signed_in):
        body = signed_in.get("/admins").text
        assert "ADMIN_IDS" in body
        assert body.count("Забрати доступ") == 0

    def test_explains_why_access_is_not_immediate(self, signed_in):
        """The waiting-for-first-login rule is the whole mental model."""
        body = signed_in.get("/admins").text
        assert "вперше ввійде" in body or "перший вхід" in body

    def test_is_reachable_from_the_other_pages(self, signed_in):
        for path in ("/", "/commands", "/history"):
            assert 'href="/admins"' in signed_in.get(path).text


class TestInviting:
    def test_an_invited_username_is_listed_as_waiting(self, signed_in):
        invite(signed_in, "@olha_k")
        body = signed_in.get("/admins").text
        assert "@olha_k" in body
        assert "ще не входили" in body

    def test_the_forms_people_paste_are_accepted(self, signed_in):
        invite(signed_in, "  https://t.me/Olha_K  ")
        assert [i["username"] for i in configstore.admin_invites()] == ["olha_k"]

    def test_an_invitation_grants_nothing_yet(self, signed_in):
        invite(signed_in, "olha_k")
        assert configstore.admin_ids() == frozenset()

    def test_who_invited_whom_is_shown(self, signed_in):
        invite(signed_in, "olha_k")
        assert "yarosiuk" in signed_in.get("/admins").text

    def test_a_name_that_is_not_a_username_is_refused(self, signed_in):
        response = invite(signed_in, "Оля Коваль")
        assert response.status_code == 200
        assert "problem--error" in response.text
        assert configstore.admin_invites() == []

    def test_an_empty_form_is_refused(self, signed_in):
        response = invite(signed_in, "   ")
        assert "problem--error" in response.text
        assert configstore.admin_invites() == []

    def test_the_rejected_value_is_kept_in_the_form(self, signed_in):
        assert "Оля Коваль" in invite(signed_in, "Оля Коваль").text

    def test_inviting_the_same_person_twice_says_so(self, signed_in):
        invite(signed_in, "olha_k")
        response = invite(signed_in, "@OLHA_K")
        assert "problem--error" in response.text
        assert len(configstore.admin_invites()) == 1

    def test_inviting_someone_who_already_has_access_says_so(self, signed_in):
        invite(signed_in, "olha_k")
        configstore.claim_invite(GUEST, "olha_k")
        response = invite(signed_in, "olha_k")
        assert "problem--error" in response.text
        assert "уже має доступ" in response.text


class TestTheFirstLogin:
    def test_an_invited_person_gets_in_and_keeps_access(self, signed_in, client):
        invite(signed_in, "olha_k")
        guest = TestClient(app, base_url="https://testserver")
        assert login(guest, GUEST, "Olha_K", "Оля").status_code == 303
        assert guest.get("/").status_code == 200
        assert configstore.admin_ids() == frozenset({GUEST})

    def test_their_invitation_is_used_up(self, signed_in):
        invite(signed_in, "olha_k")
        guest = TestClient(app, base_url="https://testserver")
        login(guest, GUEST, "olha_k")
        assert configstore.admin_invites() == []

    def test_a_second_account_cannot_reuse_the_username(self, signed_in):
        """A username can be released and taken by somebody else."""
        invite(signed_in, "olha_k")
        first = TestClient(app, base_url="https://testserver")
        login(first, GUEST, "olha_k")
        second = TestClient(app, base_url="https://testserver")
        assert login(second, 999111999, "olha_k").status_code == 303
        assert second.get("/", follow_redirects=False).status_code == 307
        assert configstore.admin_ids() == frozenset({GUEST})

    def test_an_uninvited_account_with_a_valid_signature_is_refused(self, client):
        response = login(client, GUEST, "stranger")
        assert "/login?error=" in response.headers["location"]
        assert client.get("/", follow_redirects=False).status_code == 307
        assert configstore.admin_ids() == frozenset()

    def test_a_different_username_does_not_claim_the_invitation(self, signed_in):
        invite(signed_in, "olha_k")
        other = TestClient(app, base_url="https://testserver")
        assert "/login?error=" in login(other, GUEST, "petro").headers["location"]
        assert len(configstore.admin_invites()) == 1

    def test_an_account_with_no_username_cannot_claim_anything(self, signed_in):
        invite(signed_in, "olha_k")
        other = TestClient(app, base_url="https://testserver")
        assert "/login?error=" in login(other, GUEST).headers["location"]
        assert len(configstore.admin_invites()) == 1

    def test_the_refusal_says_what_to_do(self, client):
        """An uninvited person should learn what to ask for, not just "no"."""
        response = login(client, GUEST, "stranger")
        message = unquote(response.headers["location"].split("error=", 1)[1])
        assert "додати ваш нік" in message
        assert message in client.get(response.headers["location"]).text


class TestRevoking:
    def test_access_can_be_taken_back(self, signed_in):
        invite(signed_in, "olha_k")
        configstore.claim_invite(GUEST, "olha_k")
        page = signed_in.get("/admins").text
        assert "Забрати доступ" in page
        signed_in.post("/admins/revoke",
                       data={"chat_id": str(GUEST), "csrf": token_from(page)})
        assert configstore.admin_ids() == frozenset()

    def test_a_revoked_admin_is_locked_out_on_their_next_request(self, signed_in):
        """Their cookie is still valid; membership is what stopped being true."""
        invite(signed_in, "olha_k")
        guest = TestClient(app, base_url="https://testserver")
        login(guest, GUEST, "olha_k")
        assert guest.get("/").status_code == 200

        configstore.revoke_admin(GUEST, "yarosiuk")
        assert guest.get("/", follow_redirects=False).status_code == 307

    def test_an_unused_invitation_can_be_cancelled(self, signed_in):
        invite(signed_in, "olha_k")
        page = signed_in.get("/admins").text
        signed_in.post("/admins/revoke",
                       data={"username": "olha_k", "csrf": token_from(page)})
        assert configstore.admin_invites() == []

    def test_you_cannot_lock_yourself_out(self, signed_in):
        page = signed_in.get("/admins").text
        response = signed_in.post(
            "/admins/revoke", data={"chat_id": str(ADMIN), "csrf": token_from(page)}
        )
        assert "problem--error" in response.text
        assert signed_in.get("/").status_code == 200

    def test_an_env_admin_cannot_be_revoked_from_the_web(self, signed_in, monkeypatch):
        """Pretending to would show a revocation the next request undoes."""
        monkeypatch.setattr(auth, "ADMIN_CHAT_IDS", frozenset({ADMIN, 307268401}))
        page = signed_in.get("/admins").text
        response = signed_in.post(
            "/admins/revoke", data={"chat_id": "307268401", "csrf": token_from(page)}
        )
        assert "problem--error" in response.text
        assert ".env" in response.text

    def test_access_changes_read_as_access_in_the_history(self, signed_in):
        """__admins__ is a storage detail, not something to show a reader."""
        invite(signed_in, "olha_k")
        body = signed_in.get("/history").text
        assert "Доступи" in body
        assert configstore.ADMIN_AUDIT_KEY not in body
        assert "revert=" not in body.split("Доступи")[1].split("</li>")[0]

    def test_revoking_is_recorded_in_the_history(self, signed_in):
        invite(signed_in, "olha_k")
        configstore.claim_invite(GUEST, "olha_k")
        page = signed_in.get("/admins").text
        signed_in.post("/admins/revoke",
                       data={"chat_id": str(GUEST), "csrf": token_from(page)})
        assert "olha_k" in signed_in.get("/history").text


class TestOnlyAdminsMayGrant:
    @pytest.mark.parametrize("path", ["/admins/invite", "/admins/revoke"])
    def test_an_anonymous_post_cannot_grant_access(self, client, path):
        response = client.post(path, data={"username": "olha_k", "chat_id": "1",
                                           "csrf": "forged"},
                               follow_redirects=False)
        assert response.status_code == 307
        assert configstore.admin_invites() == []
        assert configstore.admin_ids() == frozenset()

    @pytest.mark.parametrize("path", ["/admins/invite", "/admins/revoke"])
    def test_a_post_without_a_valid_token_is_refused(self, signed_in, path):
        response = signed_in.post(path, data={"username": "olha_k", "chat_id": "1"})
        assert response.status_code == 400
        assert configstore.admin_invites() == []

    def test_a_token_signed_for_someone_else_is_refused(self, signed_in):
        other = auth.issue_csrf(auth.Admin(chat_id=999, username="x", first_name="x"))
        response = signed_in.post("/admins/invite",
                                  data={"username": "olha_k", "csrf": other})
        assert response.status_code == 400
        assert configstore.admin_invites() == []

    def test_the_page_itself_needs_a_session(self, client):
        assert client.get("/admins", follow_redirects=False).status_code == 307
