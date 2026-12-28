"""Shared pytest setup.

main.py writes its JSON files next to the current working directory, so the
tests run inside a temporary folder and import the bot from there.
"""

from __future__ import annotations

import copy
import os
import pathlib
import sys
import tempfile

# 1. Make main.py importable.
PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

# 2. Run inside a throw-away folder so no real bot data is touched.
TMP_DIR = tempfile.mkdtemp(prefix="main-pytest-")
os.chdir(TMP_DIR)

import main  # noqa: E402  (import after chdir on purpose)

import pytest  # noqa: E402

STATEFUL = (
    "tickets_data",
    "levels_data",
    "warnings_data",
    "idle_state",
    "tor_requests",
    "training_logs_data",
    "training_log_beta",
    "trainer_stats_data",
    "trainer_logs_count",
    "shop_data",
    "swear_data",
    "message_logs",
    "user_tickets_data",
    "mod_actions_data",
    "member_history_data",
    "config_audit_data",
    "ticket_spam_state",
    "config",
    "bot",
)


@pytest.fixture(autouse=True)
def fresh_state():
    """Give every test a clean copy of the dicts main.py keeps in memory."""
    saved = {}
    for name in STATEFUL:
        value = getattr(main, name)
        saved[name] = copy.deepcopy(value) if isinstance(value, (dict, list)) else value

    main.tickets_data.clear()
    main.levels_data.clear()
    main.warnings_data.clear()
    main.idle_state.clear()
    main.tor_requests.clear()
    main.training_logs_data.clear()
    main.trainer_stats_data.clear()
    main.trainer_logs_count.clear()
    main.swear_data.clear()
    main.mod_actions_data.clear()
    main.mod_actions_data.update({"actions": []})
    main.member_history_data.clear()
    main.config_audit_data.clear()
    main.config_audit_data.update({"changes": []})
    main.ticket_spam_state.clear()
    main.ticket_spam_state.update({"close_offenders": {}, "blocked_users": {}, "logs": []})
    main.config = copy.deepcopy(main.DEFAULT_CONFIG)

    main.training_log_beta.clear()
    main.training_log_beta.update({"counter": 0, "logs": {}, "trainee_topics": {}})

    main.idle_tickets.clear()
    main.force_close_presses.clear()
    main.training_reminder_tasks.clear()
    main.training_welcome_tasks.clear()
    main._shutdown_flag = False
    main._message_logs_dirty = False
    main._levels_dirty = False
    main._tickets_dirty = False
    main._swear_dirty = False
    main._user_name_cache.clear()
    main._ticket_activity.clear()
    main._ticket_open_history.clear()
    main._ticket_close_history.clear()
    main._invite_uses_cache.clear()
    main._background_tasks.clear()
    main._archive_pending.clear()
    main._welcome_bg_cache.clear()
    main._marketplace_panels.clear()
    main.invalidate_rank_cache()

    yield

    for name, value in saved.items():
        target = getattr(main, name)
        if isinstance(value, (dict, list)):
            target.clear()
            target.update(value) if isinstance(value, dict) else target.extend(value)


@pytest.fixture
def guild():
    from fakes import FakeGuild

    return FakeGuild()


@pytest.fixture
def inter(guild):
    from fakes import make_interaction

    return make_interaction(guild=guild)
