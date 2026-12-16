"""Shared pytest setup.

baba.py writes its JSON files next to the current working directory, so the
tests run inside a temporary folder and import the bot from there.
"""

from __future__ import annotations

import copy
import os
import pathlib
import sys
import tempfile

# 1. Make baba.py importable.
PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

# 2. Run inside a throw-away folder so no real bot data is touched.
TMP_DIR = tempfile.mkdtemp(prefix="baba-pytest-")
os.chdir(TMP_DIR)

import baba  # noqa: E402  (import after chdir on purpose)

import pytest  # noqa: E402

STATEFUL = (
    "tickets_data",
    "levels_data",
    "warnings_data",
    "idle_state",
    "training_logs_data",
    "training_log_beta",
    "trainer_stats_data",
    "trainer_logs_count",
    "shop_data",
    "swear_data",
    "message_logs",
    "user_tickets_data",
    "config",
    "bot",
)


@pytest.fixture(autouse=True)
def fresh_state():
    """Give every test a clean copy of the dicts baba.py keeps in memory."""
    saved = {}
    for name in STATEFUL:
        value = getattr(baba, name)
        saved[name] = copy.deepcopy(value) if isinstance(value, (dict, list)) else value

    baba.tickets_data.clear()
    baba.levels_data.clear()
    baba.warnings_data.clear()
    baba.idle_state.clear()
    baba.training_logs_data.clear()
    baba.trainer_stats_data.clear()
    baba.trainer_logs_count.clear()
    baba.swear_data.clear()
    baba.config = copy.deepcopy(baba.DEFAULT_CONFIG)

    baba.training_log_beta.clear()
    baba.training_log_beta.update({"counter": 0, "logs": {}, "trainee_topics": {}})

    baba.idle_tickets.clear()
    baba.force_close_presses.clear()
    baba.training_reminder_tasks.clear()
    baba._shutdown_flag = False
    baba._message_logs_dirty = False
    baba._levels_dirty = False
    baba.invalidate_rank_cache()

    yield

    for name, value in saved.items():
        target = getattr(baba, name)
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
