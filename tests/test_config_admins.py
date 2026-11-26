import pytest

from config import _parse_chat_ids


class TestParseChatIds:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("111 222", {111, 222}),
            ("111,222", {111, 222}),
            ("111, 222 ; 333", {111, 222, 333}),
            ("111\n222", {111, 222}),
            ("  111  ", {111}),
            ("111 111", {111}),
        ],
    )
    def test_parses_any_reasonable_separator(self, raw, expected):
        assert _parse_chat_ids(raw) == expected

    @pytest.mark.parametrize("raw", ["", None, "   ", ",", " , ; "])
    def test_empty_input_yields_no_admins_instead_of_raising(self, raw):
        """int('') used to raise ValueError inside the running handler."""
        assert _parse_chat_ids(raw) == set()

    def test_trailing_separator_is_tolerated(self):
        assert _parse_chat_ids("111 222 ") == {111, 222}

    def test_non_numeric_entries_are_skipped_not_fatal(self, caplog):
        with caplog.at_level("WARNING"):
            assert _parse_chat_ids("111 oops 222") == {111, 222}
        assert "oops" in caplog.text

    def test_negative_ids_are_allowed(self):
        """Group chat ids are negative."""
        assert _parse_chat_ids("-1001234567890") == {-1001234567890}


class TestAdminSet:
    def test_super_admin_is_always_an_admin(self, monkeypatch):
        """Listing the super admin twice was easy to forget."""
        import importlib

        import config

        monkeypatch.setenv("ADMIN_IDS", "111 222")
        monkeypatch.setenv("SUPER_ADMIN_ID", "999")
        reloaded = importlib.reload(config)
        try:
            assert frozenset({111, 222, 999}) == reloaded.ADMIN_CHAT_IDS
            assert reloaded.SUPER_ADMIN_CHAT_ID == 999
        finally:
            importlib.reload(config)

    def test_missing_super_admin_does_not_add_none(self, monkeypatch):
        import importlib

        import config

        monkeypatch.setenv("ADMIN_IDS", "111")
        monkeypatch.setenv("SUPER_ADMIN_ID", "")
        reloaded = importlib.reload(config)
        try:
            assert frozenset({111}) == reloaded.ADMIN_CHAT_IDS
            assert reloaded.SUPER_ADMIN_CHAT_ID is None
        finally:
            importlib.reload(config)


class TestEnvQuoteStripping:
    """python-dotenv strips quotes from .env values; docker --env-file does not.

    ADMIN_IDS="111 222" therefore reached the container with literal quotes
    attached, every id failed to parse, and the bot silently ended up with no
    admins -- so every admin command refused everyone.
    """

    @pytest.mark.parametrize(
        "raw,expected",
        [
            ('"111 222"', "111 222"),
            ("'111 222'", "111 222"),
            ("111 222", "111 222"),
            ('  "111 222"  ', "111 222"),
            ('"Реєстрація!A1:M1000"', "Реєстрація!A1:M1000"),
        ],
    )
    def test_strips_surrounding_quotes(self, monkeypatch, raw, expected):
        from config import _env

        monkeypatch.setenv("SOME_VAR", raw)
        assert _env("SOME_VAR") == expected

    def test_leaves_internal_quotes_alone(self, monkeypatch):
        from config import _env

        monkeypatch.setenv("SOME_VAR", 'Університет "Львівська Політехніка"')
        assert _env("SOME_VAR") == 'Університет "Львівська Політехніка"'

    def test_mismatched_quotes_are_not_stripped(self, monkeypatch):
        from config import _env

        monkeypatch.setenv("SOME_VAR", "\"111'")
        assert _env("SOME_VAR") == "\"111'"

    def test_unset_returns_the_default(self, monkeypatch):
        from config import _env

        monkeypatch.delenv("SOME_VAR", raising=False)
        assert _env("SOME_VAR", "fallback") == "fallback"

    def test_quoted_admin_ids_parse(self, monkeypatch):
        """End to end: the exact shape that produced zero admins."""
        import importlib

        import config

        monkeypatch.setenv("ADMIN_IDS", '"388098248 307268401"')
        monkeypatch.setenv("SUPER_ADMIN_ID", "388098248")
        reloaded = importlib.reload(config)
        try:
            assert frozenset({388098248, 307268401}) == reloaded.ADMIN_CHAT_IDS
        finally:
            importlib.reload(config)
