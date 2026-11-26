import pytest

from validators import normalize_name, normalize_phone


class TestNormalizePhone:
    @pytest.mark.parametrize(
        "raw",
        [
            "380684087148",       # already canonical
            "+380684087148",      # international prefix
            "00380684087148",     # international access code
            "0684087148",         # national trunk prefix
            "684087148",          # bare subscriber number
            "+38 (068) 408-71-48",
            " 380 68 408 71 48 ",
            "068-408-71-48",
        ],
    )
    def test_accepts_the_forms_people_actually_type(self, raw):
        """Only an exact 12-digit string used to be accepted."""
        assert normalize_phone(raw) == "380684087148"

    @pytest.mark.parametrize(
        "raw",
        ["", None, "   ", "abcdefghij", "12345", "3806840871480000", "+380 68 408"],
    )
    def test_rejects_what_cannot_be_read(self, raw):
        assert normalize_phone(raw) is None

    def test_output_is_always_twelve_digits(self):
        for raw in ["0684087148", "+380684087148", "684087148"]:
            result = normalize_phone(raw)
            assert len(result) == 12 and result.isdigit()

    def test_is_idempotent(self):
        once = normalize_phone("+38 (068) 408-71-48")
        assert normalize_phone(once) == once

    def test_preserves_the_real_subscriber_digits(self):
        assert normalize_phone("0996186001") == "380996186001"


class TestNormalizeName:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("Ярослав Панасюк", "Ярослав Панасюк"),
            ("  Лінда   Бенхенні  ", "Лінда Бенхенні"),
            ("Ivan Petrov", "Ivan Petrov"),
            ("Anna Maria Petrova", "Anna Maria Petrova"),
        ],
    )
    def test_accepts_and_tidies_a_full_name(self, raw, expected):
        assert normalize_name(raw) == expected

    @pytest.mark.parametrize("raw", ["", None, "Ярослав", "   ", "Ivan 1", "1 2"])
    def test_rejects_anything_that_is_not_two_words(self, raw):
        """'Ivan 1' passed the old check, which only looked for a word char."""
        assert normalize_name(raw) is None

    def test_collapses_internal_whitespace(self):
        assert normalize_name("Ivan\t\tPetrov") == "Ivan Petrov"
