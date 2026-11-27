"""The command list, checked against the handlers that implement it.

`config.txt` listed the bot's commands and went quietly out of date: it never
mentioned /restart_bot or /list_jobs, and nothing in the project compared it
with reality. The page that replaces it is only worth having if it cannot drift,
so the two sides are asserted against each other here.
"""

import re
from pathlib import Path

import registry

MAIN = Path("main.py").read_text(encoding="UTF-8")

#: Every command the bot actually registers a handler for.
REGISTERED = frozenset(re.findall(r"CommandHandler\(\s*['\"]([a-z_]+)['\"]", MAIN))


def test_the_source_was_read():
    """A guard on the guard: an empty set would make every check below pass."""
    assert len(REGISTERED) >= 8


def test_every_registered_command_is_described():
    missing = REGISTERED - set(registry.BY_COMMAND)
    assert not missing, f"commands with no description: {sorted(missing)}"


def test_every_described_command_exists():
    extra = set(registry.BY_COMMAND) - REGISTERED
    assert not extra, f"described but not registered: {sorted(extra)}"


def test_admin_commands_check_who_is_asking():
    """A command described as admin-only must actually gate on is_admin."""
    for command in registry.admin_commands():
        if command.name == "cancel":
            # A fallback inside the broadcast conversation, which only an admin
            # can enter; it has no gate of its own and does not need one.
            continue
        handler = re.search(
            rf"CommandHandler\(\s*['\"]{command.name}['\"]\s*,\s*(\w+)", MAIN
        )
        assert handler, f"/{command.name} has no handler"
        body = re.search(
            rf"async def {handler.group(1)}\(.*?(?=\nasync def |\ndef )", MAIN, re.DOTALL
        )
        assert body, f"{handler.group(1)} not found"
        assert "is_admin" in body.group(0), f"/{command.name} does not check is_admin"


def test_nothing_is_described_twice():
    names = [command.name for command in registry.COMMANDS]
    assert len(names) == len(set(names))


def test_every_command_says_what_it_does():
    for command in registry.COMMANDS:
        assert command.summary_uk and command.detail_uk, command.name
        assert not command.name.startswith("/")
        assert command.slash == f"/{command.name}"


def test_the_destructive_commands_carry_a_caution():
    """Anything that deletes a student's data or reaches students must warn."""
    for name in ("restart_registration", "spam_message"):
        assert registry.BY_COMMAND[name].caution_uk, f"/{name} has no caution"


def test_the_descriptions_are_ukrainian():
    cyrillic = re.compile(r"[а-яіїєґА-ЯІЇЄҐ]")
    for command in registry.COMMANDS:
        assert cyrillic.search(command.summary_uk), command.name
        assert cyrillic.search(command.detail_uk), command.name
