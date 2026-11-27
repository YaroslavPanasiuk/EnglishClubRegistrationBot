"""Editing: the form, the review step, the save, and the revert.

The review step is a round trip through the browser, so the tests follow the
same path a person does -- post the form, read the proposed value back out of
the review page, post that -- rather than calling the store directly. A bug
that only appears when the draft crosses the wire (a newline eaten by an
attribute, a token that does not survive) is the kind this file exists to catch.
"""

import html
import re
import time

import pytest
from fastapi.testclient import TestClient

import configstore
import registry
import texts
from webapp import auth
from webapp.app import app

TOKEN = "123456:TEST-TOKEN-abcdefghijklmnopqrstuvwxyz"
ADMIN = 388098248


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
    seed["INTRODUCTION"] = "<b>Привіт!</b> English club."
    seed["MESSAGE_TO_SPAM"] = "Повідомлення для {0} людей: {1}"
    seed["ASK_NAME"] = "Як тебе звати?"
    seed["REGISTRATION_BUTTON"] = "Зареєструватись"
    seed["SCHEDULE_BUTTON"] = "Розклад"
    seed["COURSES"] = "1; 2; 3; Школяр"
    for key in registry.LIST_KEYS:
        seed.setdefault(key, "Перший; Другий")
    configstore.import_mapping(seed, "fixture")
    texts.reload()
    return db


@pytest.fixture
def client():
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
    assert client.get("/auth/telegram", params=data, follow_redirects=False).status_code == 303
    return client


def token_from(body: str) -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', body)
    assert match, "the form carries no token"
    return match.group(1)


def propose(client, key: str, value: str):
    """Post the editor form the way the browser does."""
    form = client.get(f"/edit/{key}").text
    return client.post(
        f"/edit/{key}",
        data={"value": value, "csrf": token_from(form)},
        follow_redirects=False,
    )


def proposed_value(review_body: str) -> str:
    """The draft the review page will submit, read back out of its hidden field."""
    match = re.search(r'<textarea name="value" hidden>\n(.*?)</textarea>',
                      review_body, re.DOTALL)
    assert match, "the review page carries no draft"
    return match.group(1)


def save(client, key: str, value: str):
    """The whole three-step path, as a person walks it."""
    review = propose(client, key, value)
    assert review.status_code == 200, review.text[:400]
    body = review.text
    return client.post(
        f"/save/{key}",
        data={"value": html.unescape(proposed_value(body)), "csrf": token_from(body)},
        follow_redirects=False,
    )


class TestTheEditorForm:
    def test_opens_with_the_current_value(self, signed_in):
        body = signed_in.get("/edit/ASK_NAME").text
        assert "Як тебе звати?" in body

    def test_names_the_field_in_ukrainian_and_explains_it(self, signed_in):
        body = signed_in.get("/edit/ASK_NAME").text
        field = registry.BY_KEY["ASK_NAME"]
        assert field.name_uk in body
        assert field.help_uk in body

    def test_spells_out_the_placeholders_a_template_needs(self, signed_in):
        body = signed_in.get("/edit/MESSAGE_TO_SPAM").text
        assert "{0}" in body and "{1}" in body

    def test_lists_the_tags_allowed_in_an_html_field(self, signed_in):
        body = signed_in.get("/edit/INTRODUCTION").text
        assert "tg-spoiler" in body

    def test_a_list_opens_with_one_option_per_line(self, signed_in):
        body = signed_in.get("/edit/COURSES").text
        assert "1\n2\n3\nШколяр" in body

    def test_a_button_gets_a_single_line_input(self, signed_in):
        body = signed_in.get("/edit/REGISTRATION_BUTTON").text
        assert 'class="edit__line"' in body
        assert "<textarea" not in body

    def test_an_unknown_key_is_a_404(self, signed_in):
        assert signed_in.get("/edit/NOT_A_KEY").status_code == 404

    def test_a_retired_key_cannot_be_edited(self, signed_in):
        retired = registry.deprecated_fields()[0]
        assert signed_in.get(f"/edit/{retired.key}").status_code == 404

    def test_the_list_page_links_to_the_editor(self, signed_in):
        assert 'href="/edit/ASK_NAME"' in signed_in.get("/").text


class TestTheReviewStep:
    def test_shows_both_the_old_and_the_new_value(self, signed_in):
        body = propose(signed_in, "ASK_NAME", "Як тебе звати, друже?").text
        assert "Як тебе звати?" in body
        assert "Як тебе звати, друже?" in body

    def test_writes_nothing_yet(self, signed_in):
        propose(signed_in, "ASK_NAME", "Ще не збережено")
        assert texts.get_text("ASK_NAME") == "Як тебе звати?"
        assert configstore.all_texts()["ASK_NAME"] == "Як тебе звати?"

    def test_previews_a_changed_list_as_a_keyboard(self, signed_in):
        body = propose(signed_in, "COURSES", "1\n2\n3\n4\nШколяр").text
        assert "keys__row" in body
        assert "4 варіантів" in body or "5 варіантів" in body

    def test_previews_changed_html_as_telegram_renders_it(self, signed_in):
        body = propose(signed_in, "INTRODUCTION", "<b>Вітаємо</b> в клубі").text
        assert "<b>Вітаємо</b>" in body

    def test_a_long_value_is_reviewed_as_a_diff_not_two_walls_of_text(self, signed_in):
        save(signed_in, "ASK_NAME", "перший\nдругий\nтретій\nчетвертий\nп'ятий\nшостий")
        body = propose(
            signed_in, "ASK_NAME",
            "перший\nдругий\nтретій\nЗМІНЕНО\nп'ятий\nшостий",
        ).text
        assert "diff__row--removed" in body
        assert "diff__row--added" in body
        assert "без змін" in body

    def test_a_one_line_value_is_reviewed_as_before_and_after(self, signed_in):
        body = propose(signed_in, "REGISTRATION_BUTTON", "Реєстрація").text
        assert "diff__row" not in body
        assert "Зареєструватись" in body and "Реєстрація" in body

    def test_an_unchanged_value_skips_the_review(self, signed_in):
        response = propose(signed_in, "ASK_NAME", "Як тебе звати?")
        assert response.status_code == 303
        assert response.headers["location"] == "/#ASK_NAME"

    def test_a_blocking_problem_returns_to_the_editor_with_the_draft(self, signed_in):
        response = propose(signed_in, "MESSAGE_TO_SPAM", "Загубив плейсхолдери")
        assert response.status_code == 200
        assert "Загубив плейсхолдери" in response.text
        assert "problem--error" in response.text
        assert "Зберегти" not in response.text

    def test_a_warning_reaches_the_review_without_blocking_it(self, signed_in):
        body = propose(signed_in, "ASK_NAME", "<b>жирний</b> текст").text
        assert "problem--warning" in body
        assert "Зберегти" in body

    def test_the_way_back_keeps_the_draft(self, signed_in):
        form = signed_in.get("/edit/ASK_NAME").text
        response = signed_in.post(
            "/edit/ASK_NAME",
            data={"value": "чернетка", "csrf": token_from(form), "back": "1"},
        )
        assert 'class="edit__area"' in response.text
        assert "чернетка" in response.text


class TestSaving:
    def test_the_new_value_reaches_the_store(self, signed_in):
        response = save(signed_in, "ASK_NAME", "Як тебе звати, друже?")
        assert response.status_code == 303
        assert configstore.all_texts()["ASK_NAME"] == "Як тебе звати, друже?"

    def test_the_bot_sees_it_without_a_restart(self, signed_in):
        """texts refreshes off config_version, which the save bumps."""
        before = configstore.config_version()
        save(signed_in, "ASK_NAME", "Нове питання")
        assert configstore.config_version() > before
        texts.refresh_if_stale()
        assert texts.get_text("ASK_NAME") == "Нове питання"

    def test_the_list_page_confirms_what_was_saved(self, signed_in):
        save(signed_in, "ASK_NAME", "Нове питання")
        body = signed_in.get("/?saved=ASK_NAME").text
        assert registry.BY_KEY["ASK_NAME"].name_uk in body
        assert "збережено" in body

    def test_a_multi_line_message_survives_the_round_trip(self, signed_in):
        """The draft crosses the browser twice; newlines must come back whole."""
        value = "Перший рядок\n\nТретій рядок\nЧетвертий"
        save(signed_in, "ASK_NAME", value)
        assert configstore.all_texts()["ASK_NAME"] == value

    def test_an_edited_list_is_stored_as_ordered_options(self, signed_in):
        save(signed_in, "COURSES", "Школяр\n1\n2")
        assert configstore.option_labels("COURSES") == ["Школяр", "1", "2"]

    def test_reordering_a_list_keeps_each_option_id(self, signed_in):
        """An inline keyboard already in a chat must still resolve correctly."""
        before = {label: oid for oid, label in configstore.all_options()["COURSES"]}
        save(signed_in, "COURSES", "Школяр\n3\n2\n1")
        after = {label: oid for oid, label in configstore.all_options()["COURSES"]}
        for label in ("1", "2", "3", "Школяр"):
            assert after[label] == before[label]

    def test_a_button_label_is_stored_without_surrounding_space(self, signed_in):
        save(signed_in, "REGISTRATION_BUTTON", "  Реєстрація  ")
        assert configstore.all_texts()["REGISTRATION_BUTTON"] == "Реєстрація"

    def test_the_change_is_recorded_against_the_admin_who_made_it(self, signed_in):
        save(signed_in, "ASK_NAME", "Нове питання")
        entry = configstore.audit_log(limit=1)[0]
        assert entry["key"] == "ASK_NAME"
        assert entry["changed_by"] == "yarosiuk"
        assert entry["old_value"] == "Як тебе звати?"
        assert entry["new_value"] == "Нове питання"

    def test_a_save_that_bypasses_the_review_is_still_validated(self, signed_in):
        """A stale tab or a hand-made POST must not be able to break the bot."""
        form = signed_in.get("/edit/MESSAGE_TO_SPAM").text
        response = signed_in.post(
            "/save/MESSAGE_TO_SPAM",
            data={"value": "без плейсхолдерів", "csrf": token_from(form)},
        )
        assert "problem--error" in response.text
        assert configstore.all_texts()["MESSAGE_TO_SPAM"] == "Повідомлення для {0} людей: {1}"


class TestReverting:
    def test_the_history_offers_a_way_back(self, signed_in):
        save(signed_in, "ASK_NAME", "Нове питання")
        entry = configstore.audit_log(limit=1)[0]
        assert f'/edit/ASK_NAME?revert={entry["id"]}' in signed_in.get("/history").text

    def test_a_revert_prefills_the_editor_with_the_old_value(self, signed_in):
        save(signed_in, "ASK_NAME", "Нове питання")
        entry = configstore.audit_log(limit=1)[0]
        body = signed_in.get(f"/edit/ASK_NAME?revert={entry['id']}").text
        assert "Як тебе звати?" in body
        assert "Повертаємо значення" in body

    def test_reverting_a_list_shows_its_options_one_per_line(self, signed_in):
        save(signed_in, "COURSES", "Школяр\n1")
        entry = configstore.audit_log(limit=1)[0]
        body = signed_in.get(f"/edit/COURSES?revert={entry['id']}").text
        assert "1\n2\n3\nШколяр" in body

    def test_a_revert_goes_through_the_same_review_and_save(self, signed_in):
        save(signed_in, "ASK_NAME", "Нове питання")
        save(signed_in, "ASK_NAME", "Як тебе звати?")
        assert configstore.all_texts()["ASK_NAME"] == "Як тебе звати?"
        assert len(configstore.audit_log()) >= 2

    def test_a_revert_id_from_another_field_is_refused(self, signed_in):
        save(signed_in, "ASK_NAME", "Нове питання")
        entry = configstore.audit_log(limit=1)[0]
        assert signed_in.get(f"/edit/COURSES?revert={entry['id']}").status_code == 404

    def test_an_unknown_revert_id_is_a_404(self, signed_in):
        assert signed_in.get("/edit/ASK_NAME?revert=99999").status_code == 404


class TestTheCommandsPage:
    def test_lists_every_command_the_bot_answers(self, signed_in):
        body = signed_in.get("/commands").text
        for command in registry.COMMANDS:
            assert command.slash in body, f"{command.slash} is missing"

    def test_explains_each_one(self, signed_in):
        body = signed_in.get("/commands").text
        for command in registry.COMMANDS:
            assert command.summary_uk in body
            assert command.detail_uk[:60] in body

    def test_separates_the_admin_commands_from_the_public_ones(self, signed_in):
        body = signed_in.get("/commands").text
        admin_at = body.index("Команди для адміністраторів")
        public_at = body.index("Команди, доступні всім")
        assert admin_at < body.index("/spam_message") < public_at
        assert public_at < body.index("/restart_registration")

    def test_warns_about_the_commands_that_destroy_or_send(self, signed_in):
        body = signed_in.get("/commands").text
        for name in ("restart_registration", "spam_message"):
            assert registry.BY_COMMAND[name].caution_uk in body
        assert "command__caution" in body

    def test_says_how_many_admins_can_use_them(self, signed_in):
        """Counted from the same list the login check uses, not from .env twice."""
        assert str(len(auth.all_admin_ids())) in signed_in.get("/commands").text

    def test_is_reachable_from_every_page(self, signed_in):
        for path in ("/", "/history", "/edit/ASK_NAME"):
            assert 'href="/commands"' in signed_in.get(path).text

    def test_offers_no_way_to_edit_the_list(self, signed_in):
        """Commands live in the bot's code; the page must not imply otherwise."""
        body = signed_in.get("/commands").text
        assert "<form" not in body
        assert "/edit/" not in body


class TestTheHistoryReadsAsProse:
    def test_a_list_change_shows_its_options_not_a_json_array(self, signed_in):
        save(signed_in, "COURSES", "Школяр\n1\n2")
        body = signed_in.get("/history").text
        assert "[&#34;" not in body and '["' not in body
        assert "Школяр · 1 · 2" in body

    def test_a_first_ever_write_offers_no_revert(self, signed_in):
        """There is nothing to go back to, so the link must not be offered."""
        configstore.set_text("ASK_NAME", "значення", "fixture", None)
        configstore.set_text("BRAND_NEW", "перше значення", "fixture")
        entry = next(e for e in configstore.audit_log() if e["key"] == "BRAND_NEW")
        assert entry["old_value"] is None
        body = signed_in.get("/history").text
        assert "перше значення" in body
        assert f"revert={entry['id']}" not in body

    def test_a_key_the_registry_does_not_know_is_still_listed(self, signed_in):
        """An old key left in the store must not make the page unreadable."""
        configstore.set_text("LEFTOVER_KEY", "щось", "fixture")
        body = signed_in.get("/history").text
        assert "LEFTOVER_KEY" in body and "щось" in body


class TestWriteAuthorisation:
    @pytest.mark.parametrize("path", ["/edit/ASK_NAME", "/save/ASK_NAME"])
    def test_an_anonymous_post_is_turned_away(self, client, path):
        response = client.post(path, data={"value": "x", "csrf": "y"},
                               follow_redirects=False)
        assert response.status_code == 307
        assert configstore.all_texts()["ASK_NAME"] == "Як тебе звати?"

    def test_a_post_without_a_token_is_refused(self, signed_in):
        response = signed_in.post("/save/ASK_NAME", data={"value": "зламано"})
        assert response.status_code == 400
        assert configstore.all_texts()["ASK_NAME"] == "Як тебе звати?"

    def test_a_token_signed_for_someone_else_is_refused(self, signed_in):
        other = auth.issue_csrf(auth.Admin(chat_id=999, username="x", first_name="x"))
        response = signed_in.post("/save/ASK_NAME",
                                  data={"value": "зламано", "csrf": other})
        assert response.status_code == 400
        assert configstore.all_texts()["ASK_NAME"] == "Як тебе звати?"

    def test_an_expired_token_is_refused(self, signed_in, monkeypatch):
        form = signed_in.get("/edit/ASK_NAME").text
        monkeypatch.setattr(auth, "CSRF_MAX_AGE", -1)
        response = signed_in.post(
            "/save/ASK_NAME", data={"value": "зламано", "csrf": token_from(form)}
        )
        assert response.status_code == 400

    def test_the_editor_is_not_shown_to_a_signed_out_visitor(self, client):
        assert client.get("/edit/ASK_NAME", follow_redirects=False).status_code == 307
