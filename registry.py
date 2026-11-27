"""What every configuration key means, and how it may be edited.

The spreadsheet was hard to understand not because it was a spreadsheet, but
because it was a flat list of keys: nothing told a reader that
``DEFAULT_MALE_VISITED`` is the answer recorded for someone who has not been to
an event, or that ``MESSAGE_TO_SPAM`` will crash the broadcast if its ``{1}``
is removed.

This registry is the answer to that. It is the single description of the
configuration surface: the config UI renders its forms and validation from
here, and the importer uses it to decide which keys hold lists. Values live in
the database; meaning lives here, in code, next to the handlers that use it.

Adding a new string to the bot means adding a Field here. The test suite fails
if code references a key this registry does not describe, so the two cannot
drift apart.
"""

from dataclasses import dataclass
from enum import StrEnum

#: Telegram rejects messages longer than this.
TELEGRAM_MESSAGE_LIMIT = 4096
#: Button labels have to fit on a phone screen; Telegram itself allows more.
BUTTON_LABEL_LIMIT = 64


class Kind(StrEnum):
    """How a value is edited and validated."""

    TEXT = "text"          # plain message text
    HTML = "html"          # message sent with ParseMode.HTML
    TEMPLATE = "template"  # str.format() with required placeholders
    BUTTON = "button"      # keyboard label, matched against incoming messages
    ANSWER = "answer"      # short answer label the bot compares against
    LIST = "list"          # ordered set of options


class Group(StrEnum):
    """Sections of the config UI, ordered as they appear."""

    MENU = "menu"
    REGISTRATION = "registration"
    LISTS = "lists"
    ANSWERS = "answers"
    SERVICE = "service"
    ADMIN = "admin"


GROUP_LABELS_UK: dict[Group, str] = {
    Group.MENU: "Меню та інформаційні екрани",
    Group.REGISTRATION: "Реєстрація: питання анкети",
    Group.LISTS: "Списки варіантів",
    Group.ANSWERS: "Короткі варіанти відповідей",
    Group.SERVICE: "Службові повідомлення",
    Group.ADMIN: "Повідомлення для адміністраторів",
}

GROUP_HELP_UK: dict[Group, str] = {
    Group.MENU: "Кнопки головного меню та тексти, які відкриваються по них.",
    Group.REGISTRATION: "Питання, які бот задає під час реєстрації, у порядку проходження.",
    Group.LISTS: "Варіанти, з яких користувач вибирає відповідь. Порядок визначає порядок кнопок.",
    Group.ANSWERS: "Короткі підписи, які бот не лише показує, а й порівнює з відповіддю. "
                   "Змінюйте обережно.",
    Group.SERVICE: "Повідомлення, які бот надсилає у виняткових ситуаціях.",
    Group.ADMIN: "Те, що бачать лише адміністратори. Українська тут не обов'язкова.",
}


@dataclass(frozen=True, slots=True)
class Field:
    key: str
    kind: Kind
    group: Group
    label_uk: str
    help_uk: str
    #: Placeholders that must survive editing, e.g. ("{0}", "{1}").
    placeholders: tuple[str, ...] = ()
    max_length: int = TELEGRAM_MESSAGE_LIMIT
    #: True for strings only admins ever see.
    admin_only: bool = False
    #: Keys no longer referenced by the code. Kept so their value is not lost,
    #: shown separately in the UI, safe to delete once confirmed.
    deprecated: bool = False
    #: Set for LIST fields: a hint shown above the option editor.
    option_hint_uk: str = ""
    #: Set for LIST fields: how many buttons per row the bot shows, so the UI
    #: can preview the keyboard as it will actually appear. Mirrors the column
    #: argument in main.py's keyboard calls.
    columns: int = 1

    @property
    def is_list(self) -> bool:
        return self.kind is Kind.LIST

    @property
    def name_uk(self) -> str:
        """The label without its step number.

        Registration fields are numbered so the config page can show the order
        the bot asks in. Everywhere else -- a page title, a confirmation, a line
        in the history -- the number is noise.
        """
        head, separator, tail = self.label_uk.partition(". ")
        return tail if separator and head.isdigit() else self.label_uk

    @property
    def step(self) -> str:
        """The step number, for the gutter on the config page. Empty if none."""
        head, separator, _ = self.label_uk.partition(". ")
        return head if separator and head.isdigit() else ""

    @property
    def multiline(self) -> bool:
        return self.kind in (Kind.TEXT, Kind.HTML, Kind.TEMPLATE)


FIELDS: tuple[Field, ...] = (
    # ---------------------------------------------------------------- menu --
    Field(
        "INTRODUCTION", Kind.HTML, Group.MENU,
        "Привітання",
        "Перше повідомлення після /start, разом із кнопкою реєстрації.",
    ),
    Field(
        "MENU", Kind.TEXT, Group.MENU,
        "Підпис меню",
        "Текст над кнопками меню, коли бот його показує.",
    ),
    Field(
        "REGISTRATION_BUTTON", Kind.BUTTON, Group.MENU,
        "Кнопка «Зареєструватись»",
        "Натискання починає реєстрацію. Бот порівнює підпис дослівно.",
        max_length=BUTTON_LABEL_LIMIT,
    ),
    Field(
        "LOCATION_BUTTON", Kind.BUTTON, Group.MENU,
        "Кнопка «Локація»",
        "Відкриває текст «Локація».",
        max_length=BUTTON_LABEL_LIMIT,
    ),
    Field(
        "LOCATION", Kind.HTML, Group.MENU,
        "Локація",
        "Де відбувається навчання. Можна додати посилання на карту.",
    ),
    Field(
        "SCHEDULE_BUTTON", Kind.BUTTON, Group.MENU,
        "Кнопка «Розклад»",
        "Відкриває текст «Розклад».",
        max_length=BUTTON_LABEL_LIMIT,
    ),
    Field(
        "SCHEDULE", Kind.TEXT, Group.MENU,
        "Розклад",
        "Дні, час і формат занять.",
    ),
    Field(
        "INTERVIEW_BUTTON", Kind.BUTTON, Group.MENU,
        "Кнопка «Співбесіда»",
        "Відкриває текст «Співбесіда».",
        max_length=BUTTON_LABEL_LIMIT,
    ),
    Field(
        "INTERVIEW", Kind.TEXT, Group.MENU,
        "Співбесіда",
        "Як проходить співбесіда для розподілу по групах.",
    ),
    Field(
        "TUTOR_TIME_BUTTON", Kind.BUTTON, Group.MENU,
        "Кнопка «Tutor time»",
        "Відкриває текст «Tutor time».",
        max_length=BUTTON_LABEL_LIMIT,
    ),
    Field(
        "TUTOR_TIME", Kind.TEXT, Group.MENU,
        "Tutor time",
        "Про особисті зустрічі з викладачем.",
    ),
    Field(
        "ABOUT_US_BUTTON", Kind.BUTTON, Group.MENU,
        "Кнопка «Про нас»",
        "Відкриває текст «Про нас».",
        max_length=BUTTON_LABEL_LIMIT,
    ),
    Field(
        "ABOUT_US", Kind.HTML, Group.MENU,
        "Про нас",
        "Про організацію. Можна додати посилання на соцмережі.",
    ),
    Field(
        "GOT_QUESTIONS_BUTTON", Kind.BUTTON, Group.MENU,
        "Кнопка «Маю питання»",
        "Відкриває текст із контактами.",
        max_length=BUTTON_LABEL_LIMIT,
    ),
    Field(
        "GOT_QUESTIONS", Kind.TEXT, Group.MENU,
        "Контакти для питань",
        "До кого звертатися з питаннями.",
    ),
    Field(
        "TUTOR_TIME_REGISTRATION_BUTTON", Kind.BUTTON, Group.MENU,
        "Кнопка запису на tutor time",
        "Більше не використовується ботом. Значення збережене, можна видалити.",
        max_length=BUTTON_LABEL_LIMIT, deprecated=True,
    ),

    # -------------------------------------------------------- registration --
    Field(
        "ASK_NAME", Kind.TEXT, Group.REGISTRATION,
        "1. Запит імені",
        "Перше питання. Бот приймає відповідь лише з двох слів, тому формат "
        "варто показати на прикладі.",
    ),
    Field(
        "RESTART_REGISTRATION_INFO", Kind.TEMPLATE, Group.REGISTRATION,
        "Підказка про перезапуск",
        "Надсилається одразу після імені. {0} буде замінено на ім'я людини.",
        placeholders=("{0}",),
    ),
    Field(
        "ASK_PHONE", Kind.TEXT, Group.REGISTRATION,
        "2. Запит телефону",
        "Бот розпізнає формати +380…, 380…, 0… — але варто показати бажаний.",
    ),
    Field(
        "INVALID_PHONE", Kind.TEXT, Group.REGISTRATION,
        "Помилка: не розпізнано телефон",
        "Показується, коли номер не вдалося прочитати, перед повторним запитом.",
    ),
    Field(
        "ASK_SEX", Kind.TEXT, Group.REGISTRATION,
        "3. Запит статі",
        "Відповідь визначає, у якому роді бот формулює наступні питання.",
    ),
    Field(
        "ASK_UNI", Kind.TEXT, Group.REGISTRATION,
        "4. Запит навчального закладу",
        "Варіанти беруться зі списку «Навчальні заклади».",
    ),
    Field(
        "ASK_COURSE", Kind.TEXT, Group.REGISTRATION,
        "5. Запит курсу",
        "Варіанти беруться зі списку «Курси».",
    ),
    Field(
        "ASK_VISITED_MALE", Kind.TEXT, Group.REGISTRATION,
        "6. Чи відвідував події (чол.)",
        "Показується, якщо вибрано чоловічу стать.",
    ),
    Field(
        "ASK_VISITED_FEMALE", Kind.TEXT, Group.REGISTRATION,
        "6. Чи відвідувала події (жін.)",
        "Показується, якщо вибрано жіночу стать.",
    ),
    Field(
        "SPECIFY_VISITED", Kind.TEXT, Group.REGISTRATION,
        "7. Які саме події",
        "Показується лише тим, хто відповів «Так». Варіанти — зі списку «Наші події».",
    ),
    Field(
        "INPUT_EVENTS", Kind.BUTTON, Group.REGISTRATION,
        "Кнопка «Далі» у виборі подій",
        "Завершує вибір подій і веде до наступного питання.",
        max_length=BUTTON_LABEL_LIMIT,
    ),
    Field(
        "SPECIFY_VISITED_ANSWER", Kind.TEMPLATE, Group.REGISTRATION,
        "Підтвердження вибору подій",
        "Дописується до питання після вибору. {0} — перелік обраних подій.",
        placeholders=("{0}",),
    ),
    Field(
        "DEFAULT_MALE_VISITED", Kind.ANSWER, Group.REGISTRATION,
        "Запис «не відвідував» (чол.)",
        "Потрапляє у таблицю, якщо людина не вибрала жодної події.",
        max_length=BUTTON_LABEL_LIMIT,
    ),
    Field(
        "DEFAULT_FEMALE_VISITED", Kind.ANSWER, Group.REGISTRATION,
        "Запис «не відвідувала» (жін.)",
        "Потрапляє у таблицю, якщо людина не вибрала жодної події.",
        max_length=BUTTON_LABEL_LIMIT,
    ),
    Field(
        "ASK_HOW_COME_MALE", Kind.TEXT, Group.REGISTRATION,
        "8. Звідки дізнався (чол.)",
        "Варіанти — зі списку «Звідки дізнались».",
    ),
    Field(
        "ASK_HOW_COME_FEMALE", Kind.TEXT, Group.REGISTRATION,
        "8. Звідки дізналась (жін.)",
        "Варіанти — зі списку «Звідки дізнались».",
    ),
    Field(
        "ASK_ENGLISH_LEVEL", Kind.TEXT, Group.REGISTRATION,
        "9. Запит рівня англійської",
        "Варіанти — зі списку «Рівні англійської».",
    ),
    Field(
        "ASK_RELIGIOUS", Kind.TEXT, Group.REGISTRATION,
        "10. Ставлення до обговорень",
        "Останнє питання. Варіанти — зі списку «Варіанти ставлення».",
    ),
    Field(
        "END_REGISTRATION", Kind.TEXT, Group.REGISTRATION,
        "Завершення реєстрації",
        "Надсилається після успішного запису в таблицю.",
    ),
    Field(
        "INVALID_REGISTRATION", Kind.TEXT, Group.REGISTRATION,
        "Повторна реєстрація",
        "Показується тому, хто вже зареєстрований.",
    ),
    Field(
        "RESTART_REGISTRATION", Kind.TEXT, Group.REGISTRATION,
        "Реєстрацію скинуто",
        "Відповідь на /restart_registration. Запис людини видаляється з таблиці.",
    ),

    # --------------------------------------------------------------- lists --
    Field(
        "UNIVERSITIES", Kind.LIST, Group.LISTS,
        "Навчальні заклади",
        "Кнопки у питанні про навчальний заклад.",
        option_hint_uk="По одному закладу в рядку. Порядок = порядок кнопок.",
    ),
    Field(
        "COURSES", Kind.LIST, Group.LISTS,
        "Курси",
        "Кнопки у питанні про курс. Показуються по три в рядку.",
        option_hint_uk="Можна додавати не лише числа, наприклад «Школяр».",
        columns=3,
    ),
    Field(
        "ENGLISH_LEVELS", Kind.LIST, Group.LISTS,
        "Рівні англійської",
        "Кнопки у питанні про рівень англійської.",
        option_hint_uk="Формулювання бачить користувач, тому можна описово.",
    ),
    Field(
        "ADVERTISEMENTS", Kind.LIST, Group.LISTS,
        "Звідки дізнались",
        "Кнопки у питанні про джерело інформації. Показуються по дві в рядку.",
        columns=2,
    ),
    Field(
        "ATTITUDES", Kind.LIST, Group.LISTS,
        "Варіанти ставлення",
        "Кнопки у питанні про дискусійні обговорення.",
    ),
    Field(
        "OUR_EVENTS", Kind.LIST, Group.LISTS,
        "Наші події",
        "Події, які можна відмітити у питанні «які саме». Вибір кількох.",
        option_hint_uk="Порядок = порядок кнопок. Можна змінювати безпечно: "
                       "бот запам'ятовує подію, а не її номер.",
        columns=2,
    ),

    # ------------------------------------------------------------- answers --
    Field(
        "MALE", Kind.ANSWER, Group.ANSWERS,
        "Підпис «чоловіча стать»",
        "Кнопка вибору статі. Бот порівнює відповідь із цим значенням, щоб "
        "обрати рід у наступних питаннях — змінюйте разом із жіночим.",
        max_length=BUTTON_LABEL_LIMIT,
    ),
    Field(
        "FEMALE", Kind.ANSWER, Group.ANSWERS,
        "Підпис «жіноча стать»",
        "Кнопка вибору статі. Саме з цим значенням бот порівнює відповідь, "
        "щоб обрати жіночий рід.",
        max_length=BUTTON_LABEL_LIMIT,
    ),
    Field(
        "YES", Kind.ANSWER, Group.ANSWERS,
        "Підпис «Так»",
        "Відповідь «Так» у питанні про події. Бот порівнює дослівно: якщо "
        "змінити, питання про конкретні події перестане показуватись.",
        max_length=BUTTON_LABEL_LIMIT,
    ),
    Field(
        "NO", Kind.ANSWER, Group.ANSWERS,
        "Підпис «Ні»",
        "Відповідь «Ні» у питанні про події.",
        max_length=BUTTON_LABEL_LIMIT,
    ),

    # ------------------------------------------------------------- service --
    Field(
        "REGISTRAION_IS_STOPPED", Kind.TEXT, Group.SERVICE,
        "Реєстрація закрита",
        "Показується, коли адміністратор закрив реєстрацію через "
        "/close_registration.",
    ),
    Field(
        "UNEXPECTED_ERROR", Kind.TEXT, Group.SERVICE,
        "Несподівана помилка",
        "Показується користувачу, якщо під час обробки сталася помилка. "
        "Подробиці йдуть у журнал, не в чат.",
    ),

    # --------------------------------------------------------------- admin --
    Field(
        "MESSAGE_TO_SPAM", Kind.TEMPLATE, Group.ADMIN,
        "Запит тексту розсилки",
        "Показується адміністратору перед розсилкою. {0} — кількість "
        "отримувачів, {1} — їх перелік. Обидва обов'язкові.",
        placeholders=("{0}", "{1}"), admin_only=True,
    ),
    Field(
        "REGISTRATION_CLOSED", Kind.TEXT, Group.ADMIN,
        "Підтвердження закриття реєстрації",
        "Відповідь на /close_registration.",
        admin_only=True,
    ),
    Field(
        "REGISTRATION_OPENED", Kind.TEXT, Group.ADMIN,
        "Підтвердження відкриття реєстрації",
        "Відповідь на /open_registration.",
        admin_only=True,
    ),
    Field(
        "RESTART_BOT", Kind.TEXT, Group.ADMIN,
        "Підтвердження перезапуску",
        "Відповідь на /restart_bot перед вимкненням.",
        admin_only=True,
    ),
    Field(
        "CANCEL_SPAMMING", Kind.TEXT, Group.ADMIN,
        "Скасування розсилки",
        "Більше не використовується ботом. Значення збережене, можна видалити.",
        admin_only=True, deprecated=True,
    ),
)

BY_KEY: dict[str, Field] = {f.key: f for f in FIELDS}

#: Keys whose value is an ordered list of options rather than a single string.
LIST_KEYS: frozenset[str] = frozenset(f.key for f in FIELDS if f.is_list)

#: Separator used by the spreadsheet to pack a list into one cell. Only the
#: importer needs this; the database stores options as rows.
LEGACY_LIST_SEPARATOR = ";"


@dataclass(frozen=True, slots=True)
class Command:
    """A slash command the bot answers, described for whoever has to use it.

    These are facts about the code, not configuration: a command exists because
    a ``CommandHandler`` is registered for it in ``main.py``. They are described
    here so the config UI can show an admin what the bot can do, and
    ``tests/test_commands.py`` checks the two sides against each other --
    ``config.txt`` drifted out of date precisely because nothing compared it
    with the handlers.
    """

    name: str                 # without the leading slash
    summary_uk: str           # one line: what it is for
    detail_uk: str            # what actually happens when it runs
    admin_only: bool = False
    #: Shown as a warning. For anything that destroys data or reaches students.
    caution_uk: str = ""

    @property
    def slash(self) -> str:
        return f"/{self.name}"


COMMANDS: tuple[Command, ...] = (
    # --------------------------------------------------------------- admins --
    Command(
        "spam_message",
        "Розсилка повідомлення",
        "Бот показує список отримувачів із вкладки «Users to spam» і чекає на "
        "повідомлення. Наступне повідомлення, яке ви надішлете, буде скопійоване "
        "кожному з них — саме так, як ви його надіслали, разом із фото, "
        "форматуванням і кнопками. Кожні 25 отримувачів бот звітує про прогрес, "
        "а в кінці — скільки доставлено і кому не вдалося (заблокували бота, "
        "ніколи не починали з ним діалог тощо).",
        admin_only=True,
        caution_uk="Повідомлення йде справжнім людям і його не можна відкликати. "
                   "Скасувати розсилку після початку можна лише командою /cancel.",
    ),
    Command(
        "cancel",
        "Припинити розсилку",
        "Виходить із розсилки, розпочатої командою /spam_message. Поза розсилкою "
        "команда нічого не робить.",
        admin_only=True,
        caution_uk="Повідомлення, які бот уже встиг надіслати, залишаються "
                   "надісланими.",
    ),
    Command(
        "close_registration",
        "Закрити реєстрацію",
        "Нові студенти у відповідь на кнопку «Зареєструватись» побачать "
        "повідомлення про те, що реєстрація закрита. Ті, хто вже почав "
        "заповнювати анкету, зможуть її завершити. Прапорець зберігається на "
        "диску, тож перезапуск бота його не скидає.",
        admin_only=True,
    ),
    Command(
        "open_registration",
        "Відкрити реєстрацію",
        "Скасовує /close_registration: бот знову приймає нові анкети.",
        admin_only=True,
    ),
    Command(
        "list_jobs",
        "Показати заплановані завдання",
        "Перелічує завдання планувальника та час їхнього наступного запуску: дві "
        "щоденні перевірки працездатності (09:00 і 21:00 за Києвом) і перечитування "
        "налаштувань кожні 15 секунд. Корисно, щоб переконатися, що бот не завис.",
        admin_only=True,
    ),
    Command(
        "restart_bot",
        "Перезапустити бота",
        "Бот коректно завершує роботу, а контейнер піднімає його знову за кілька "
        "секунд. Незавершені реєстрації збережені на диску й продовжуються з того "
        "самого місця. Щоб змінити тексти, перезапуск не потрібен — бот перечитує "
        "налаштування сам протягом 15 секунд.",
        admin_only=True,
        caution_uk="Кілька секунд бот не відповідатиме нікому, зокрема студентам, "
                   "які саме заповнюють анкету.",
    ),
    # ------------------------------------------------------------- everyone --
    Command(
        "start",
        "Почати з ботом",
        "Надсилає привітання і кнопку «Зареєструватись». Це те, що бачить людина, "
        "яка щойно відкрила бота.",
    ),
    Command(
        "menu",
        "Показати меню",
        "Надсилає підпис меню і кнопки: розклад, локація, співбесіда, про нас та "
        "інші.",
    ),
    Command(
        "restart_registration",
        "Перезаповнити анкету",
        "Видаляє відповіді людини з таблиці реєстрації й пропонує зареєструватися "
        "знову. Для студента, який помилився у своїх даних, це єдиний спосіб їх "
        "виправити.",
        caution_uk="Рядок студента видаляється з таблиці. Бот не може його "
                   "повернути — відновити дані можна лише з вкладки «Reserve» або "
                   "з резервної копії.",
    ),
)

#: Commands by name, for tests and lookups.
BY_COMMAND: dict[str, Command] = {c.name: c for c in COMMANDS}


def admin_commands() -> list[Command]:
    return [c for c in COMMANDS if c.admin_only]


def public_commands() -> list[Command]:
    return [c for c in COMMANDS if not c.admin_only]


def get(key: str) -> Field | None:
    return BY_KEY.get(key)


def groups() -> list[tuple[Group, list[Field]]]:
    """Fields grouped for the UI, in display order, deprecated ones last."""
    ordered = []
    for group in Group:
        in_group = [f for f in FIELDS if f.group is group and not f.deprecated]
        if in_group:
            ordered.append((group, in_group))
    return ordered


def deprecated_fields() -> list[Field]:
    return [f for f in FIELDS if f.deprecated]
