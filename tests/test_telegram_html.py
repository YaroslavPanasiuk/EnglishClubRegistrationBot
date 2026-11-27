"""The preview renderer.

Whoever can edit the configuration must not thereby be able to inject into this
page, so the escaping cases matter more than the rendering ones.
"""

import pytest

from webapp.telegram_html import has_markup, render


class TestAllowedMarkup:
    @pytest.mark.parametrize(
        "source,expected",
        [
            ("<b>жирний</b>", "<b>жирний</b>"),
            ("<i>курсив</i>", "<i>курсив</i>"),
            ("<u>підкреслений</u>", "<u>підкреслений</u>"),
            ("<s>зачеркнутий</s>", "<s>зачеркнутий</s>"),
            ("<code>код</code>", "<code>код</code>"),
            ("<tg-spoiler>секрет</tg-spoiler>", "<tg-spoiler>секрет</tg-spoiler>"),
            ("рядок<br>другий", "рядок<br>другий"),
        ],
    )
    def test_telegram_tags_survive(self, source, expected):
        assert str(render(source)) == expected

    def test_a_real_link_renders_with_safe_attributes(self):
        out = str(render("<a href='https://t.me/campuslviv'>Телеграм</a>"))
        assert 'href="https://t.me/campuslviv"' in out
        assert 'rel="noopener noreferrer nofollow"' in out
        assert 'target="_blank"' in out
        assert ">Телеграм</a>" in out

    def test_nested_tags_are_kept(self):
        assert str(render("<b><i>обидва</i></b>")) == "<b><i>обидва</i></b>"

    def test_plain_text_passes_through(self):
        assert str(render("просто текст")) == "просто текст"

    def test_empty_input_is_empty_output(self):
        assert str(render("")) == ""
        assert str(render(None)) == ""


class TestEscaping:
    def test_a_script_tag_is_escaped_not_executed(self):
        out = str(render("<script>alert(1)</script>"))
        assert "<script" not in out
        assert "alert(1)" in out

    def test_an_image_with_an_error_handler_is_dropped(self):
        out = str(render('<img src=x onerror="alert(1)">'))
        assert "<img" not in out
        assert "onerror" not in out

    def test_a_javascript_href_is_refused_but_the_words_remain(self):
        out = str(render("<a href='javascript:alert(1)'>натисни</a>"))
        assert "javascript" not in out.lower()
        assert "<a " not in out
        assert "натисни" in out

    @pytest.mark.parametrize(
        "scheme",
        ["javascript:", "data:text/html;base64,x", "vbscript:msgbox", "file:///etc/passwd"],
    )
    def test_every_dangerous_scheme_is_refused(self, scheme):
        out = str(render(f"<a href='{scheme}'>x</a>"))
        assert "<a " not in out

    def test_event_handlers_on_allowed_tags_are_stripped(self):
        out = str(render('<b onclick="alert(1)" class="x">текст</b>'))
        assert out == "<b>текст</b>"

    def test_a_style_attribute_is_stripped(self):
        assert str(render('<i style="position:fixed">x</i>')) == "<i>x</i>"

    def test_angle_brackets_in_plain_text_are_escaped(self):
        assert str(render("5 < 10 > 3")) == "5 &lt; 10 &gt; 3"

    def test_an_iframe_is_escaped(self):
        out = str(render("<iframe src='https://evil.example'></iframe>"))
        assert "<iframe" not in out

    def test_a_closing_tag_cannot_break_out_of_the_page(self):
        out = str(render("</div></body><script>x</script>"))
        assert "<script" not in out
        assert "</body>" not in out


class TestMalformedInput:
    def test_an_unclosed_tag_is_closed_for_you(self):
        assert str(render("<b>забув закрити")) == "<b>забув закрити</b>"

    def test_a_stray_closing_tag_is_ignored(self):
        assert str(render("текст</b>")) == "текст"

    def test_crossed_tags_do_not_leak(self):
        out = str(render("<b><i>текст</b></i>"))
        assert out.count("<b>") == out.count("</b>")
        assert out.count("<i>") == out.count("</i>")

    def test_an_unclosed_link_is_closed(self):
        out = str(render("<a href='https://example.com'>посилання"))
        assert out.endswith("</a>")

    def test_a_link_with_no_href_keeps_its_text(self):
        assert str(render("<a>без адреси</a>")) == "без адреси"


class TestHasMarkup:
    @pytest.mark.parametrize(
        "value,expected",
        [
            ("<b>так</b>", True),
            ("<a href='https://x'>так</a>", True),
            ("звичайний текст", False),
            ("", False),
            (None, False),
            ("5 < 10", False),
        ],
    )
    def test_detects_actionable_markup(self, value, expected):
        assert has_markup(value) is expected


def test_the_real_configuration_values_render():
    """The three HTML fields in the live configuration must survive a round trip."""
    import json
    from pathlib import Path

    path = Path("data/texts.json")
    if not path.exists():
        pytest.skip("the texts mirror is generated and absent here")
    mirror = json.loads(path.read_text(encoding="UTF-8"))
    for key in ("INTRODUCTION", "LOCATION", "ABOUT_US"):
        if key not in mirror:
            continue
        out = str(render(mirror[key]))
        assert "javascript" not in out.lower()
        if "<a href" in mirror[key].replace("'", '"'):
            assert 'rel="noopener noreferrer nofollow"' in out
