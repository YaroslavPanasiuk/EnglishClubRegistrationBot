"""Render Telegram's HTML subset for preview, safely.

The bot sends some messages with ``ParseMode.HTML``, so their stored value
contains real markup. Escaping it shows the admin ``&lt;a href='…'&gt;`` instead
of a link; marking it safe would hand whoever can edit the configuration an
injection into this page.

So it is parsed and re-emitted against a whitelist: only the tags Telegram
itself supports survive, attributes are dropped except a vetted ``href``, and
anything else is escaped. A disallowed tag loses its markup but keeps its text,
which is what an admin needs to see -- content is never silently dropped.

Telegram's supported tags are documented under "HTML style" in the Bot API.
"""

from html import escape
from html.parser import HTMLParser

from markupsafe import Markup

#: Tags Telegram renders. Anything outside this set is escaped.
ALLOWED_TAGS = frozenset(
    {
        "b", "strong",
        "i", "em",
        "u", "ins",
        "s", "strike", "del",
        "a",
        "code", "pre",
        "blockquote",
        "tg-spoiler",
        "br",
    }
)

#: Tags that stand alone.
VOID_TAGS = frozenset({"br"})

#: Schemes a link may use. Everything else -- javascript:, data:, vbscript: --
#: is dropped, which is the whole point of vetting the attribute.
ALLOWED_SCHEMES = ("http://", "https://", "tg://", "mailto:")


def _safe_href(value: str | None) -> str | None:
    if not value:
        return None
    candidate = value.strip()
    lowered = candidate.lower()
    if lowered.startswith(ALLOWED_SCHEMES):
        return candidate
    return None


class _Renderer(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._open: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag not in ALLOWED_TAGS:
            return
        if tag in VOID_TAGS:
            self.parts.append("<br>")
            return
        if tag == "a":
            href = _safe_href(dict(attrs).get("href"))
            if href is None:
                # Keep the text, drop the link: a rejected scheme is worth
                # noticing, and the words still read.
                self._open.append("")
                return
            self.parts.append(
                f'<a href="{escape(href, quote=True)}" '
                f'rel="noopener noreferrer nofollow" target="_blank">'
            )
            self._open.append("a")
            return
        self.parts.append(f"<{tag}>")
        self._open.append(tag)

    def handle_endtag(self, tag):
        if tag not in ALLOWED_TAGS or tag in VOID_TAGS:
            return
        # Close the most recent matching open tag, ignoring strays.
        for index in range(len(self._open) - 1, -1, -1):
            if self._open[index] == tag or (self._open[index] == "" and tag == "a"):
                opened = self._open.pop(index)
                if opened:
                    self.parts.append(f"</{opened}>")
                return

    def handle_data(self, data):
        self.parts.append(escape(data))

    def result(self) -> str:
        # Close anything the author left open, so the page cannot be broken by
        # an unbalanced tag in the configuration.
        tail = "".join(f"</{tag}>" for tag in reversed(self._open) if tag)
        return "".join(self.parts) + tail


def render(value: str | None) -> Markup:
    """Telegram-flavoured HTML as safe markup for display."""
    if not value:
        return Markup("")
    renderer = _Renderer()
    renderer.feed(str(value))
    renderer.close()
    return Markup(renderer.result())


def has_markup(value: str | None) -> bool:
    """True if the value contains a tag Telegram would act on."""
    if not value:
        return False
    lowered = str(value).lower()
    return any(f"<{tag}" in lowered for tag in ALLOWED_TAGS)
