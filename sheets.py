"""Google Sheets access through a service account.

This replaces a hand-rolled REST layer that built URLs by hand, passed a bearer
token from a user OAuth flow, and monkey-patched ``socket.getaddrinfo`` around
every call. That patch was installed and restored *inside* a ``try``, so any
request failure -- the exact case it existed for -- left it installed process
wide, and each subsequent call then captured the patched function as its
"original", nesting the wrapper deeper. It also did not do what its comment
claimed: taking ``[:1]`` of the resolver results keeps whichever address family
comes first, not IPv4. IPv6 is disabled at the container level instead.

Ranges are always sheet-qualified (``Реєстрація!A1:M1000``). Derived ranges keep
the sheet name quoted, because two of the tabs have spaces or Cyrillic names.
"""

import base64
import binascii
import json
import logging
import random
import re
import time
from typing import Dict, List, Optional, Sequence

from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from config import (
    SAMPLE_SPREADSHEET_ID,
    SCOPES,
    SERVICE_ACCOUNT_FILE,
    SERVICE_ACCOUNT_JSON_B64,
)

logger = logging.getLogger(__name__)

Rows = List[List[str]]

#: Status codes worth retrying: rate limits and transient backend failures.
RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
MAX_ATTEMPTS = 4

_service = None

_RANGE_PATTERN = re.compile(
    r"^(?:'(?P<quoted>[^']+)'|(?P<plain>[^!]+))!"
    r"(?P<start_col>[A-Z]+)(?P<start_row>\d+):"
    r"(?P<end_col>[A-Z]+)(?P<end_row>\d*)$"
)


class SheetsError(RuntimeError):
    """Raised when a Sheets call fails after exhausting retries."""


def _quote_sheet(name: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_]+", name):
        return name
    return "'" + name.replace("'", "''") + "'"


class SheetRange:
    """A parsed ``Sheet!A1:M1000`` reference."""

    def __init__(self, sheet: str, start_col: str, start_row: int, end_col: str,
                 end_row: Optional[int]):
        self.sheet = sheet
        self.start_col = start_col
        self.start_row = start_row
        self.end_col = end_col
        self.end_row = end_row

    @classmethod
    def parse(cls, range_name: str) -> "SheetRange":
        match = _RANGE_PATTERN.match((range_name or "").strip())
        if not match:
            raise ValueError(
                f"range {range_name!r} must be sheet-qualified, e.g. 'Registration!A1:M1000'"
            )
        end_row = match.group("end_row")
        return cls(
            sheet=match.group("quoted") or match.group("plain"),
            start_col=match.group("start_col"),
            start_row=int(match.group("start_row")),
            end_col=match.group("end_col"),
            end_row=int(end_row) if end_row else None,
        )

    def rebased(self, start_row: int) -> str:
        """The same columns, starting at ``start_row`` and running to the end."""
        tail = str(self.end_row) if self.end_row else ""
        return f"{_quote_sheet(self.sheet)}!{self.start_col}{start_row}:{self.end_col}{tail}"

    def __str__(self) -> str:
        tail = str(self.end_row) if self.end_row else ""
        return (f"{_quote_sheet(self.sheet)}!{self.start_col}{self.start_row}:"
                f"{self.end_col}{tail}")


def _values():
    """The cached spreadsheets().values() endpoint.

    Credentials used to be re-read from disk on every single request; a single
    student lookup cost two token loads and two full sheet fetches.
    """
    global _service
    if _service is None:
        if not SCOPES:
            raise SheetsError("SCOPES is not configured")
        credentials = _credentials()
        _service = build("sheets", "v4", credentials=credentials, cache_discovery=False)
        logger.info("authenticated to Sheets as %s", credentials.service_account_email)
    return _service.spreadsheets().values()


def _credentials():
    """Build service-account credentials from an env var or a key file.

    The env var is preferred because it works where a key file does not: under
    a container runtime with uid remapping a bind-mounted 0600 key is
    unreadable, and a managed host may have no persistent filesystem at all.
    It holds base64 so the value stays on one line -- raw multi-line JSON is
    unreadable both to python-dotenv and to `docker run --env-file`.
    """
    scopes = SCOPES.split()
    if SERVICE_ACCOUNT_JSON_B64:
        try:
            info = json.loads(base64.b64decode(SERVICE_ACCOUNT_JSON_B64))
        except (ValueError, binascii.Error) as exc:
            raise SheetsError(
                f"SERVICE_ACCOUNT_JSON_B64 is not valid base64-encoded JSON: {exc}"
            ) from exc
        return service_account.Credentials.from_service_account_info(info, scopes=scopes)

    try:
        return service_account.Credentials.from_service_account_file(
            SERVICE_ACCOUNT_FILE, scopes=scopes
        )
    except OSError as exc:
        raise SheetsError(
            f"could not read the service account key at {SERVICE_ACCOUNT_FILE!r}: {exc}. "
            f"Set SERVICE_ACCOUNT_JSON_B64 instead when the file is not readable "
            f"(for example inside a container with uid remapping)."
        ) from exc


def _call(description: str, request_factory):
    """Execute a Sheets request, retrying rate limits and backend errors."""
    last_error: Optional[Exception] = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return request_factory().execute()
        except HttpError as exc:
            status = getattr(exc.resp, "status", None)
            if status not in RETRYABLE_STATUS or attempt == MAX_ATTEMPTS:
                raise SheetsError(f"{description} failed: {exc}") from exc
            last_error = exc
        except OSError as exc:  # socket/DNS/TLS failures
            if attempt == MAX_ATTEMPTS:
                raise SheetsError(f"{description} failed: {exc}") from exc
            last_error = exc
        delay = min(2 ** attempt, 16) + random.uniform(0, 0.5)
        logger.warning("%s failed (%s); retry %d/%d in %.1fs",
                       description, last_error, attempt, MAX_ATTEMPTS - 1, delay)
        time.sleep(delay)
    raise SheetsError(f"{description} failed: {last_error}")


def read_range(range_name: str) -> Rows:
    """Return the range's rows as strings.

    Trailing empty cells are omitted by the API, so rows are ragged; callers
    pad via ``Student.from_row``.
    """
    reference = str(SheetRange.parse(range_name))
    response = _call(
        f"read {reference}",
        lambda: _values().get(spreadsheetId=SAMPLE_SPREADSHEET_ID, range=reference),
    )
    rows = response.get("values", []) or []
    return [["" if cell is None else str(cell) for cell in row] for row in rows]


def append_row(range_name: str, values: Sequence[str]) -> None:
    """Append one row, letting the server allocate it.

    The previous implementation read the sheet to compute the next row number
    and then wrote to that exact row with an *unqualified* range, so it targeted
    the spreadsheet's first tab rather than the registration tab, and two
    concurrent registrations computed the same row and overwrote each other.
    """
    reference = str(SheetRange.parse(range_name))
    _call(
        f"append to {reference}",
        lambda: _values().append(
            spreadsheetId=SAMPLE_SPREADSHEET_ID,
            range=reference,
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body={"values": [list(values)]},
        ),
    )


def replace_range(range_name: str, rows: Sequence[Sequence[str]]) -> None:
    """Overwrite a range with ``rows`` and clear whatever sat below them.

    Stale rows used to be covered by writing a fixed ten blank rows, which left
    leftovers whenever more than ten rows had been removed. The new rows are
    written first and only then is the tail cleared, so a failure mid-way leaves
    the data intact rather than truncated.
    """
    parsed = SheetRange.parse(range_name)
    payload = [[("" if cell is None else str(cell)) for cell in row] for row in rows]
    if payload:
        target = parsed.rebased(parsed.start_row)
        _call(
            f"write {len(payload)} rows to {target}",
            lambda: _values().update(
                spreadsheetId=SAMPLE_SPREADSHEET_ID,
                range=target,
                valueInputOption="USER_ENTERED",
                body={"values": payload},
            ),
        )
    tail_start = parsed.start_row + len(payload)
    if parsed.end_row is not None and tail_start > parsed.end_row:
        return
    tail = parsed.rebased(tail_start)
    _call(f"clear {tail}", lambda: _values().clear(
        spreadsheetId=SAMPLE_SPREADSHEET_ID, range=tail, body={}))


def read_key_values(range_name: str) -> Dict[str, str]:
    """Read a two-column key/value range (the texts tab)."""
    return {row[0]: row[1] for row in read_range(range_name) if len(row) >= 2 and row[0]}
