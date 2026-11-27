"""The configuration web UI.

It renders what the bot will say, grouped the way the conversation actually
runs, so the configuration reads as a script rather than as a flat list of
keys.

Editing is three steps, not one: the form, a review of what will change, then
the save. The middle step exists because these strings go straight to real
people the moment they are written -- nobody gets to proofread between the save
and the next student pressing /start. Validation runs on both POSTs; the review
step carries the proposed value in a hidden field, so the value that is checked
is never assumed to be the value that arrives.

It runs in its own container and shares only the data volume with the bot, so a
fault here cannot stop registrations.
"""

import json
import logging
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import configstore
import registry
import texts
from registry import Kind
from webapp import diff, telegram_html, validation
from webapp.auth import (
    SESSION_COOKIE,
    SESSION_MAX_AGE,
    Admin,
    AuthError,
    all_admin_ids,
    csrf_is_valid,
    env_admin_ids,
    issue_csrf,
    issue_session,
    read_session,
    verify_widget_payload,
)

logger = logging.getLogger(__name__)

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=str(HERE / "templates"))

# No docs and no schema endpoint: /openapi.json is served by default even when
# docs_url is disabled, and it publishes the whole route map to anyone.
app = FastAPI(
    title="English Club — налаштування",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")


def bot_username() -> str:
    """The bot the login widget should use. Required for the widget to render."""
    import os

    return os.getenv("BOT_USERNAME", "")


def current_admin(request: Request) -> Admin:
    admin = read_session(request.cookies.get(SESSION_COOKIE))
    if admin is None:
        raise HTTPException(status_code=307, headers={"Location": "/login"})
    return admin


#: The signed-in admin, or a redirect to the login page.
SignedIn = Annotated[Admin, Depends(current_admin)]


@app.exception_handler(HTTPException)
async def redirect_unauthenticated(request: Request, exc: HTTPException):
    """Send signed-out visitors to the login page instead of showing a 307 body."""
    if exc.status_code == 307 and "Location" in (exc.headers or {}):
        return RedirectResponse(exc.headers["Location"], status_code=307)
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code,
                        headers=exc.headers)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    """Headers the reverse proxy should not be relied on to add.

    The CSP allows Telegram's widget script and frame, which the login page
    needs, and nothing else -- no inline script, no other origins.
    """
    response: Response = await call_next(request)
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; "
        "script-src 'self' https://telegram.org; "
        "frame-src https://oauth.telegram.org https://telegram.org; "
        "img-src 'self' https://t.me https://telegram.org data:; "
        "style-src 'self'; base-uri 'none'; form-action 'self'",
    )
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("X-Frame-Options", "DENY")
    return response


@app.get("/healthz")
async def healthz():
    """Liveness, plus whether the store has been migrated yet."""
    return {
        "ok": True,
        "config_db": configstore.exists(),
        "config_version": configstore.config_version(),
        "keys": len(texts.known_keys()),
    }


@app.get("/login", response_class=HTMLResponse)
async def login(request: Request, error: str | None = None):
    if read_session(request.cookies.get(SESSION_COOKIE)):
        return RedirectResponse("/", status_code=303)
    return templates.TemplateResponse(
        request, "login.html", {"bot_username": bot_username(), "error": error}
    )


@app.get("/auth/telegram")
async def auth_telegram(request: Request):
    """Where the Telegram Login Widget sends the signed payload."""
    try:
        admin = verify_widget_payload(dict(request.query_params))
    except AuthError as exc:
        logger.warning("login refused: %s", exc)
        return RedirectResponse(f"/login?error={exc}", status_code=303)

    response = RedirectResponse("/", status_code=303)
    response.set_cookie(
        SESSION_COOKIE,
        issue_session(admin),
        max_age=SESSION_MAX_AGE,
        httponly=True,
        secure=True,
        samesite="lax",
        path="/",
    )
    return response


@app.get("/logout")
async def logout():
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


def _value_of(field: registry.Field) -> str:
    return texts.get_text(field.key)


def _options_of(field: registry.Field) -> list[str]:
    return texts.get_list(field.key)


def _rows(labels: list[str], columns: int) -> list[list[str]]:
    """Group option labels the way the bot's keyboard will show them."""
    columns = max(1, columns)
    return [labels[i : i + columns] for i in range(0, len(labels), columns)]


def _entry(field: registry.Field, value: str | None = None) -> dict:
    """One field as the page shows it: value, keyboard preview, rendered HTML.

    ``value`` overrides what is stored, which is how the review step previews a
    change that has not been saved.
    """
    if field.is_list:
        labels = (
            validation.parse_options(value) if value is not None else _options_of(field)
        )
        return {
            "field": field,
            "value": "\n".join(labels),
            "options": labels,
            "rows": _rows(labels, field.columns),
            "missing": not labels,
            "preview": None,
        }
    current = _value_of(field) if value is None else value
    return {
        "field": field,
        "value": current,
        "options": [],
        "rows": [],
        "missing": field.key not in texts.known_keys() if value is None else False,
        # HTML fields are shown as Telegram will render them, with the source
        # available underneath; escaping the markup instead would show the admin
        # "&lt;a href=…&gt;".
        "preview": telegram_html.render(current) if field.kind is Kind.HTML else None,
    }


def _button_labels() -> dict[str, str]:
    """Every label the bot matches incoming messages against, by key.

    Passed to validation so saving a label that already belongs to another
    button is refused rather than quietly shadowing it.
    """
    return {
        f.key: texts.get_text(f.key)
        for f in registry.FIELDS
        if f.kind in (Kind.BUTTON, Kind.ANSWER) and not f.deprecated
    }


def _field_or_404(key: str) -> registry.Field:
    field = registry.get(key)
    if field is None or field.deprecated:
        raise HTTPException(status_code=404, detail=f"Невідомий ключ: {key}")
    return field


def _stored_text(field: registry.Field) -> str:
    """The current value in the form the editor shows it: lists one per line."""
    if field.is_list:
        return "\n".join(_options_of(field))
    return _value_of(field)


def _as_editor_text(field: registry.Field, raw: str | None) -> str:
    """An audit log value turned back into editor text.

    List changes are recorded as a JSON array, because that is the only honest
    representation of an ordered set; the editor wants one per line.
    """
    if raw is None:
        return ""
    if not field.is_list:
        return raw
    try:
        labels = json.loads(raw)
    except (TypeError, ValueError):
        return raw
    return "\n".join(str(label) for label in labels)


@app.get("/", response_class=HTMLResponse)
async def index(request: Request, admin: SignedIn, saved: str | None = None):
    texts.refresh_if_stale()

    sections = []
    for group, fields in registry.groups():
        entries = [_entry(field) for field in fields]
        sections.append(
            {
                "id": group.value,
                "title": registry.GROUP_LABELS_UK[group],
                "help": registry.GROUP_HELP_UK[group],
                "entries": entries,
                "numbered": group is registry.Group.REGISTRATION,
            }
        )

    greeting = texts.get_text("INTRODUCTION")
    return templates.TemplateResponse(
        request,
        "config.html",
        {
            "admin": admin,
            "sections": sections,
            "greeting": telegram_html.render(greeting),
            "deprecated": [
                {"field": f, "value": texts.get_text(f.key)}
                for f in registry.deprecated_fields()
            ],
            "store_is_live": configstore.exists(),
            "saved": registry.get(saved) if saved else None,
            "Kind": Kind,
        },
    )


# ------------------------------------------------------------------ admins --


def _admins_page(
    request: Request,
    admin: Admin,
    problems: list[validation.Problem] | None = None,
    draft: str = "",
) -> HTMLResponse:
    from config import SUPER_ADMIN_CHAT_ID

    granted = configstore.admins()
    return templates.TemplateResponse(
        request,
        "admins.html",
        {
            "admin": admin,
            # Shown first, and not revocable here: .env is the way back in.
            "from_env": [
                {
                    "chat_id": chat_id,
                    "is_super": chat_id == SUPER_ADMIN_CHAT_ID,
                    "is_you": chat_id == admin.chat_id,
                }
                for chat_id in sorted(env_admin_ids())
            ],
            "granted": [entry | {"is_you": entry["chat_id"] == admin.chat_id}
                        for entry in granted],
            "invites": configstore.admin_invites(),
            "problems": problems or [],
            "draft": draft,
            "csrf": issue_csrf(admin),
        },
    )


@app.get("/admins", response_class=HTMLResponse)
async def admins_page(request: Request, admin: SignedIn):
    return _admins_page(request, admin)


@app.post("/admins/invite", response_class=HTMLResponse)
async def invite_admin(
    request: Request,
    admin: SignedIn,
    username: Annotated[str, Form()] = "",
    csrf: Annotated[str, Form()] = "",
):
    """Invite a username. It becomes access on that person's first login."""
    if not csrf_is_valid(csrf, admin):
        raise HTTPException(status_code=400, detail="Форма застаріла. Відкрийте її заново.")

    handle = configstore.normalise_username(username)
    invited = {entry["username"] for entry in configstore.admin_invites()}
    granted = {entry["username"] for entry in configstore.admins()}
    problems = validation.check_username(
        handle,
        already_admin=handle in granted,
        already_invited=handle in invited,
    )
    if validation.blocking(problems):
        return _admins_page(request, admin, problems, draft=username)

    configstore.invite_admin(handle, admin.username or str(admin.chat_id))
    return RedirectResponse(f"/admins?invited={handle}", status_code=303)


@app.post("/admins/revoke", response_class=HTMLResponse)
async def revoke_admin(
    request: Request,
    admin: SignedIn,
    chat_id: Annotated[str, Form()] = "",
    username: Annotated[str, Form()] = "",
    csrf: Annotated[str, Form()] = "",
):
    """Take back access, or cancel an invitation that has not been used."""
    if not csrf_is_valid(csrf, admin):
        raise HTTPException(status_code=400, detail="Форма застаріла. Відкрийте її заново.")

    author = admin.username or str(admin.chat_id)

    if username:
        configstore.cancel_invite(username, author)
        return RedirectResponse("/admins", status_code=303)

    try:
        target = int(chat_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Некоректний ідентифікатор.") from None

    if target == admin.chat_id:
        return _admins_page(
            request, admin,
            [validation.Problem("error", "Не можна забрати доступ у себе.")],
        )
    if target in env_admin_ids():
        # Not ours to take: it comes from ADMIN_IDS, and pretending otherwise
        # would show a revocation that the next request undoes.
        return _admins_page(
            request, admin,
            [validation.Problem(
                "error",
                "Цей доступ задано у файлі .env на сервері, тому звідси його не "
                "забрати. Приберіть ідентифікатор з ADMIN_IDS і перезапустіть бота.",
            )],
        )

    configstore.revoke_admin(target, author)
    return RedirectResponse("/admins", status_code=303)


@app.get("/commands", response_class=HTMLResponse)
async def commands(request: Request, admin: SignedIn):
    """What the bot can be told to do.

    Read-only, and deliberately so: a command exists because a handler is
    registered for it, which is a change in the bot's code rather than in its
    configuration.
    """
    return templates.TemplateResponse(
        request,
        "commands.html",
        {
            "admin": admin,
            "admin_commands": registry.admin_commands(),
            "public_commands": registry.public_commands(),
            "admin_count": len(all_admin_ids()),
        },
    )


@app.get("/history", response_class=HTMLResponse)
async def history(request: Request, admin: SignedIn):
    raw = configstore.audit_log(limit=200) if configstore.exists() else []
    entries = []
    for entry in raw:
        field = registry.get(entry["key"])
        is_access = entry["key"] == configstore.ADMIN_AUDIT_KEY
        entries.append(
            entry
            | {
                # List changes are stored as a JSON array; an admin should read
                # the options, not the array.
                "old_shown": _for_reading(field, entry["old_value"]),
                "new_shown": _for_reading(field, entry["new_value"]),
                # An access change is not a text, so it has no key worth showing
                # and nothing to revert to -- access is managed on its own page.
                "title": "Доступи" if is_access else (
                    field.name_uk if field else entry["key"]
                ),
                "show_key": not is_access,
                "revertable": field is not None and entry["old_value"] is not None,
            }
        )
    return templates.TemplateResponse(
        request,
        "history.html",
        {"admin": admin, "entries": entries, "labels": registry.BY_KEY},
    )


def _for_reading(field: registry.Field | None, raw: str | None) -> str:
    """An audit value as prose, for the history page."""
    if raw is None:
        return ""
    if field is None or not field.is_list:
        return raw
    try:
        labels = json.loads(raw)
    except (TypeError, ValueError):
        return raw
    return " · ".join(str(label) for label in labels)


@app.get("/export.json")
async def export(admin: SignedIn):
    """The flat backup format, so the database is never the only copy."""
    if configstore.exists():
        mapping = configstore.export_mapping()
    else:
        mapping = {key: texts.get_text(key) for key in sorted(texts.known_keys())}
    return JSONResponse(
        mapping,
        headers={"Content-Disposition": 'attachment; filename="texts.json"'},
    )


# ----------------------------------------------------------------- editing --


def _edit_page(
    request: Request,
    admin: Admin,
    field: registry.Field,
    draft: str,
    problems: list[validation.Problem] | None = None,
    reverting: dict | None = None,
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "edit.html",
        {
            "admin": admin,
            "field": field,
            "draft": draft,
            "stored": _stored_text(field),
            "problems": problems or [],
            "csrf": issue_csrf(admin),
            "reverting": reverting,
            "limit": field.max_length,
            "Kind": Kind,
        },
    )


@app.get("/edit/{key}", response_class=HTMLResponse)
async def edit_form(request: Request, admin: SignedIn, key: str, revert: int | None = None):
    """The editor for one field, optionally prefilled from the history."""
    texts.refresh_if_stale()
    field = _field_or_404(key)

    reverting = None
    draft = _stored_text(field)
    if revert is not None:
        entry = configstore.audit_entry(revert)
        if entry is None or entry["key"] != key:
            raise HTTPException(status_code=404, detail="Такої зміни немає.")
        # Prefilling the editor rather than writing straight back means a revert
        # goes through exactly the same validation and review as any other edit.
        draft = _as_editor_text(field, entry["old_value"])
        reverting = entry

    return _edit_page(request, admin, field, draft, reverting=reverting)


def _validate(field: registry.Field, draft: str) -> list[validation.Problem]:
    if field.is_list:
        return validation.check_options(field, validation.parse_options(draft))
    return validation.check_value(field, draft, other_labels=_button_labels())


@app.post("/edit/{key}", response_class=HTMLResponse)
async def edit_review(
    request: Request,
    admin: SignedIn,
    key: str,
    value: Annotated[str, Form()] = "",
    csrf: Annotated[str, Form()] = "",
    back: Annotated[str, Form()] = "",
):
    """Check the draft and show what will change. Nothing is written here."""
    texts.refresh_if_stale()
    field = _field_or_404(key)
    if not csrf_is_valid(csrf, admin):
        raise HTTPException(status_code=400, detail="Форма застаріла. Відкрийте її заново.")

    if back:
        # The review step's way back, carrying the draft so it is not retyped.
        return _edit_page(request, admin, field, _normalise(field, value))

    problems = _validate(field, value)
    if validation.blocking(problems):
        return _edit_page(request, admin, field, value, problems)

    stored = _stored_text(field)
    normalised = _normalise(field, value)
    if normalised == stored:
        return RedirectResponse(f"/#{field.key}", status_code=303)

    return templates.TemplateResponse(
        request,
        "review.html",
        {
            "admin": admin,
            "field": field,
            "draft": normalised,
            "stored": stored,
            "problems": problems,
            "csrf": issue_csrf(admin),
            "entry": _entry(field, normalised),
            "was": _entry(field),
            "diff": diff.rows(stored, normalised),
            "single_line": diff.is_single_line(stored, normalised),
            "Kind": Kind,
        },
    )


def _normalise(field: registry.Field, value: str) -> str:
    """What will actually be stored.

    Button and answer labels are compared verbatim against what Telegram sends
    back, so a trailing space in the stored value is a button that never
    matches. The review step shows the normalised form, not the raw input.
    """
    if field.is_list:
        return "\n".join(validation.parse_options(value))
    if field.kind in (Kind.BUTTON, Kind.ANSWER):
        return value.strip()
    return value.replace("\r\n", "\n")


@app.post("/save/{key}")
async def save(
    request: Request,
    admin: SignedIn,
    key: str,
    value: Annotated[str, Form()] = "",
    csrf: Annotated[str, Form()] = "",
):
    """Write the change. Re-validated, because the review step is a round trip."""
    field = _field_or_404(key)
    if not csrf_is_valid(csrf, admin):
        raise HTTPException(status_code=400, detail="Форма застаріла. Відкрийте її заново.")

    problems = _validate(field, value)
    if validation.blocking(problems):
        # Should not happen through the UI; it does happen to a stale tab or a
        # hand-made request, and refusing is the only safe answer.
        logger.warning("refused a save of %s: %s", key, problems[0].message)
        return _edit_page(request, admin, field, value, problems)

    author = admin.username or str(admin.chat_id)
    if field.is_list:
        configstore.set_options(key, validation.parse_options(value), author)
    else:
        configstore.set_text(key, _normalise(field, value), author)

    texts.refresh_if_stale()
    logger.info("%s saved %s", author, key)
    return RedirectResponse(f"/?saved={key}#{key}", status_code=303)
