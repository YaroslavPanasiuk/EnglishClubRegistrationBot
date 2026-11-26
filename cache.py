"""Local mirror of the registration sheet, in ``data/students.csv``.

The cache exists so the bot can answer "is this person already registered?"
without a round trip, and so a Sheets outage is survivable.

Two schemas used to coexist in this one file: a sync wrote the spreadsheet's
Ukrainian header row, while the fallback in ``add_student`` wrote a hardcoded
list of twelve English names -- one short of the thirteen values being written,
which crashed on the first registration after a fresh volume mount.

Writes now always emit ``FIELDS`` as the header. Reads ignore the header row
entirely and map columns positionally, so a cache file left over from either
old schema is still readable.
"""

import csv
import logging
import os
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Union

from models import FIELDS, Student, normalize_id

logger = logging.getLogger(__name__)

CACHE_PATH = Path("data/students.csv")


def _resolve(path: Optional[Union[str, Path]]) -> Path:
    """Resolve CACHE_PATH at call time so reassigning it takes effect."""
    return Path(path) if path is not None else CACHE_PATH


def _looks_like_header(row: Sequence[str]) -> bool:
    """True for a header row under either the old or new schema.

    Both start their first column with the literal ``id``; a data row starts
    with a numeric Telegram chat id.
    """
    return bool(row) and row[0].strip().lower() == "id"


def read_students(path: Optional[Union[str, Path]] = None) -> List[Student]:
    path = _resolve(path)
    if not os.path.exists(path):
        return []
    students: List[Student] = []
    try:
        with open(path, newline="", encoding="UTF-8") as handle:
            for line_no, row in enumerate(csv.reader(handle), start=1):
                if not any(cell.strip() for cell in row):
                    continue
                if line_no == 1 and _looks_like_header(row):
                    continue
                try:
                    students.append(Student.from_row(row))
                except ValueError as exc:
                    logger.error("skipping malformed cache row %d: %s", line_no, exc)
    except OSError as exc:
        logger.error("could not read student cache %s: %s", path, exc)
        return []
    return students


def write_students(students: Iterable[Student], path: Optional[Union[str, Path]] = None) -> None:
    """Replace the cache. Written via a temp file so a crash cannot truncate it."""
    path = _resolve(path)
    os.makedirs(path.parent, exist_ok=True)
    tmp = path.with_suffix(".csv.tmp")
    with open(tmp, "w", newline="", encoding="UTF-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(FIELDS)
        for student in students:
            writer.writerow(student.to_row())
    os.replace(tmp, path)


def write_rows(rows: Iterable[Sequence[str]], path: Optional[Union[str, Path]] = None) -> None:
    """Replace the cache from positional rows (e.g. straight off the sheet).

    Blank rows are dropped: the sheet writers pad their ranges with empty rows
    to clear stale data, and those padding rows come back on the next read.
    """
    path = _resolve(path)
    students = []
    for row in rows:
        cells = ["" if cell is None else str(cell) for cell in row]
        if not any(cell.strip() for cell in cells):
            continue
        students.append(Student.from_row(cells))
    write_students(students, path)


def append_student(student: Student, path: Optional[Union[str, Path]] = None) -> None:
    path = _resolve(path)
    exists = os.path.exists(path)
    os.makedirs(path.parent, exist_ok=True)
    with open(path, "a", newline="", encoding="UTF-8") as handle:
        writer = csv.writer(handle)
        if not exists:
            writer.writerow(FIELDS)
        writer.writerow(student.to_row())


def find_student(telegram_id: object, path: Optional[Union[str, Path]] = None) -> Optional[Student]:
    path = _resolve(path)
    wanted = normalize_id(telegram_id)
    if not wanted:
        return None
    for student in read_students(path):
        if student.id == wanted:
            return student
    return None
