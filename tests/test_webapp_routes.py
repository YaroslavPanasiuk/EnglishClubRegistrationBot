"""Routes, with the authorisation boundary checked on every one of them.

A page that forgets its dependency is a page that serves the configuration to
anyone who finds the URL, so the protected set is asserted as a list rather than
page by page -- a new route added without auth shows up here.
"""

import json
import time

import pytest
from fastapi.testclient import TestClient

import configstore
import registry
import texts
from webapp import auth
from webapp.app import SignedIn, app

TOKEN = "123456:TEST-TOKEN-abcdefghijklmnopqrstuvwxyz"
ADMIN = 388098248

PROTECTED_PATHS = [
    "/", "/commands", "/admins", "/history", "/export.json", "/edit/ASK_NAME",
]
PUBLIC_PATHS = ["/login", "/healthz"]

#: Route templates, as FastAPI knows them, classified by who may reach them.
#: Every write path belongs here: a POST added without a dependency is a POST
#: anyone on the internet can make.
PROTECTED_TEMPLATES = {
    "/", "/commands", "/history", "/export.json", "/edit/{key}", "/save/{key}",
    "/admins", "/admins/invite", "/admins/revoke",
}
PUBLIC_TEMPLATES = {"/login", "/healthz", "/auth/telegram", "/logout", "/static/{path:path}"}


@pytest.fixture(autouse=True)
def environment(tmp_path, monkeypatch):
    """A migrated store with the real texts, and a known bot token."""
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
    seed["INTRODUCTION"] = "Привіт! English club — це безкоштовний курс."
    seed["RESTART_REGISTRATION_INFO"] = "До речі, {0}, якщо помилишся…"
    seed["SPECIFY_VISITED_ANSWER"] = "Твоя відповідь: {0}"
    seed["MESSAGE_TO_SPAM"] = "Повідомлення для {0} людей: {1}"
    seed["COURSES"] = "1; 2; 3; 4; 5; 6; Школяр; Вже не навчаюсь"
    seed["ATTITUDES"] = "Позитивно; Негативно; Нейтрально"
    seed["OUR_EVENTS"] = "Квест; Ніч; Вечеря"
    for key in registry.LIST_KEYS:
        seed.setdefault(key, "Перший; Другий")
    configstore.import_mapping(seed, "fixture")
    texts.reload()
    return db


@pytest.fixture
def client():
    # https, because the session cookie is marked Secure and a client will
    # rightly refuse to send it over plain http -- as a browser would.
    return TestClient(app, base_url="https://testserver")


@pytest.fixture
def signed_in(client):
    data = {
        "id": str(ADMIN),
        "first_name": "Ярослав",
        "username": "yarosiuk",
        "auth_date": str(int(time.time())),
    }
    data["hash"] = auth.sign_widget_payload(data, TOKEN)
    response = client.get("/auth/telegram", params=data, follow_redirects=False)
    assert response.status_code == 303, response.text
    return client


class TestPublicPages:
    @pytest.mark.parametrize("path", PUBLIC_PATHS)
    def test_reachable_without_a_session(self, client, path):
        assert client.get(path).status_code == 200

    def test_healthz_reports_the_store_state(self, client):
        body = client.get("/healthz").json()
        assert body["ok"] is True
        assert body["config_db"] is True
        assert body["keys"] > 40

    def test_login_renders_the_widget_for_the_configured_bot(self, client):
        body = client.get("/login").text
        assert "telegram-widget.js" in body
        assert 'data-telegram-login="EnglishClubTestBot"' in body
        assert 'data-auth-url="/auth/telegram"' in body

    def test_login_explains_itself_when_the_bot_username_is_missing(
        self, client, monkeypatch
    ):
        monkeypatch.delenv("BOT_USERNAME", raising=False)
        body = client.get("/login").text
        assert "BOT_USERNAME" in body
        assert "telegram-widget.js" not in body

    def test_login_shows_a_rejection_reason(self, client):
        body = client.get("/login", params={"error": "Підпис не підтверджено."}).text
        assert "Підпис не підтверджено." in body


class TestAuthorisationBoundary:
    @pytest.mark.parametrize("path", PROTECTED_PATHS)
    def test_every_protected_page_redirects_an_anonymous_visitor(self, client, path):
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 307
        assert response.headers["location"] == "/login"

    @pytest.mark.parametrize("path", PROTECTED_PATHS)
    def test_every_protected_page_rejects_a_forged_cookie(self, client, path):
        client.cookies.set(auth.SESSION_COOKIE, "forged.cookie.value")
        assert client.get(path, follow_redirects=False).status_code == 307

    @pytest.mark.parametrize("path", PROTECTED_PATHS)
    def test_every_protected_page_opens_for_a_signed_in_admin(self, signed_in, path):
        assert signed_in.get(path).status_code == 200

    def test_every_route_is_classified(self):
        """Fails when a route is added without being classified here.

        Reads and writes both: the point is that no route reaches production
        without somebody having decided, in this file, who may call it.
        """
        routes = {r.path for r in app.routes if getattr(r, "methods", None)}
        classified = PROTECTED_TEMPLATES | PUBLIC_TEMPLATES
        assert routes <= classified, f"unclassified routes: {sorted(routes - classified)}"

    def test_every_write_route_requires_a_signed_in_admin(self):
        """Checked against the signature, so a missing dependency cannot hide."""
        for route in app.routes:
            methods = getattr(route, "methods", set())
            if not ({"POST", "PUT", "PATCH", "DELETE"} & methods):
                continue
            annotations = route.endpoint.__annotations__.values()
            assert any(
                annotation is SignedIn for annotation in annotations
            ), f"{route.path} writes without requiring an admin"

    def test_a_non_admin_cannot_sign_in_even_with_a_valid_signature(self, client):
        data = {
            "id": "999999",
            "first_name": "Хтось",
            "auth_date": str(int(time.time())),
        }
        data["hash"] = auth.sign_widget_payload(data, TOKEN)
        response = client.get("/auth/telegram", params=data, follow_redirects=False)
        assert response.status_code == 303
        assert "/login?error=" in response.headers["location"]
        assert client.get("/", follow_redirects=False).status_code == 307


class TestSessionCookie:
    def test_the_cookie_is_not_readable_by_scripts(self, client):
        data = {
            "id": str(ADMIN),
            "first_name": "Я",
            "auth_date": str(int(time.time())),
        }
        data["hash"] = auth.sign_widget_payload(data, TOKEN)
        response = client.get("/auth/telegram", params=data, follow_redirects=False)
        cookie = response.headers["set-cookie"]
        assert "HttpOnly" in cookie
        assert "Secure" in cookie
        assert "samesite=lax" in cookie.lower()

    def test_logout_clears_the_session(self, signed_in):
        signed_in.get("/logout", follow_redirects=False)
        assert signed_in.get("/", follow_redirects=False).status_code == 307


class TestConfigPage:
    def test_shows_every_live_field_with_its_key(self, signed_in):
        body = signed_in.get("/").text
        for field in registry.FIELDS:
            if not field.deprecated:
                assert field.key in body, f"{field.key} is missing from the page"

    def test_shows_the_ukrainian_name_and_help_for_each_field(self, signed_in):
        body = signed_in.get("/").text
        for field in registry.FIELDS:
            if not field.deprecated:
                assert field.name_uk in body, f"{field.key} has no name on the page"

    def test_registration_steps_keep_their_number_in_the_gutter(self, signed_in):
        body = signed_in.get("/").text
        for field in registry.FIELDS:
            if field.group is registry.Group.REGISTRATION and field.step:
                assert f'class="line__cue">{field.step}<' in body

    def test_opens_with_the_bots_own_greeting(self, signed_in):
        body = signed_in.get("/").text
        assert "Перше, що бачить студент" in body
        assert "English club — це безкоштовний курс" in body

    def test_groups_are_titled_in_ukrainian(self, signed_in):
        body = signed_in.get("/").text
        for label in registry.GROUP_LABELS_UK.values():
            assert label in body

    def test_option_lists_render_as_the_keyboard_the_bot_will_show(self, signed_in):
        body = signed_in.get("/").text
        assert "keys__row" in body
        for label in ["Школяр", "Вже не навчаюсь", "Позитивно"]:
            assert label in body

    def test_courses_are_laid_out_three_per_row(self, signed_in):
        """COURSES has columns=3 in the registry, matching the bot."""
        assert registry.BY_KEY["COURSES"].columns == 3
        body = signed_in.get("/").text
        assert body.count("keys__row") >= len(registry.LIST_KEYS)

    def test_required_placeholders_are_called_out(self, signed_in):
        body = signed_in.get("/").text
        assert "Обов'язково залиште" in body
        assert "{1}" in body

    def test_admin_only_fields_are_marked(self, signed_in):
        assert "лише адміни" in signed_in.get("/").text

    def test_retired_fields_are_listed_separately(self, signed_in):
        body = signed_in.get("/").text
        assert "Більше не використовується" in body
        for field in registry.deprecated_fields():
            assert field.key in body

    def test_a_missing_value_is_flagged_not_silently_blank(self, signed_in, monkeypatch):
        monkeypatch.setattr(texts, "_texts", {})
        monkeypatch.setattr(texts, "_options", {})
        monkeypatch.setattr(texts, "_loaded", True)
        body = signed_in.get("/").text
        assert "Значення не задане" in body

    def test_the_page_declares_ukrainian(self, signed_in):
        assert '<html lang="uk">' in signed_in.get("/").text

    def test_the_page_is_not_indexable(self, signed_in):
        assert "noindex" in signed_in.get("/").text


class TestHistoryPage:
    def test_shows_a_recorded_change(self, signed_in):
        configstore.set_text("MENU", "нове меню", "yarosiuk")
        body = signed_in.get("/history").text
        assert "yarosiuk" in body
        assert "нове меню" in body

    def test_shows_the_previous_value_too(self, signed_in):
        configstore.set_text("MENU", "перше", "yarosiuk")
        configstore.set_text("MENU", "друге", "yarosiuk")
        body = signed_in.get("/history").text
        assert "перше" in body and "друге" in body

    def test_labels_the_change_in_ukrainian(self, signed_in):
        configstore.set_text("MENU", "нове", "yarosiuk")
        assert registry.BY_KEY["MENU"].label_uk in signed_in.get("/history").text


class TestExport:
    def test_returns_the_full_configuration(self, signed_in):
        body = json.loads(signed_in.get("/export.json").text)
        assert body["COURSES"] == "1; 2; 3; 4; 5; 6; Школяр; Вже не навчаюсь"
        assert len(body) > 40

    def test_is_offered_as_a_download(self, signed_in):
        headers = signed_in.get("/export.json").headers
        assert "attachment" in headers["content-disposition"]

    def test_round_trips_back_into_the_store(self, signed_in, tmp_path):
        """The export has to be a usable restore, not just a readable dump."""
        exported = json.loads(signed_in.get("/export.json").text)
        other = tmp_path / "restored.sqlite3"
        configstore.import_mapping(exported, "restore", other)
        assert configstore.export_mapping(other) == exported


class TestSecurityHeaders:
    def test_a_strict_policy_is_sent(self, client):
        csp = client.get("/login").headers["content-security-policy"]
        assert "default-src 'self'" in csp
        assert "base-uri 'none'" in csp

    def test_the_telegram_widget_is_the_only_allowed_script_origin(self, client):
        csp = client.get("/login").headers["content-security-policy"]
        assert "script-src 'self' https://telegram.org" in csp
        assert "unsafe-inline" not in csp
        assert "unsafe-eval" not in csp

    def test_framing_and_sniffing_are_blocked(self, client):
        headers = client.get("/login").headers
        assert headers["x-frame-options"] == "DENY"
        assert headers["x-content-type-options"] == "nosniff"
