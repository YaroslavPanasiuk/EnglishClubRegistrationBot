"""What changed, line by line.

Showing the old value and the new value side by side is honest but useless once
a value is long: ``INTRODUCTION`` is fifteen lines, and a one-word edit means
reading both copies to find it. So the review step shows a diff -- only the
lines that moved, with a little context around them.

Line granularity is the right unit here. These values are messages: a paragraph
reflowed is a real change an admin should see, and a word-level diff inside a
Ukrainian sentence is harder to read than the sentence twice.
"""

from dataclasses import dataclass
from difflib import SequenceMatcher

#: Unchanged lines kept either side of a change, for orientation.
CONTEXT_LINES = 2


@dataclass(frozen=True, slots=True)
class Row:
    kind: str  # "same", "added", "removed", or "skipped"
    text: str
    #: How many lines a "skipped" row stands for.
    count: int = 0


def _lines(value: str) -> list[str]:
    return value.replace("\r\n", "\n").split("\n")


def rows(old: str, new: str, context: int = CONTEXT_LINES) -> list[Row]:
    """The change as display rows, unchanged runs collapsed.

    An unchanged run keeps context on whichever side a change actually touches,
    which is decided from the neighbouring opcodes rather than from the position
    in the file -- a line appended at the very end still needs the line above it
    for the change to make sense.
    """
    before, after = _lines(old), _lines(new)
    opcodes = SequenceMatcher(None, before, after, autojunk=False).get_opcodes()
    result: list[Row] = []

    for index, (tag, i1, i2, j1, j2) in enumerate(opcodes):
        if tag == "equal":
            same = before[i1:i2]
            change_above = index > 0
            change_below = index + 1 < len(opcodes)
            head = same[:context] if change_above else []
            tail = same[-context:] if change_below else []
            hidden = len(same) - len(head) - len(tail)
            if hidden <= 0:
                result.extend(Row("same", line) for line in same)
                continue
            result.extend(Row("same", line) for line in head)
            result.append(Row("skipped", "", hidden))
            result.extend(Row("same", line) for line in tail)
            continue
        if tag in ("replace", "delete"):
            result.extend(Row("removed", line) for line in before[i1:i2])
        if tag in ("replace", "insert"):
            result.extend(Row("added", line) for line in after[j1:j2])

    return result


def is_single_line(old: str, new: str) -> bool:
    """True when both values fit on one line, so a diff adds nothing."""
    return "\n" not in old and "\n" not in new
