# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

Telegram bot (python-telegram-bot v20, polling mode) that registers students for an English Club. A Google Spreadsheet is the real database; `data/` holds a local cache. All user-facing text is Ukrainian and lives in the spreadsheet, not in code.

## Commands

```bash
./run.sh                  # build + run in Docker (mounts ./data into the container)
python main.py            # run directly; needs .env, credentials.json, token.json present
pip install -r requirements.txt
./commit.sh               # git add . && commit -m "autocommit" && push origin main
```

There are no tests, linter, or build step. Deployment target is a worker process (`Procfile`: `worker: python main.py`).

Note: `requirements.txt` is incomplete — `main.py` also imports `pytz` and `requests`. Add them if you touch dependency setup.

Branches: work happens on `main`; the "main branch" metadata says `master` but `master` is not what is used.

## Architecture

Everything is in `main.py` (~930 lines), plus `config.py` which is only `os.getenv` passthrough for `.env`.

**Google Sheets is the source of truth.** One spreadsheet (`SAMPLE_SPREADSHEET_ID`) with four named ranges, each configured via `.env`:
- `REGISTRATION_RANGE_NAME` — registered students (columns A:M, header in row 1)
- `RESERVE_RANGE_NAME` — backup copy, written by `backup_table()` at startup
- `SPAM_RANGE_NAME` — "Users to spam" tab: broadcast recipient list, and also searched by `find_student`
- `TEXTS_RANGE_NAME` — two-column key/value table of every bot string

Sheets access is **hand-rolled REST over `requests`**, not the `googleapiclient` service object (despite the imports): `get_sheets_values()` / the PUT calls in `add_student`, `backup_table`, `remove_student` build URLs directly and pass `creds.token` as a bearer header. Each of those calls monkey-patches `socket.getaddrinfo` to force IPv4 (the container is also run with IPv6 disabled) — keep that pattern if you add a new Sheets call. OAuth creds come from `credentials.json` + a cached `token.json`; an expired token with no refresh token falls back to `InstalledAppFlow.run_local_server`, which will hang a headless deploy.

**Text lookup.** `get_text(KEY)` reads `data/texts.json` on every call and returns `"[KEY]"` when a key is missing, so missing strings surface in the UI rather than crashing. `update_texts()` refreshes that file from the sheet at startup; if the fetch fails the previous cached file is reused. Multi-choice option lists (`UNIVERSITIES`, `COURSES`, `ENGLISH_LEVELS`, `ADVERTISEMENTS`, `ATTITUDES`, `OUR_EVENTS`) are single sheet cells split on `"; "`.

Two consequences worth remembering:
- `main()` calls `get_text()` while *registering* handlers — menu buttons are matched with `filters.Regex(f"^{get_text('…_BUTTON')}$")`. Changing a button label in the sheet requires a bot restart (`/restart_bot` re-execs the process).
- Adding a new menu button means: new row in the texts sheet, a handler, a `MessageHandler` registration, and an entry in `get_menu_markup()`.

**Registration flow** is one `ConversationHandler`. State constants are named for the question *about to be asked*, so handler `ask_X` is registered under state `ENTER_X` but stores the answer to the *previous* question before asking X. Validation is done by re-invoking the previous handler (e.g. `ask_sex` calls `ask_phone` again if the phone is not 12 digits), so a handler can run both as a state transition and as a retry.

**Column order is load-bearing.** `exit_conversation` submits the row as `list(context.user_data.values())` — it relies on the dict insertion order of the `context.user_data[...]` assignments spread across the handlers matching spreadsheet columns A:M (`id, name, phone, nickname, sex, uni, course, visited, specified_visited, how_come, english_level, religious, registration_time`). Adding or reordering a question requires changing the sheet columns, the `Student.__init__` positional indices, and the assignment order together.

**Event multi-select** (`button_how_come`) stores state in the inline keyboard itself: clicking toggles a `' ✅'` suffix on a button's text, and the joined set of checked labels is re-derived from the markup into `user_data['specified_visited']`. There is no separate selection state.

**Gendered copy.** `get_visited_text` / `get_ask_how_come_text` / `get_default_visited_text` pick a `_MALE` or `_FEMALE` text key by comparing `user_data['sex']` against `get_text('FEMALE')`, so the sheet's `MALE`/`FEMALE` values must exactly match the sex buttons.

**Admin surface.** `is_admin()` checks the chat id against space-separated `ADMIN_IDS`; `SUPER_ADMIN_ID` is where tracebacks and per-recipient broadcast progress are reported. Admin commands: `/spam_message` (copies the admin's next message to every id in the spam range, with per-recipient `Forbidden`/`BadRequest` reporting), `/cancel`, `/open_registration`, `/close_registration` (toggles the in-memory `REGISTRATION_IS_CLOSED` global — not persisted across restarts), `/restart_bot`, `/list_jobs`. User commands: `/start`, `/menu`, `/restart_registration` (deletes the user's sheet row so they can register again). `config.txt` holds the Ukrainian command descriptions for BotFather.

**Jobs** use the PTB job queue and must be given UTC times — `get_utc_time(h, m)` converts from `Europe/Kiev`. Currently only two heartbeat messages to the super admin.

## Secrets

`.env` is gitignored, but `credentials.json`, `token.json`, and `data/students.csv` (real names, phone numbers, Telegram handles) are **committed**. Do not add new personal data to the repo, and do not echo `data/students.csv` contents into output that leaves the machine.
