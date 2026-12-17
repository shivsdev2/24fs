"""Meta test: every function in main.py has a test or a written reason why not.

Add a function to main.py and this test fails until you test it or list it
in ALLOWED below.
"""

from __future__ import annotations

import ast
import pathlib
import re

import main

TEST_DIR = pathlib.Path(__file__).parent

# Functions that cannot run without a live Discord gateway, network access,
# real channel history, or a real 24 hour wait. Each one needs a reason.
ALLOWED = {
    "build_transcript_file": "reads the full message history of a live channel",
    "idle_auto_close": "sleeps 24 hours, then deletes the ticket channel",
    "check_training_response": "sleeps 30 minutes between trainer reminders",
    "create_ticket": "creates a real channel with permission overwrites",
    "create_application": "creates a real channel, grants roles and pings staff",
    "create_welcome_image": "downloads the background image over HTTP",
    "on_ready": "runs only when the gateway session starts",
    "on_member_join": "gateway event with a real member and welcome image",
    "on_member_update": "gateway event with a real before/after member",
    "setup_tickets": "opens a modal from a live interaction and select menu",
    "setup_application": "opens a modal from a live interaction and select menu",
    "_do_close_training": "builds a transcript, then deletes the real channel",
}


def _module_functions() -> list[str]:
    tree = ast.parse(pathlib.Path(main.__file__).read_text())
    return [
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]


def _test_source() -> str:
    files = [p for p in TEST_DIR.glob("test_*.py") if p.name != "test_coverage.py"]
    return "\n".join(p.read_text() for p in files)


def test_every_function_is_tested_or_allowed():
    source = _test_source()
    missing = [
        name
        for name in _module_functions()
        if name not in ALLOWED and not re.search(rf"\b{re.escape(name)}\b", source)
    ]
    assert missing == [], (
        "These functions have no test yet. Add one, or list them in ALLOWED "
        f"with a reason: {sorted(missing)}"
    )


def test_allowed_names_still_exist():
    stale = sorted(set(ALLOWED) - set(_module_functions()))
    assert stale == [], f"Remove these from ALLOWED, they are gone: {stale}"


def test_every_allowed_entry_has_a_reason():
    for name, reason in ALLOWED.items():
        assert isinstance(reason, str) and len(reason) > 15, f"{name} needs a real reason"


def test_no_duplicate_command_names():
    names = [command.name for command in main.bot.tree.get_commands()]
    assert len(names) == len(set(names))
