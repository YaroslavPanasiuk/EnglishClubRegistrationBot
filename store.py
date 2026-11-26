"""Registration data operations, on top of the Sheets client.

Everything here used to be pandas DataFrame manipulation inside main.py. The
DataFrames existed only to read a list of rows, filter one out, and deduplicate
by id -- so they are gone, along with the pandas/numpy dependency, which also
removes a from-source numpy build from the Alpine image.

The spreadsheet's own header row is preserved verbatim on write: it is Ukrainian
and people read it. ``models.FIELDS`` governs column *order*, not these labels.
"""

import logging
from typing import Dict, List, Optional, Sequence, Tuple

import cache
import sheets
import texts
from config import (
    REGISTRATION_RANGE_NAME,
    RESERVE_RANGE_NAME,
    SPAM_RANGE_NAME,
    TEXTS_RANGE_NAME,
)
from models import FIELDS, Student, normalize_id

logger = logging.getLogger(__name__)

#: Fallback header if a sheet is completely empty.
DEFAULT_HEADER: List[str] = list(FIELDS)


def _looks_like_header(row: Sequence[str]) -> bool:
    return bool(row) and str(row[0]).strip().lower() == "id"


def _split_header(rows: Sequence[Sequence[str]]) -> Tuple[List[str], List[List[str]]]:
    """Separate a sheet's header row from its data rows.

    Blank rows are dropped: the old writers padded ranges with empty rows to
    clear stale data, and those come back on the next read.
    """
    cleaned = [list(row) for row in rows if any(str(cell).strip() for cell in row)]
    if not cleaned:
        return list(DEFAULT_HEADER), []
    if _looks_like_header(cleaned[0]):
        return cleaned[0], cleaned[1:]
    return list(DEFAULT_HEADER), cleaned


def _to_students(rows: Sequence[Sequence[str]]) -> List[Student]:
    """Parse sheet rows into Students, keeping going past a bad one.

    A row wider than FIELDS is truncated rather than dropped -- losing a
    student outright is worse than losing a trailing column -- but it is logged,
    because it means the configured range has been widened past the schema.
    """
    students: List[Student] = []
    for index, row in enumerate(rows):
        cells = list(row)
        if len(cells) > len(FIELDS):
            logger.warning(
                "row %d has %d columns, schema expects %d; ignoring the extra ones",
                index + 1, len(cells), len(FIELDS),
            )
            cells = cells[: len(FIELDS)]
        try:
            students.append(Student.from_row(cells))
        except ValueError as exc:
            logger.error("skipping malformed sheet row %d: %s", index + 1, exc)
    return students


def registered_students() -> List[Student]:
    header, rows = _split_header(sheets.read_range(REGISTRATION_RANGE_NAME))
    return _to_students(rows)


def registration_header() -> List[str]:
    header, _ = _split_header(sheets.read_range(REGISTRATION_RANGE_NAME))
    return header


def spam_recipients() -> List[Tuple[str, str]]:
    """``(chat_id, name)`` pairs from the broadcast tab, skipping blank ids."""
    _, rows = _split_header(sheets.read_range(SPAM_RANGE_NAME))
    recipients = []
    for row in rows:
        chat_id = normalize_id(row[0] if row else "")
        if not chat_id:
            continue
        name = str(row[1]).strip() if len(row) > 1 else ""
        recipients.append((chat_id, name or chat_id))
    return recipients


def find_student(telegram_id: object) -> Optional[Student]:
    """Look up a student in the registration tab, then the broadcast tab."""
    wanted = normalize_id(telegram_id)
    if not wanted:
        return None
    for student in registered_students():
        if student.id == wanted:
            return student
    for chat_id, name in spam_recipients():
        if chat_id == wanted:
            return Student.from_row([chat_id, name])
    return None


def register(row: Sequence[str]) -> None:
    """Append a registration, then mirror it into the local cache."""
    sheets.append_row(REGISTRATION_RANGE_NAME, row)
    student = Student.from_row(list(row))
    cache.append_student(student)
    logger.info("registered %s", student.id)


def unregister(telegram_id: object) -> bool:
    """Remove a student's row. Returns True if a row was actually removed."""
    wanted = normalize_id(telegram_id)
    header, rows = _split_header(sheets.read_range(REGISTRATION_RANGE_NAME))
    keep = [row for row in rows if normalize_id(row[0] if row else "") != wanted]
    removed = len(rows) - len(keep)
    if not removed:
        logger.info("no registration found for %s", wanted)
        return False
    sheets.replace_range(REGISTRATION_RANGE_NAME, [header] + keep)
    cache.write_rows(keep)
    logger.info("removed %d row(s) for %s", removed, wanted)
    return True


def backup() -> int:
    """Merge the registration tab into the reserve tab, newest row winning.

    Returns the number of rows in the resulting backup.
    """
    reserve_header, reserve_rows = _split_header(sheets.read_range(RESERVE_RANGE_NAME))
    live_header, live_rows = _split_header(sheets.read_range(REGISTRATION_RANGE_NAME))
    if not live_rows:
        logger.warning("registration tab is empty; skipping backup")
        return 0

    merged: Dict[str, List[str]] = {}
    for row in list(reserve_rows) + list(live_rows):
        key = normalize_id(row[0] if row else "")
        if key:
            merged[key] = list(row)

    header = live_header if live_header != DEFAULT_HEADER else reserve_header
    rows = list(merged.values())
    sheets.replace_range(RESERVE_RANGE_NAME, [header] + rows)
    logger.info("backed up %d students to the reserve tab", len(rows))
    return len(rows)


def sync_cache() -> int:
    """Refresh the local CSV mirror from the sheet.

    An empty read leaves the existing cache alone. The old version wrote
    whatever came back, so a failed fetch silently emptied the cache -- and the
    cache is what duplicate-registration checks consult.
    """
    _, rows = _split_header(sheets.read_range(REGISTRATION_RANGE_NAME))
    if not rows:
        logger.warning("registration tab returned no students; keeping the existing cache")
        return 0
    cache.write_rows(rows)
    logger.info("synced %d students to the local cache", len(rows))
    return len(rows)


def refresh_texts() -> int:
    """Mirror the texts tab to disk. Falls back to the cached copy on failure."""
    try:
        mapping = sheets.read_key_values(TEXTS_RANGE_NAME)
    except sheets.SheetsError as exc:
        logger.error("could not fetch texts (%s); falling back to the cached copy", exc)
        return len(texts.known_keys()) if texts.reload() else 0
    if not mapping:
        logger.error("texts tab is empty; falling back to the cached copy")
        return len(texts.known_keys()) if texts.reload() else 0
    texts.save(mapping)
    logger.info("loaded %d texts from the spreadsheet", len(mapping))
    return len(mapping)
