"""Canonical schema for a registered student.

FIELDS is the single source of truth for three things that used to drift apart:

* the order of columns A:M in the registration spreadsheet,
* the positional layout a Student is parsed from,
* the header row of the local CSV cache.

Previously the submitted row was ``list(context.user_data.values())``, which
relied on the dict insertion order of assignments spread across nine handlers
matching the sheet. Reordering any handler silently wrote answers into the
wrong columns. Build rows with ``row_from_user_data`` instead.
"""

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any

FIELDS: tuple[str, ...] = (
    "id",
    "name",
    "phone",
    "nickname",
    "sex",
    "uni",
    "course",
    "visited",
    "specified_visited",
    "how_come",
    "english_level",
    "religious",
    "registration_time",
)

#: Column span in the registration sheet that FIELDS maps onto.
COLUMN_SPAN = "A:M"

assert len(FIELDS) == 13, "FIELDS must stay in sync with COLUMN_SPAN (A:M)"


def normalize_id(value: Any) -> str:
    """Render a Telegram chat id the way the spreadsheet stores it.

    Sheet values always arrive as strings while chat ids are ints, so direct
    ``df['id'] == telegram_id`` comparisons never matched. Everything funnels
    through here instead. Floats are handled because pandas infers an int-like
    CSV column as int64 but promotes it to float64 as soon as one row is blank.
    """
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


@dataclass(frozen=True, slots=True)
class Student:
    id: str
    name: str
    phone: str
    nickname: str
    sex: str
    uni: str
    course: str
    visited: str
    specified_visited: str
    how_come: str
    english_level: str
    religious: str
    registration_time: str

    @classmethod
    def from_row(cls, values: Sequence[Any]) -> "Student":
        """Build a Student from a positional row.

        Short rows are padded: the Sheets API omits trailing empty cells, so a
        student who left the last answer blank comes back as a 12-item row. Rows
        longer than FIELDS are rejected rather than silently truncated, because
        that means the sheet and this schema have diverged.
        """
        if len(values) > len(FIELDS):
            raise ValueError(
                f"row has {len(values)} columns, schema expects at most {len(FIELDS)}: {values!r}"
            )
        padded = [normalize_id(v) if i == 0 else _as_text(v) for i, v in enumerate(values)]
        padded.extend([""] * (len(FIELDS) - len(padded)))
        # strict: padded is padded to exactly len(FIELDS) above, so a mismatch
        # here would mean the schema and the padding have drifted apart.
        return cls(**dict(zip(FIELDS, padded, strict=True)))

    def to_row(self) -> list[str]:
        """Positional row matching COLUMN_SPAN, ready for the Sheets API."""
        return [getattr(self, field) for field in FIELDS]

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


def _as_text(value: Any) -> str:
    """Coerce a cell to a string, mapping pandas/JSON nulls to ''."""
    if value is None:
        return ""
    # NaN is the only value that is not equal to itself; avoids importing pandas.
    if isinstance(value, float) and value != value:
        return ""
    return str(value)


def row_from_user_data(user_data: Mapping[str, Any]) -> list[str]:
    """Project collected answers onto FIELDS order.

    Raises on missing answers instead of shifting the remaining ones left by a
    column, which is what the old ``list(user_data.values())`` did.
    """
    missing = [field for field in FIELDS if field not in user_data]
    if missing:
        raise KeyError(f"registration is missing answers for: {', '.join(missing)}")
    return [normalize_id(user_data["id"])] + [_as_text(user_data[f]) for f in FIELDS[1:]]
