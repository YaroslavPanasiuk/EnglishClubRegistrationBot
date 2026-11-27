"""Message filters that resolve their text when a message arrives.

Menu buttons used to be matched with ``filters.Regex(f"^{re.escape(label)}$")``,
built once while handlers were being registered. That had two consequences:

* editing a button label required restarting the bot, because the compiled
  pattern still held the old text -- and a config UI that needs a restart to
  take effect is not much of a config UI;
* labels came from a spreadsheet straight into a regex, so a label containing
  ``(`` or ``?`` either broke matching or raised at startup. Escaping fixed the
  crash but the regex was never needed: the comparison is an equality test.

These filters look the label up per message, so an edit applies immediately and
no regex is involved at all.
"""

from telegram import Message
from telegram.ext.filters import MessageFilter

from texts import get_list, get_text


class TextEquals(MessageFilter):
    """Matches a message whose text is exactly the current value of a key."""

    __slots__ = ("key",)

    def __init__(self, key: str):
        self.key = key
        super().__init__(name=f"TextEquals({key})")

    def filter(self, message: Message) -> bool:
        if not message.text:
            return False
        return message.text == get_text(self.key)


class TextInList(MessageFilter):
    """Matches a message whose text is one of a list key's current options."""

    __slots__ = ("key",)

    def __init__(self, key: str):
        self.key = key
        super().__init__(name=f"TextInList({key})")

    def filter(self, message: Message) -> bool:
        if not message.text:
            return False
        return message.text in get_list(self.key)
