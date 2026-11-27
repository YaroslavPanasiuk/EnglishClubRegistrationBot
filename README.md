# English Club Registration Bot

A Telegram bot that registers students for English Club, backed by a Google
Spreadsheet. All user-facing text is Ukrainian and is edited in the
spreadsheet, not in code.

## How it fits together

The spreadsheet is the database. One spreadsheet holds four ranges, each
configured in `.env`:

| Range | Contents |
| --- | --- |
| `REGISTRATION_RANGE_NAME` | Registered students, columns A:M |
| `RESERVE_RANGE_NAME` | Backup copy, written at startup |
| `SPAM_RANGE_NAME` | Broadcast recipient list |
| `TEXTS_RANGE_NAME` | Two-column key/value table of every bot string |

Ranges must be sheet-qualified (`Реєстрація!A1:M1000`), not bare (`A1:M1000`).

`data/` is a cache, not a source of truth: `texts.json` mirrors the texts range
and `students.csv` mirrors the registration range. Both are regenerated from
the spreadsheet on startup, and both are gitignored — `students.csv` contains
personal data and must never be committed.

### Modules

| File | Responsibility |
| --- | --- |
| `config.py` | Reads `.env`; parses admin ids |
| `sheets.py` | Sheets transport: auth, retries, range parsing |
| `store.py` | Registration operations |
| `models.py` | `FIELDS` schema and the `Student` record |
| `cache.py` | Local CSV mirror of the registration sheet |
| `texts.py` | In-memory store of the bot's strings |
| `keyboards.py` | Telegram keyboard construction |
| `validators.py` | Phone and name normalisation |
| `state.py` | Bot state that outlives the process |
| `main.py` | Handlers and wiring |

`models.FIELDS` is the single source of truth for the order of sheet columns
A:M, the positional layout a `Student` parses from, and the CSV header. Adding
or reordering a registration question means changing `FIELDS` and the
spreadsheet columns together. Build rows with `row_from_user_data`, never from
`context.user_data.values()` — the latter silently depends on the order of
assignments across nine handlers.

### Registration flow

One `ConversationHandler`. State constants are named for the question *about to
be asked*, so the handler `ask_X` is registered under state `ENTER_X` and stores
the answer to the *previous* question before asking X. A rejected answer
re-asks from the same state and says what was wrong.

Conversation state is persisted to `data/`, so restarting the bot does not drop
registrations that are mid-flow.

## Setup

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env    # then fill it in
```

You also need a Google service account:

1. Create one in Google Cloud Console and download its JSON key.
2. Save it as `service-account.json` (gitignored) and point
   `SERVICE_ACCOUNT_FILE` at it. Do **not** paste raw multi-line JSON into
   `.env` — python-dotenv reads it as the single character `{`. Where a key
   file is not usable (a container with uid remapping, or a host with no
   persistent filesystem), set `SERVICE_ACCOUNT_JSON_B64` to the
   base64-encoded key instead; it takes precedence. `run.sh` does this for you.
3. Share the spreadsheet with the service account's `client_email` as Editor.

Ranges must be sheet-qualified (`Реєстрація!A1:M1000`). `config.validate()`
refuses to start otherwise, because an unqualified range silently resolves
against the spreadsheet's first tab.

## Running

```bash
python main.py      # directly
./run.sh            # build and run in a container
```

`run.sh` stores `data/` in a named Docker volume rather than a bind mount:
under rootless Docker the host user maps to container uid 0, so a host-owned
bind mount is unwritable by the image's unprivileged user. To look inside it:

```bash
docker run --rm -v registration_bot_data:/d alpine ls -la /d
docker cp registration_bot:/app/data/students.csv .
```

Note that `docker run --env-file` does **not** strip quotes from values the way
python-dotenv does, so `ADMIN_IDS="111 222"` arrives with the quotes attached.
`config._env` strips them, but prefer unquoted values in `.env`.

`config.txt` holds the Ukrainian command descriptions to paste into BotFather.

## Tests

```bash
pip install -r requirements-dev.txt
pytest              # whole suite
pytest tests/test_models.py::TestRowFromUserData   # one class
pytest -k normalize_id                             # by name
ruff check .
```

`tests/test_text_keys.py` checks that every text key referenced in code exists
in `data/texts.json`, which catches the `[SOME_KEY]` placeholders users would
otherwise see in chat. It skips when the mirror is absent, since the mirror is
generated from the spreadsheet rather than committed.

## Commands

Users: `/start`, `/menu`, `/restart_registration` (clears your row so you can
register again).

Admins (`ADMIN_IDS` — chat ids separated by spaces, commas or semicolons;
`SUPER_ADMIN_ID` is always included): `/spam_message`, `/cancel`,
`/open_registration`, `/close_registration`, `/restart_bot`, `/list_jobs`.
Error reports go to `SUPER_ADMIN_ID`; student personal data never does.

`/close_registration` persists to `data/state.json`, so it survives a restart.

## Pending spreadsheet rows

`texts.FALLBACKS` carries built-in wording for keys the code needs that the
spreadsheet does not have yet. Anything defined in the sheet always wins. These
currently need a row in the `Репліки` tab, and the placeholder wording wants a
native review:

- `INVALID_PHONE` — shown when a phone number cannot be parsed
- `UNEXPECTED_ERROR` — shown when a handler raises

`pytest -rs` lists whatever is still pending.

## Configuration web UI

A second container serves a Ukrainian page where admins read (and, from the next
phase, edit) everything the bot says. It shares only the data volume with the
bot, so a fault in the web UI cannot stop registrations.

```bash
pip install -r requirements-web.txt
BOT_USERNAME=YourBotName uvicorn webapp.app:app --reload   # locally
./run-web.sh                                               # in a container
```

`run-web.sh` deliberately does **not** publish a host port. Caddy reaches the
container by name over a shared Docker network, so the only route in is through
the reverse proxy with TLS. The script joins whichever network the `caddy`
container is already on; set `WEB_NETWORK` to override.

Add to the Caddyfile and reload:

```caddyfile
englishclub.yarosiuk.duckdns.org {
    encode zstd gzip
    reverse_proxy registration_config:8000
}
```

### Before the login button works

1. Add `BOT_USERNAME=<bot name without @>` to `.env`.
2. Tell BotFather the domain: `/setdomain`, then
   `englishclub.yarosiuk.duckdns.org`. The Telegram Login Widget silently
   refuses to render for an unregistered domain, so this step is not optional.

No DNS work is needed: a DuckDNS account answers for every subdomain of its
name, so `englishclub.yarosiuk.duckdns.org` already resolves to the server.

Access is gated on `ADMIN_IDS`: the widget's signature is verified against the
bot token, the payload's age is checked, and the id must be an admin. Sessions
are signed cookies, and admin membership is re-checked on every request — so
removing someone from `ADMIN_IDS` locks them out immediately.

`SESSION_SECRET` is optional; without it a key is derived from the bot token,
which means rotating the token signs everyone out.

Note that stock Caddy has no rate limiting (it needs a plugin), so there is none
in front of the login endpoint. The endpoint only accepts Telegram-signed
payloads, but add the plugin if you want the extra layer.

### Migrating configuration off the spreadsheet

```bash
python migrate_config.py --check    # report, change nothing
python migrate_config.py            # import, then verify the round trip
```

Until this runs there is no database and the bot reads `data/texts.json` exactly
as before. Afterwards the database wins, the JSON file remains the fallback, and
edits reach the running bot within about 15 seconds without a restart.
