"""Handler tests driven with lightweight fakes and asyncio.run.

These exercise the conversation paths that are easy to break: retrying a
rejected name or phone number, and typing where a button was expected.
"""

import asyncio

import pytest

import main
import texts


def run(coro):
    return asyncio.run(coro)


class FakeBot:
    def __init__(self):
        self.sent = []
        self.copied = []
        self.markups = []

    async def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text))
        if kwargs.get("reply_markup") is not None:
            self.markups.append(kwargs["reply_markup"])

    async def copy_message(self, chat_id, from_chat_id, message_id):
        self.copied.append(chat_id)


class FakeUser:
    def __init__(self, username="tguser"):
        self.username = username


class FakeMessage:
    def __init__(self, text, username="tguser"):
        self.text = text
        self.message_id = 1
        self.from_user = FakeUser(username)
        self.replies = []

    async def reply_text(self, text, **kwargs):
        self.replies.append(text)


class FakeChat:
    def __init__(self, chat_id=42):
        self.id = chat_id


class FakeUpdate:
    def __init__(self, text, chat_id=42, username="tguser"):
        self.effective_chat = FakeChat(chat_id)
        self.message = FakeMessage(text, username)


class FakeContext:
    def __init__(self, user_data=None):
        self.bot = FakeBot()
        self.user_data = user_data if user_data is not None else {}
        self.error = None


@pytest.fixture(autouse=True)
def stub_texts(monkeypatch):
    """Resolve text keys to their own name so assertions are readable."""
    monkeypatch.setattr(texts, "_loaded", True)
    monkeypatch.setattr(texts, "_texts", {})
    monkeypatch.setattr(texts, "FALLBACKS", {})
    monkeypatch.setattr(main, "get_text", lambda key: key)


class TestAskPhone:
    def test_accepts_a_full_name_and_asks_for_the_phone(self):
        update, context = FakeUpdate("Ярослав Панасюк"), FakeContext({"id": 42})
        assert run(main.ask_phone(update, context)) == main.ENTER_SEX
        assert context.user_data["name"] == "Ярослав Панасюк"
        assert update.message.replies == ["ASK_PHONE"]

    def test_a_one_word_name_re_asks_without_restarting(self, monkeypatch):
        """Calling ask_name here used to clear user_data and hit the sheet."""
        called = []
        monkeypatch.setattr(main.store, "find_student", lambda _id: called.append(_id))
        update, context = FakeUpdate("Ярослав"), FakeContext({"id": 42})
        assert run(main.ask_phone(update, context)) == main.ENTER_PHONE
        assert called == [], "a rejected name must not consult the sheet"
        assert context.user_data == {"id": 42}, "user_data must survive a typo"
        assert [t for _, t in context.bot.sent] == ["ASK_NAME"]

    def test_does_not_re_ask_the_name_once_stored(self):
        context = FakeContext({"id": 42, "name": "Ярослав Панасюк"})
        update = FakeUpdate("380684087148")
        assert run(main.ask_phone(update, context)) == main.ENTER_SEX
        assert context.user_data["name"] == "Ярослав Панасюк"


class TestAskSex:
    def test_normalizes_the_phone_number(self):
        update, context = FakeUpdate("+38 (068) 408-71-48"), FakeContext({"id": 42})
        assert run(main.ask_sex(update, context)) == main.ENTER_UNI
        assert context.user_data["phone"] == "380684087148"

    def test_stores_the_telegram_username(self):
        update, context = FakeUpdate("0684087148", username="yarosiuk"), FakeContext({"id": 42})
        run(main.ask_sex(update, context))
        assert context.user_data["nickname"] == "yarosiuk"

    def test_a_missing_username_becomes_an_empty_string(self):
        update, context = FakeUpdate("0684087148", username=None), FakeContext({"id": 42})
        run(main.ask_sex(update, context))
        assert context.user_data["nickname"] == ""

    def test_an_unreadable_number_explains_and_re_asks_in_place(self, monkeypatch):
        """The regression guard: this must not fall back into the name branch."""
        called = []
        monkeypatch.setattr(main.store, "find_student", lambda _id: called.append(_id))
        update, context = FakeUpdate("not a phone"), FakeContext({"id": 42})
        assert run(main.ask_sex(update, context)) == main.ENTER_SEX
        assert update.message.replies == ["INVALID_PHONE", "ASK_PHONE"]
        assert called == []
        assert "phone" not in context.user_data
        assert context.user_data == {"id": 42}

    def test_retry_after_a_rejection_succeeds(self):
        context = FakeContext({"id": 42, "name": "Ярослав Панасюк"})
        run(main.ask_sex(FakeUpdate("oops"), context))
        assert run(main.ask_sex(FakeUpdate("0684087148"), context)) == main.ENTER_UNI
        assert context.user_data["phone"] == "380684087148"


class TestSpecifiedVisitedTyped:
    def test_a_typed_answer_is_recorded(self):
        context = FakeContext({"id": 42, "sex": "Чол"})
        update = FakeUpdate("English club, Квест")
        run(main.specified_visited_typed(update, context))
        assert context.user_data["specified_visited"] == "English club, Квест"

    def test_blank_text_leaves_any_existing_answer_alone(self):
        context = FakeContext({"id": 42, "sex": "Чол", "specified_visited": "kept"})
        run(main.specified_visited_typed(FakeUpdate("   "), context))
        assert context.user_data["specified_visited"] == "kept"

    def test_it_advances_to_the_next_question(self):
        context = FakeContext({"id": 42, "sex": "Чол"})
        result = run(main.specified_visited_typed(FakeUpdate("Квест"), context))
        assert result == main.ENTER_ENGLISH_LEVEL


class TestIsAdmin:
    def test_listed_admins_pass(self, monkeypatch):
        monkeypatch.setattr(main, "ADMIN_CHAT_IDS", frozenset({111, 222}))
        assert main.is_admin(111) and main.is_admin(222)

    def test_others_are_rejected(self, monkeypatch):
        monkeypatch.setattr(main, "ADMIN_CHAT_IDS", frozenset({111}))
        assert not main.is_admin(999)

    def test_an_empty_admin_set_rejects_everyone_without_raising(self, monkeypatch):
        monkeypatch.setattr(main, "ADMIN_CHAT_IDS", frozenset())
        assert not main.is_admin(111)


class TestChunkLines:
    def test_short_lines_make_one_message(self):
        assert list(main._chunk_lines(["a", "b", "c"], 100)) == ["a\nb\nc"]

    def test_splits_when_the_limit_is_reached(self):
        chunks = list(main._chunk_lines(["aaaa", "bbbb", "cccc"], 9))
        assert chunks == ["aaaa\nbbbb", "cccc"]

    def test_no_chunk_exceeds_the_limit(self):
        lines = [f"recipient {i} failed" for i in range(200)]
        assert all(len(chunk) <= 300 for chunk in main._chunk_lines(lines, 300))

    def test_every_line_survives(self):
        lines = [f"line{i}" for i in range(50)]
        rejoined = "\n".join(main._chunk_lines(lines, 40)).split("\n")
        assert rejoined == lines

    def test_no_lines_yields_no_messages(self):
        assert list(main._chunk_lines([], 100)) == []

    def test_a_single_overlong_line_is_still_emitted(self):
        assert list(main._chunk_lines(["x" * 50], 10)) == ["x" * 50]


class TestLoggingConfiguration:
    """The bot token appears in every httpx request URL that PTB makes.

    At INFO level httpx wrote it in clear text to the container log on every
    getUpdates poll, several times a minute.
    """

    def test_token_bearing_loggers_are_quietened(self):
        import logging

        main.configure_logging()
        for name in ("httpx", "httpcore"):
            assert logging.getLogger(name).level >= logging.WARNING, (
                f"{name} at INFO logs request URLs, which contain the bot token"
            )

    def test_our_own_loggers_are_not_quietened(self):
        """The project's own loggers must keep inheriting the root level.

        Asserting an effective level here would only test pytest's own logging
        setup: basicConfig is a no-op once handlers exist, which they do under
        pytest. What configure_logging actually controls is which loggers get an
        explicit override, so that is what is checked.
        """
        import logging

        main.configure_logging()
        for name in ("main", "store", "sheets", "texts", "cache", "state"):
            assert logging.getLogger(name).level == logging.NOTSET, (
                f"{name} should inherit the root level, not carry an override"
            )

    def test_noisy_scheduler_is_quietened(self):
        import logging

        main.configure_logging()
        assert logging.getLogger("apscheduler").level >= logging.WARNING


class TestEventPickerCallbacks:
    """The callback data generated must match the pattern the handler registers.

    These are separate pieces -- specify_visited builds the keyboard,
    ConversationHandler registers EVENT_CALLBACK_PATTERN -- so a mismatch would
    silently make every event button dead.
    """

    def _build(self, context, options):
        import texts as texts_module

        texts_module._options["OUR_EVENTS"] = options
        texts_module._texts["YES"] = "YES"
        return run(main.specify_visited(FakeUpdate("YES"), context))

    def test_generated_callbacks_match_the_registered_pattern(self, monkeypatch):
        import re

        import texts as texts_module

        monkeypatch.setattr(texts_module, "_options", {})
        monkeypatch.setattr(texts_module, "_texts", {})
        monkeypatch.setattr(texts_module, "_loaded", True)
        context = FakeContext({"id": 42, "sex": "Чол"})
        self._build(context, [("a1b2c3d4", "Квест"), ("deadbeef", "Ніч")])

        sent = context.bot.markups[-1]
        callbacks = [b.callback_data for row in sent.inline_keyboard for b in row]
        pattern = re.compile(main.EVENT_CALLBACK_PATTERN)
        unmatched = [c for c in callbacks if not pattern.match(c)]
        assert not unmatched, f"these buttons would be dead: {unmatched}"

    def test_the_next_button_matches_the_pattern(self):
        import re

        assert re.match(main.EVENT_CALLBACK_PATTERN, "next")

    def test_callbacks_carry_the_option_id_not_the_position(self, monkeypatch):
        """Positional callbacks repointed when the list was reordered."""
        import texts as texts_module

        monkeypatch.setattr(texts_module, "_options", {})
        monkeypatch.setattr(texts_module, "_texts", {})
        monkeypatch.setattr(texts_module, "_loaded", True)
        context = FakeContext({"id": 42, "sex": "Чол"})
        self._build(context, [("a1b2c3d4", "Квест"), ("deadbeef", "Ніч")])

        sent = context.bot.markups[-1]
        pairs = [(b.text, b.callback_data) for row in sent.inline_keyboard for b in row]
        assert ("Квест", "ev:a1b2c3d4") in pairs
        assert ("Ніч", "ev:deadbeef") in pairs

    def test_positional_fallback_ids_still_match_the_pattern(self, monkeypatch):
        """Without a database, get_options yields "0", "1", ... — still valid hex."""
        import re

        import texts as texts_module

        monkeypatch.setattr(texts_module, "_options", {})
        monkeypatch.setattr(texts_module, "_texts", {})
        monkeypatch.setattr(texts_module, "_loaded", True)
        context = FakeContext({"id": 42, "sex": "Чол"})
        self._build(context, [("0", "Квест"), ("1", "Ніч")])

        sent = context.bot.markups[-1]
        callbacks = [b.callback_data for row in sent.inline_keyboard for b in row]
        assert all(re.match(main.EVENT_CALLBACK_PATTERN, c) for c in callbacks)


class TestConfigReloadJob:
    def test_reloads_when_the_config_changed(self, monkeypatch):
        calls = []
        monkeypatch.setattr(main.texts, "refresh_if_stale", lambda: calls.append(True) or True)
        run(main.reload_config_if_changed(FakeContext()))
        assert calls == [True]

    def test_is_quiet_when_nothing_changed(self, monkeypatch):
        monkeypatch.setattr(main.texts, "refresh_if_stale", lambda: False)
        run(main.reload_config_if_changed(FakeContext()))  # must not raise

    def test_a_failing_reload_does_not_kill_the_job(self, monkeypatch, caplog):
        """A broken config read must not stop the bot from serving."""
        def boom():
            raise RuntimeError("database gone")

        monkeypatch.setattr(main.texts, "refresh_if_stale", boom)
        with caplog.at_level("ERROR"):
            run(main.reload_config_if_changed(FakeContext()))
        assert "could not reload" in caplog.text
