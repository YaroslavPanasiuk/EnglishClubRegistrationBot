# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

Telegram bot (python-telegram-bot 20.7, polling) that registers students for an English Club, plus a separate web UI for editing what the bot says. A Google Spreadsheet holds the registration data; `data/` is a shared volume holding the config database and a regenerable cache. All user-facing text is Ukrainian and lives in the config store, not in code.

## Commands

```bash
python main.py                       # run (needs .env + service-account.json)
./run.sh                             # build and run in a container
pip install -r requirements-dev.txt  # runtime deps + pytest + ruff
pytest                               # whole suite
pytest tests/test_store.py::TestBackup   # one class
pytest -k normalize_phone                # by name
ruff check .
```

No build step. Deployment is a worker process (`Procfile`).

## Architecture

| Module | Responsibility |
| --- | --- |
| `config.py` | Reads `.env`; parses admin ids. No logic. |
| `sheets.py` | Sheets transport: service-account auth, retries, range parsing |
| `store.py` | Registration operations (read, register, unregister, backup, sync) |
| `models.py` | `FIELDS` schema, `Student`, `normalize_id` |
| `cache.py` | Local CSV mirror of the registration tab |
| `texts.py` | In-memory store of the bot's strings |
| `keyboards.py` | Keyboard construction |
| `validators.py` | Phone and name normalisation |
| `state.py` | Bot state that outlives the process |
| `main.py` | Handlers and wiring |
| `registry.py` | What every config key means: kind, group, Ukrainian label and help |
| `configstore.py` | SQLite config store in the shared volume |
| `botfilters.py` | Message filters that resolve their text per message |
| `admins.py` | Who counts as an admin: `.env` ids ∪ ids granted in the web UI |
| `webapp/` | The config web UI (separate container): routes, auth, validation, diff |

### The spreadsheet is the database

Four ranges, configured in `.env`, all **sheet-qualified** (`Реєстрація!A1:M1000`). An unqualified range silently resolves against the spreadsheet's *first* tab — that was a real bug. `sheets.SheetRange.parse` rejects unqualified ranges outright.

| Range var | Tab | Contents |
| --- | --- | --- |
| `REGISTRATION_RANGE_NAME` | `Реєстрація` | Students, columns A:M |
| `RESERVE_RANGE_NAME` | `Reserve` | Backup, written at startup |
| `SPAM_RANGE_NAME` | `Users to spam` | Broadcast list (A:B — id, name only) |
| `TEXTS_RANGE_NAME` | `Репліки` | Key/value table of every bot string |

Two tab names contain spaces or Cyrillic, so derived ranges must keep the sheet name quoted — `sheets._quote_sheet` handles this. Writes go through `append_row` (server allocates the row; never compute a row index) or `replace_range` (writes, then clears the tail).

Auth is a **service account**. `SERVICE_ACCOUNT_JSON_B64` (base64, single line) wins over `SERVICE_ACCOUNT_FILE`; the env var exists because a bind-mounted 0600 key is unreadable under rootless Docker, where the host user maps to container uid 0. Never paste raw multi-line JSON into `.env` — python-dotenv reads it as the single character `{`. The spreadsheet must be shared with the service account's `client_email`.

`config.validate()` runs at startup and reports everything wrong at once. All env reads go through `config._env`, which strips surrounding quotes: `docker run --env-file` keeps them where python-dotenv does not, and `ADMIN_IDS="111 222"` silently parsed to *no admins* before this.

`run.sh` keeps `data/` in a named volume, not a bind mount, for the same rootless-uid reason. Deployment notes live in the README.

### FIELDS is load-bearing

`models.FIELDS` is the single source of truth for sheet column order, `Student`'s positional layout, and the CSV header. Build rows with `row_from_user_data`, **never** `list(context.user_data.values())` — the latter depended on the insertion order of assignments spread across nine handlers, so reordering one silently wrote answers into the wrong columns. Adding a question means changing `FIELDS` and the spreadsheet columns together.

Sheet cells are always strings; chat ids are ints. Compare them through `models.normalize_id`.

Rows arrive ragged (the API omits trailing empty cells), so `Student.from_row` pads. It rejects rows *longer* than `FIELDS`, and `store._to_students` truncates-with-a-warning rather than dropping a student.

### Configuration lives in a database, described by a registry

`registry.py` is the single description of the config surface: for each key, its
kind, section, Ukrainian label, help text, required placeholders, and (for
lists) how many buttons per row the bot shows. The web UI renders its forms and
validation from it, and tests fail if code reads a key the registry does not
describe, or if the registry describes a key nobody reads.

Values live in `configstore` (SQLite, in the shared data volume). Lists are
**rows**, not a `;`-joined cell, and each option carries a stable id used as
inline-keyboard callback data — so reordering a list cannot repoint a keyboard
already sitting in someone's chat. `migrate_config.py` performs the one-off
import; until it runs, the bot reads `data/texts.json` as before.

Never render a config value with `|safe`. The three HTML fields go through
`webapp/telegram_html.render`, which re-emits Telegram's tag subset against a
whitelist and vets `href` schemes; whoever can edit the config must not thereby
be able to inject into the admin page.

### Editing is three steps, and both POSTs validate

`GET /edit/{key}` → `POST /edit/{key}` (review) → `POST /save/{key}`. The review
step carries the draft in a hidden `<textarea>` — not an `<input value>`, which
loses newlines — and **both** POSTs run `webapp.validation`, because the middle
step is a browser round trip and a stale tab can post straight to `/save`.

`webapp/validation.py` holds every rule that stops a save, each one standing for
a way the bot breaks in front of a student: a missing or extra `{0}` raises
`IndexError` mid-broadcast, an unsupported HTML tag makes Telegram reject the
whole message, a newline or duplicate in a button label makes the button stop
matching. Problems are errors (block) or warnings (shown, saved anyway).
Messages are Ukrainian and say what to do.

A revert is not a separate write path: `/edit/{key}?revert=<audit id>` prefills
the editor with the old value, so it goes through the same review and the same
validation as any other edit.

Writes are guarded by `SignedIn` plus a signed CSRF token; SameSite=Lax already
blocks a cross-site POST, and the token is the second lock.
`tests/test_webapp_routes.py` asserts both from the route table, so a new POST
added without a dependency fails the suite rather than shipping.

### Text indirection

`texts.get_text(KEY)` reads an in-memory dict; `texts.get_list(KEY)` returns a list's labels in order. Resolution is configstore → `data/texts.json` → `texts.FALLBACKS` → a visible `[KEY]` placeholder. When you add a `get_text` call for a new key, add a `registry.Field` for it and an entry in `FALLBACKS` — `tests/test_text_keys.py` enforces that every referenced key resolves.

Menu buttons are matched with `botfilters.TextEquals(key)`, which resolves the
label **per message**. That is what lets a config edit take effect without
restarting the bot, and it is why no label ever goes into a regex. A repeating
job calls `texts.refresh_if_stale()`, which reloads when the store's version
counter moves.

A new menu button needs a registry field, a handler, an entry in
`main.MENU_HANDLERS`, and one in `keyboards.MENU_BUTTON_KEYS`.

### Registration flow

One `ConversationHandler`. State constants are named for the question *about to be asked*, so handler `ask_X` is registered under state `ENTER_X` and stores the answer to the *previous* question before asking X.

A rejected answer re-asks **from the same state** and returns that state. Do not implement a retry by calling the previous handler: `ask_name` clears `user_data` and consults the sheet, so routing a typo through it restarts the conversation and costs a network round trip. (This is exactly the bug that `tests/test_handlers.py::TestAskSex::test_an_unreadable_number_explains_and_re_asks_in_place` guards.)

Event multi-select (`button_how_come`) keeps its state in the inline keyboard itself: a click toggles a `' ✅'` suffix and the selection is re-derived from the markup. That state also accepts typed text via `specified_visited_typed`.

Conversation state is persisted (`PicklePersistence` into `data/`), so a restart does not drop in-progress registrations.

### Who is an admin

Two sources, different in kind, unioned in `admins.py` — every check goes
through there so the bot and the web UI cannot disagree:

* `ADMIN_IDS` in `.env`, parsed once at import, tolerating any separator and
  always including `SUPER_ADMIN_ID`. Not editable from the web, deliberately:
  it is the way back in if a grant goes wrong.
* the `admins` table in the config store, granted from the Доступи page.

A bot **cannot** resolve `@username` to a chat id — the Bot API has no such
call — so granting access by username is an *invitation*, stored in
`admin_invites` and claimed in `webapp/auth` on that person's first login,
which is the only moment the username and the chat id arrive together. The
invitation is consumed there rather than left standing, because a username can
be released and taken by somebody else.

Nothing caches membership: `admins.granted_ids()` reads the store per call, so
a revocation lands on the revoked admin's next request rather than at the next
restart. `webapp/auth.env_admin_ids()` exists so the Доступи page and the
login check read the same list — the page showing one answer while the door
enforces another is the bug that shape invites.

`is_admin` in `main.py` consults both, so a web-granted admin can use the bot's
commands without a restart. Commands: `/spam_message`, `/cancel`, `/open_registration`, `/close_registration`, `/restart_bot`, `/list_jobs`. The registration-closed flag lives in `data/state.json`, not a global.

Broadcasts honour `RetryAfter` and report progress every `BROADCAST_PROGRESS_EVERY` recipients — not once per recipient, which doubled the message volume and the rate-limit pressure.

Never send student personal data into a Telegram message. Failure alerts carry a chat id and a reason; detail goes to the log.

Jobs are given tz-aware times via `main.local_time`, which resolves the offset per run; converting to UTC once using today's offset was an hour wrong for half the year. `zoneinfo` needs the `tzdata` package here — Alpine ships no system timezone database, so dropping it makes startup raise `ZoneInfoNotFoundError`.

## Secrets and personal data

`.env`, `service-account.json`, and `data/` are gitignored and must stay that way. `data/students.csv` holds real names, phone numbers, and Telegram handles — never commit it, and never echo its contents anywhere that leaves the machine. Committed credentials and student data were purged from history in Nov 2026; do not reintroduce the pattern.

## Testing notes

Tests use fakes, not the network: `tests/test_store.py` substitutes a `FakeSheets`, and `tests/test_handlers.py` drives handlers with fake update/context objects via `asyncio.run`. Nothing in the suite touches the real spreadsheet. If you change a sheet *write* path, it cannot be verified by the suite alone — ask the user before writing to their live sheet.
