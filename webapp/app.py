"""The configuration web UI.

Read-only in this pass: it renders what the bot will say, grouped the way the
conversation actually runs, so the configuration can be read as a script rather
than as a flat list of keys. Editing comes next.

It runs in its own container and shares only the data volume with the bot, so a
fault here cannot stop registrations.
"""

import logging
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import configstore
import registry
import texts
from registry import Kind
from webapp import telegram_html
from webapp.auth import (
    SESSION_COOKIE,
    SESSION_MAX_AGE,
    Admin,
    AuthError,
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


@app.get("/", response_class=HTMLResponse)
async def index(request: Request, admin: SignedIn):
    texts.refresh_if_stale()

    sections = []
    for group, fields in registry.groups():
        entries = []
        for field in fields:
            entries.append(
                {
                    "field": field,
                    "value": _value_of(field),
                    "options": _options_of(field) if field.is_list else [],
                    "rows": _rows(_options_of(field), field.columns)
                    if field.is_list
                    else [],
                    "missing": field.key not in texts.known_keys()
                    and not field.is_list,
                    # HTML fields are shown as Telegram will render them, with
                    # the source available underneath; escaping the markup
                    # instead would show the admin "&lt;a href=…&gt;".
                    "preview": telegram_html.render(_value_of(field))
                    if field.kind is Kind.HTML
                    else None,
                }
            )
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
            "Kind": Kind,
        },
    )


@app.get("/history", response_class=HTMLResponse)
async def history(request: Request, admin: SignedIn):
    entries = configstore.audit_log(limit=200) if configstore.exists() else []
    return templates.TemplateResponse(
        request,
        "history.html",
        {"admin": admin, "entries": entries, "labels": registry.BY_KEY},
    )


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
