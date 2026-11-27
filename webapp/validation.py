"""What may be saved, and why not.

Every rule here exists because breaking it breaks the bot in a way the admin
would not see until a student hit it:

* a ``{1}`` removed from ``MESSAGE_TO_SPAM`` raises ``IndexError`` mid-broadcast;
* a ``{2}`` added to it raises the same thing, so the placeholder set has to be
  exact rather than merely present;
* an unsupported HTML tag makes Telegram reject the whole message with 400;
* a button label with a newline cannot be matched against what the keyboard
  sends back, so the button silently stops working;
* two buttons sharing a label make the menu ambiguous -- whichever handler is
  registered first wins, which is not something an admin can reason about;
* a duplicate option label cannot be told apart in an answer.

Problems come in two levels. An ``error`` blocks the save. A ``warning`` is
shown on the review step and saved anyway, because it is a judgement call the
admin is entitled to make.

Messages are Ukrainian and say what to do, not what is wrong: this page is read
by whoever is editing the texts, not by a developer.
"""

import re
from dataclasses import dataclass
from string import Formatter

from registry import BUTTON_LABEL_LIMIT, BY_KEY, Field, Kind
from webapp.telegram_html import ALLOWED_SCHEMES, ALLOWED_TAGS

#: Tags Telegram would reject outright, listed so the message can name them.
_TAG_PATTERN = re.compile(r"</?\s*([a-zA-Z][a-zA-Z0-9-]*)")


@dataclass(frozen=True, slots=True)
class Problem:
    level: str  # "error" blocks the save, "warning" does not
    message: str

    @property
    def blocking(self) -> bool:
        return self.level == "error"


def _error(message: str) -> Problem:
    return Problem("error", message)


def _warning(message: str) -> Problem:
    return Problem("warning", message)


def blocking(problems: list[Problem]) -> bool:
    return any(problem.blocking for problem in problems)


# ------------------------------------------------------------- placeholders --


def placeholders_in(value: str) -> list[str]:
    """Format fields the value actually contains, in order.

    ``str.format`` is what the bot calls, so this parses with the same machinery
    rather than a regex: ``{{`` is an escaped brace and must not be reported.
    """
    found = []
    for _, name, _, _ in Formatter().parse(value):
        if name is not None:
            found.append("{" + name + "}")
    return found


def _check_placeholders(field: Field, value: str) -> list[Problem]:
    try:
        present = placeholders_in(value)
    except ValueError:
        return [
            _error(
                "Непарна фігурна дужка. Якщо дужка потрібна як символ, "
                "подвойте її: {{ або }}."
            )
        ]

    problems = []
    required = list(field.placeholders)
    for placeholder in required:
        if placeholder not in present:
            problems.append(
                _error(
                    f"Бракує {placeholder}. Бот підставляє на це місце значення, "
                    f"і без нього повідомлення не надішлеться."
                )
            )
    unexpected = [p for p in present if p not in required]
    if unexpected:
        listed = ", ".join(dict.fromkeys(unexpected))
        if required:
            problems.append(
                _error(
                    f"Бот не знає, що підставити замість {listed}. "
                    f"Дозволені тут лише {', '.join(required)}."
                )
            )
        else:
            problems.append(
                _error(
                    f"{listed} залишиться в тексті як є — бот не підставляє "
                    f"значення в це повідомлення. Приберіть або подвойте дужки."
                )
            )
    return problems


# --------------------------------------------------------------------- HTML --


def _check_html(value: str) -> list[Problem]:
    problems = []
    unsupported = sorted(
        {
            tag.lower()
            for tag in _TAG_PATTERN.findall(value)
            if tag.lower() not in ALLOWED_TAGS
        }
    )
    if unsupported:
        listed = ", ".join(f"<{tag}>" for tag in unsupported)
        problems.append(
            _error(
                f"Telegram не підтримує {listed} і відхилить усе повідомлення. "
                f"Доступні: <b>, <i>, <u>, <s>, <a>, <code>, <pre>, "
                f"<blockquote>, <tg-spoiler>."
            )
        )

    for raw in re.findall(r"""<a[^>]*href\s*=\s*["']?([^"'\s>]+)""", value):
        if not raw.lower().startswith(ALLOWED_SCHEMES):
            problems.append(
                _error(
                    f"Посилання «{raw}» має починатися з https:// (або tg://, "
                    f"mailto:). Інакше Telegram його не відкриє."
                )
            )

    opens = re.findall(r"<\s*([a-zA-Z][a-zA-Z0-9-]*)[^>]*>", value)
    closes = re.findall(r"</\s*([a-zA-Z][a-zA-Z0-9-]*)\s*>", value)
    for tag in ALLOWED_TAGS - {"br"}:
        if opens.count(tag) != closes.count(tag):
            problems.append(
                _error(f"Тег <{tag}> відкритий, але не закритий — потрібен </{tag}>.")
            )
    return problems


# -------------------------------------------------------------------- value --


def check_value(
    field: Field, value: str, *, other_labels: dict[str, str] | None = None
) -> list[Problem]:
    """Problems with a proposed scalar value, worst first."""
    problems: list[Problem] = []

    if not value.strip():
        return [
            _error(
                f"Значення не може бути порожнім — бот покаже «[{field.key}]» "
                f"замість тексту."
            )
        ]

    if len(value) > field.max_length:
        if field.max_length == BUTTON_LABEL_LIMIT:
            problems.append(
                _error(
                    f"Підпис кнопки — не довше {field.max_length} символів, "
                    f"зараз {len(value)}."
                )
            )
        else:
            problems.append(
                _error(
                    f"Telegram не надсилає повідомлення довші за "
                    f"{field.max_length} символів, зараз {len(value)}."
                )
            )

    problems.extend(_check_placeholders(field, value))

    if field.kind is Kind.HTML:
        problems.extend(_check_html(value))

    if field.kind in (Kind.BUTTON, Kind.ANSWER):
        if "\n" in value:
            problems.append(
                _error("Підпис має бути в один рядок — інакше кнопка перестане працювати.")
            )
        if value != value.strip():
            problems.append(
                _warning(
                    "Пробіли на початку або в кінці буде прибрано: бот порівнює "
                    "підпис дослівно."
                )
            )
        clash = _clashing_label(field, value.strip(), other_labels or {})
        if clash:
            problems.append(
                _error(
                    f"Такий самий підпис уже має «{clash}». Два однакових "
                    f"підписи бот не розрізнить."
                )
            )

    if field.kind is Kind.TEXT and "<" in value and _looks_like_markup(value):
        problems.append(
            _warning(
                "Це повідомлення бот надсилає без розмітки, тож теги буде видно "
                "як текст."
            )
        )

    return sorted(problems, key=lambda p: 0 if p.blocking else 1)


def _looks_like_markup(value: str) -> bool:
    return any(f"<{tag}" in value.lower() for tag in ALLOWED_TAGS)


def _clashing_label(field: Field, value: str, other_labels: dict[str, str]) -> str | None:
    """The name of another button that already uses this text, if any.

    Named the way the admin sees it on the page -- the key means nothing to
    whoever is editing the Ukrainian.
    """
    folded = value.casefold()
    for key, label in other_labels.items():
        if key != field.key and label.strip().casefold() == folded:
            other = BY_KEY.get(key)
            return other.label_uk if other else key
    return None


# ----------------------------------------------------------------- usernames --

#: Telegram's own rule: 5-32 characters, letters, digits and underscores, and
#: it has to start with a letter.
USERNAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{4,31}$")


def check_username(
    handle: str, *, already_admin: bool = False, already_invited: bool = False
) -> list[Problem]:
    """Problems with a username being invited to administer the config.

    The handle is expected normalised (no ``@``, no ``t.me/``, casefolded), so
    what is checked here is what will be compared against the login payload.
    """
    if not handle:
        return [_error("Вкажіть нік у Telegram, наприклад @olha_k.")]
    if not USERNAME_PATTERN.match(handle):
        return [
            _error(
                "Нік у Telegram складається з 5–32 латинських літер, цифр і "
                "підкреслень та починається з літери. Перевірте, чи це справді "
                "нік, а не ім'я."
            )
        ]
    if already_admin:
        return [_error(f"@{handle} уже має доступ.")]
    if already_invited:
        return [_error(f"@{handle} уже запрошено — запрошення чекає на перший вхід.")]
    return []


# ------------------------------------------------------------------ options --


def parse_options(raw: str) -> list[str]:
    """One option per line, blank lines ignored.

    A textarea is the whole editor for a list: adding, removing and reordering
    are all just editing lines, which needs no JavaScript and no round trip per
    option.
    """
    return [line.strip() for line in raw.replace("\r\n", "\n").split("\n") if line.strip()]


def check_options(field: Field, labels: list[str]) -> list[Problem]:
    problems: list[Problem] = []

    if not labels:
        return [
            _error(
                "Список не може бути порожнім — бот покаже питання без жодної "
                "кнопки, і відповісти буде нічим."
            )
        ]

    seen: dict[str, str] = {}
    for label in labels:
        folded = label.casefold()
        if folded in seen:
            problems.append(
                _error(f"«{label}» у списку двічі. Бот не розрізнить дві однакові кнопки.")
            )
        seen[folded] = label
        if len(label) > BUTTON_LABEL_LIMIT:
            problems.append(
                _error(
                    f"«{label[:30]}…» — {len(label)} символів. Підпис кнопки "
                    f"має бути не довшим за {BUTTON_LABEL_LIMIT}."
                )
            )
        if _looks_like_markup(label):
            problems.append(
                _warning(f"«{label}» містить теги — на кнопці вони будуть видні як текст.")
            )

    if len(labels) > 100:
        problems.append(
            _warning(f"{len(labels)} варіантів — клавіатура буде незручно довгою.")
        )

    return sorted(problems, key=lambda p: 0 if p.blocking else 1)
