"""Tests for the remaining helpers: categories, promotions, config commands."""

from __future__ import annotations

import asyncio
import json
import types

import pytest

import baba
from fakes import FakeCategory, FakeMember, FakeRole, make_interaction

IDLE_ROLE = baba.IDLE_ROLE_ID


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name,purpose,expected", [
    ("training-1", "ATC Training", "atc"),
    ("training-2", "Ground Crew Training", "ground_crew"),
    ("training-3", "Flight Training", "pilot"),
    ("training-4", "General Support", "other"),
])
def test_get_transcript_category(name, purpose, expected):
    assert baba._get_transcript_category(name, purpose) == expected


def test_validate_airport():
    airport = next(iter(baba.ALLOWED_AIRPORTS))
    assert baba.validate_airport(airport.lower()) is True
    assert baba.validate_airport("ZZZZ") is False


def test_get_user_data_creates_default():
    user = baba.get_user_data(77)
    assert user == {"xp": 0, "level": 0, "last_message": 0}
    assert "77" in baba.levels_data


async def test_get_xp_rank():
    baba.levels_data["1"] = {"xp": 100, "level": 0}
    baba.levels_data["2"] = {"xp": 900, "level": 1}
    baba.invalidate_rank_cache()

    assert await baba.get_xp_rank(2) == 1
    assert await baba.get_xp_rank(1) == 2
    assert await baba.get_xp_rank(999) is None


def test_is_marketplace_admin():
    baba.config["marketplace_admin_role_id"] = 555
    assert baba._is_marketplace_admin(make_interaction(admin=True)) is True
    assert baba._is_marketplace_admin(make_interaction(uid=1)) is False

    inter = make_interaction(uid=1)
    inter.user.roles = [FakeRole(555)]
    assert baba._is_marketplace_admin(inter) is True


# ---------------------------------------------------------------------------
# Category pickers
# ---------------------------------------------------------------------------

async def test_get_training_category_creates_when_missing(guild, monkeypatch):
    baba.config["flight_training_category"] = None
    baba.config["flight_training_category_name"] = "Flight Training"

    async def direct(func, *args, **kwargs):
        return await func(*args, **kwargs)

    monkeypatch.setattr(baba, "rate_limited_call", direct)

    category = await baba._get_training_category(guild, "Flight Training")

    assert category.name == "Flight Training"
    assert baba.config["flight_training_category"] == category.id


async def test_get_exam_category_creates_when_missing(guild, monkeypatch):
    baba.config["atc_exam_category"] = None

    async def direct(func, *args, **kwargs):
        return await func(*args, **kwargs)

    monkeypatch.setattr(baba, "rate_limited_call", direct)

    category = await baba._get_exam_category(guild, "ATC Training")
    assert category.name == "ATC Exam"


async def test_get_waiting_room_category_creates_and_saves(guild, monkeypatch):
    baba.config["waiting_room_category"] = None

    async def direct(func, *args, **kwargs):
        return await func(*args, **kwargs)

    monkeypatch.setattr(baba, "rate_limited_call", direct)
    saved = []

    async def fake_save(path, data):
        saved.append(path)

    monkeypatch.setattr(baba, "save_json", fake_save)

    category = await baba._get_waiting_room_category(guild)
    assert category.name == "Waiting Room"
    assert baba.config["waiting_room_category"] == category.id


# ---------------------------------------------------------------------------
# Level up rewards
# ---------------------------------------------------------------------------

async def test_handle_level_up_gives_reward_role(guild, monkeypatch):
    role = FakeRole(321, "Economy")
    guild.roles.append(role)
    baba.config["level_rewards"] = {"3": "Economy"}
    baba.config["level_up_channel"] = 501
    baba.config["level_up_mode"] = "all"
    channel = guild.channels[0] if guild.channels else None
    if channel is None:
        from fakes import FakeChannel
        channel = FakeChannel(501, "bot-log", guild=guild)
        guild.channels.append(channel)

    member = FakeMember(100, "bob", guild=guild, roles=[])

    async def direct(func, *args, **kwargs):
        return await func(*args, **kwargs)

    monkeypatch.setattr(baba, "rate_limited_call", direct)
    await baba.handle_level_up(member, guild, 2, 3)

    assert role in member.added_roles
    assert channel.sent, "level up message was not sent"


async def test_handle_level_up_without_reward(guild):
    baba.config["level_rewards"] = {}
    baba.config["level_up_channel"] = None
    await baba.handle_level_up(FakeMember(100, "bob"), guild, 0, 1)


# ---------------------------------------------------------------------------
# Trainer promotion
# ---------------------------------------------------------------------------

async def test_increment_trainer_completed_ticket(monkeypatch):
    calls = []

    async def fake_promotion(trainer_id, guild):
        calls.append(trainer_id)

    monkeypatch.setattr(baba, "check_trainer_promotion", fake_promotion)

    await baba.increment_trainer_completed_ticket(555, 501, None)

    assert baba.trainer_stats_data["555"]["completed_tickets"] == 1
    assert calls == [555]


async def test_check_trainer_promotion_adds_role(guild):
    baba.config["standard_instructor_role"] = 700
    baba.config["senior_instructor_role"] = 701
    old = FakeRole(700, "Instructor")
    new = FakeRole(701, "Senior Instructor")
    guild.roles.extend([old, new])
    member = FakeMember(555, "ann", guild=guild, roles=[old])
    guild.members.append(member)
    baba.trainer_stats_data["555"] = {"completed_tickets": 20}

    await baba.check_trainer_promotion(555, guild)

    assert new in member.added_roles
    assert old in member.removed_roles


async def test_check_trainer_promotion_ignores_small_counts(guild):
    baba.config["standard_instructor_role"] = 700
    member = FakeMember(555, "ann", guild=guild, roles=[])
    guild.members.append(member)
    baba.trainer_stats_data["555"] = {"completed_tickets": 3}

    await baba.check_trainer_promotion(555, guild)
    assert member.added_roles == []


async def test_process_training_ticket_closure_counts_trainers(monkeypatch, guild):
    calls = []

    async def fake_increment(trainer_id, ticket_id, guild_arg):
        calls.append(trainer_id)

    monkeypatch.setattr(baba, "increment_trainer_completed_ticket", fake_increment)

    channel = types.SimpleNamespace(id=501, name="training-5")
    baba.training_logs_data["501"] = [{"trainer_id": 555}, {"trainer_id": 555}]

    await baba.process_training_ticket_closure(channel, guild)
    assert calls == [555]


async def test_process_training_ticket_closure_ignores_other_channels(guild):
    channel = types.SimpleNamespace(id=501, name="general")
    await baba.process_training_ticket_closure(channel, guild)


# ---------------------------------------------------------------------------
# Config commands
# ---------------------------------------------------------------------------

async def test_ticket_config_requires_admin():
    inter = make_interaction(uid=1)
    await baba.ticket_config.callback(inter)
    assert "Admin only" in inter.text()


async def test_ticket_config_updates_values():
    inter = make_interaction(admin=True)
    channel = types.SimpleNamespace(id=900, mention="<#900>")
    role = types.SimpleNamespace(id=901, mention="<@&901>")

    await baba.ticket_config.callback(inter, channel, role)

    assert baba.config["ticket_log_channel"] == 900
    assert baba.config["ticket_staff_role"] == 901


async def test_ticket_config_shows_current_values():
    inter = make_interaction(admin=True)
    await baba.ticket_config.callback(inter)
    embed = inter.response.messages[0]["embed"]
    assert embed.title == "Current Ticket Config"


async def test_modconfig_updates_role():
    inter = make_interaction(admin=True)
    role = types.SimpleNamespace(id=902, mention="<@&902>")

    await baba.modconfig.callback(inter, None, role)
    assert baba.config["mod_role"] == 902


async def test_welcomeconfig_requires_admin():
    inter = make_interaction(uid=1)
    await baba.welcomeconfig.callback(inter)
    assert "Admin only" in inter.text()


async def test_trainingconfig_requires_admin():
    inter = make_interaction(uid=1)
    await baba.trainingconfig.callback(inter)
    assert "Admin only" in inter.text()


# ---------------------------------------------------------------------------
# Ticket flow guards
# ---------------------------------------------------------------------------

async def test_ready_for_exam_needs_permission():
    inter = make_interaction(uid=1)
    await baba.ready_for_exam.callback(inter)
    assert "permission" in inter.text().lower()


async def test_ready_for_exam_needs_ticket_channel():
    inter = make_interaction(roles=[FakeRole(IDLE_ROLE)], channel_name="general")
    await baba.ready_for_exam.callback(inter)
    assert "training ticket" in inter.text().lower()


async def test_back_to_training_needs_permission():
    inter = make_interaction(uid=1)
    await baba.back_to_training.callback(inter)
    assert "permission" in inter.text().lower()


async def test_check_free_detailed_wrong_channel():
    inter = make_interaction()
    await baba.check_free_detailed.callback(inter)
    assert "can only be used in" in inter.text()


# ---------------------------------------------------------------------------
# Flight guards
# ---------------------------------------------------------------------------

def _predicate(factory):
    """Pull the predicate out of an app_commands.check decorator."""
    def dummy(interaction):
        return True

    checked = factory()(dummy)
    return checked.__discord_app_commands_checks__[0]


async def test_flight_log_channel_check():
    predicate = _predicate(baba.check_flight_log_channel)
    inter = make_interaction()
    inter.channel_id = baba.FLIGHT_LOG_CHANNEL_ID
    assert await predicate(inter) is True

    bad = make_interaction()
    bad.channel_id = 1
    assert await predicate(bad) is False
    assert "Flight log command" in bad.text()


async def test_flight_commands_channel_check():
    predicate = _predicate(baba.check_flight_commands_channel)
    inter = make_interaction()
    inter.channel_id = baba.FLIGHT_COMMANDS_CHANNEL_ID
    assert await predicate(inter) is True


# ---------------------------------------------------------------------------
# Archive and profanity loading
# ---------------------------------------------------------------------------

async def test_archive_old_logs(tmp_path, monkeypatch):
    monkeypatch.setattr(baba, "LOG_ARCHIVE_DIR", str(tmp_path))
    await baba._archive_old_logs([])
    assert list(tmp_path.iterdir()) == []

    await baba._archive_old_logs([{"msg": 1}])
    files = list(tmp_path.iterdir())
    assert json.loads(files[0].read_text())["messages"] == [{"msg": 1}]


def test_load_profanity_data_missing_file(monkeypatch, tmp_path):
    monkeypatch.setattr(baba, "PROFANITY_FILE", str(tmp_path / "none.json"))
    assert baba.load_profanity_data() == (set(), [])


def test_load_profanity_data_splits_words_and_phrases(monkeypatch, tmp_path):
    path = tmp_path / "profanity.json"
    path.write_text(json.dumps([{"word": "BadWord"}, {"word": "bad phrase"}, {"word": ""}]))
    monkeypatch.setattr(baba, "PROFANITY_FILE", str(path))

    single, phrases = baba.load_profanity_data()
    assert "badword" in single
    assert "bad phrase" in phrases


# ---------------------------------------------------------------------------
# Edit modal gate
# ---------------------------------------------------------------------------

async def test_open_edit_modal_only_for_author():
    rec = {"id": 1, "trainer_id": 555, "training_type": "pilot", "topics": [1],
           "ticket_id": "501", "notes": None, "created_at": "2026-12-14T00:00:00+00:00"}
    inter = make_interaction(uid=100)
    await baba._open_edit_modal(inter, rec)
    assert "Only the instructor" in inter.text()

    admin = make_interaction(uid=100, admin=True)
    await baba._open_edit_modal(admin, rec)
    assert len(admin.response.modals) == 1


# ---------------------------------------------------------------------------
# Background loop bodies
# ---------------------------------------------------------------------------

@pytest.fixture
def ready(monkeypatch):
    async def _ready():
        return None

    monkeypatch.setattr(baba.bot, "wait_until_ready", _ready)


async def test_before_loop_hooks_wait_for_ready(ready):
    await baba._before_cleanup()
    await baba._before_flush()
    await baba.before_periodic_check()
    await baba.before_flight_cleanup()
    await baba.before_auto_archive()


async def test_cleanup_task_prunes_old_presses():
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc).timestamp()
    baba.force_close_presses[1] = [(10, now), (10, now - 120)]
    baba.force_close_presses[2] = [(10, now - 120)]

    await baba._cleanup_task()

    assert baba.force_close_presses[1] == [(10, now)]
    assert 2 not in baba.force_close_presses


async def test_flush_task_calls_both_flushes(monkeypatch):
    calls = []

    async def fake_logs():
        calls.append("logs")

    async def fake_levels():
        calls.append("levels")

    monkeypatch.setattr(baba, "flush_message_logs", fake_logs)
    monkeypatch.setattr(baba, "flush_levels", fake_levels)

    await baba._flush_task()
    assert calls == ["logs", "levels"]


async def test_loops_skip_after_shutdown(monkeypatch):
    baba._shutdown_flag = True
    calls = []

    async def fake(*args, **kwargs):
        calls.append(1)

    monkeypatch.setattr(baba, "send_inactive_tickets_report", fake)
    monkeypatch.setattr(baba, "flush_message_logs", fake)

    await baba._flush_task()
    await baba._cleanup_task()
    await baba.periodic_inactive_check()
    await baba.flight_cache_cleanup.coro()
    assert calls == []


async def test_flight_cache_cleanup_reports_stats(monkeypatch):
    class Cache:
        def stats(self):
            return "1/1024 entries"

    monkeypatch.setattr(baba.bot, "db", types.SimpleNamespace(_cache=Cache()), raising=False)
    await baba.flight_cache_cleanup.coro()


async def test_periodic_check_calls_report(monkeypatch):
    from fakes import FakeChannel

    channel = FakeChannel(baba.AUTO_CHECK_CHANNEL_ID, "inactive-check")
    monkeypatch.setattr(baba.bot, "get_channel", lambda cid: channel)
    monkeypatch.setattr(baba.discord, "TextChannel", FakeChannel)
    calls = []

    async def fake_report(ch, is_auto=True):
        calls.append((ch, is_auto))

    monkeypatch.setattr(baba, "send_inactive_tickets_report", fake_report)

    await baba.periodic_inactive_check()
    assert calls == [(channel, True)]


async def test_inactive_report_skips_other_channels():
    from fakes import FakeChannel

    await baba.send_inactive_tickets_report(FakeChannel(1, "other"), is_auto=True)


# ---------------------------------------------------------------------------
# Server archive
# ---------------------------------------------------------------------------

async def test_init_server_archive_creates_folders(guild, tmp_path, monkeypatch):
    from fakes import FakeCategory, FakeChannel

    monkeypatch.setattr(baba, "SERVER_ARCHIVE_DIR", str(tmp_path / "archive"))
    category = FakeCategory(1, "Ground Ops")
    category.channels = [FakeChannel(501, "gate-1")]
    guild.categories = [category]
    guild.channels = [FakeChannel(502, "lobby")]

    await baba.init_server_archive(guild)

    base = tmp_path / "archive"
    assert (base / "Ground Ops").is_dir()
    assert (base / "no_category").is_dir()


async def test_auto_archive_server_skips_after_shutdown(monkeypatch):
    baba._shutdown_flag = True
    called = []
    monkeypatch.setattr(baba.shutil, "make_archive", lambda *a, **k: called.append(1))
    await baba.auto_archive_server()
    assert called == []


async def test_auto_archive_server_without_channel(tmp_path, monkeypatch):
    monkeypatch.setattr(baba, "SERVER_ARCHIVE_DIR", str(tmp_path))
    baba._shutdown_flag = False
    done = []

    def fake_make_archive(base, kind, root):
        path = str(tmp_path / "backup.zip")
        (tmp_path / "backup.zip").write_text("zip")
        done.append(path)
        return path

    monkeypatch.setattr(baba.shutil, "make_archive", fake_make_archive)
    monkeypatch.setattr(baba.bot, "get_channel", lambda cid: None)

    await baba.auto_archive_server()
    assert done, "archive was not created"


# ---------------------------------------------------------------------------
# Ticket log helper
# ---------------------------------------------------------------------------

async def test_send_ticket_log_without_log_channel():
    from fakes import FakeChannel, FakeGuild

    guild = FakeGuild()
    channel = FakeChannel(501, "training-1", guild=guild)
    await baba.send_ticket_log(channel, "done", "/tmp/x.txt")


async def test_send_ticket_log_without_ticket_data():
    from fakes import FakeChannel, FakeGuild

    guild = FakeGuild()
    channel = FakeChannel(501, "training-1", guild=guild)
    log_channel = FakeChannel(502, "ticket-logs", guild=guild)
    guild.channels.append(log_channel)
    baba.config["ticket_log_channel"] = 502

    await baba.send_ticket_log(channel, "done", "/tmp/x.txt")
    assert log_channel.sent == []


# ---------------------------------------------------------------------------
# Member removal
# ---------------------------------------------------------------------------

async def test_on_member_remove_without_tickets(guild):
    member = FakeMember(42, "bob", guild=guild)
    await baba.on_member_remove(member)


async def test_on_member_remove_closes_open_tickets(guild, monkeypatch):
    from fakes import FakeChannel

    channel = FakeChannel(501, "training-1", guild=guild)
    guild.channels.append(channel)
    baba.tickets_data["501"] = {"user_id": 42, "status": "open"}
    scheduled = []

    async def fake_close(ch, m, delay):
        scheduled.append((ch, m, delay))

    monkeypatch.setattr(baba, "auto_close_ticket_after_delay", fake_close)
    member = FakeMember(42, "bob", guild=guild)
    guild.members.append(member)

    await baba.on_member_remove(member)
    await asyncio.sleep(0)

    assert scheduled == [(channel, member, 1800)]
    assert channel.sent, "no notice was posted"


# ---------------------------------------------------------------------------
# Marketplace commands
# ---------------------------------------------------------------------------

async def test_admin_marketplace_panel_denied():
    inter = make_interaction(uid=1)
    await baba.admin_marketplace_panel.callback(inter)
    assert "permission" in inter.text().lower()


async def test_admin_marketplace_panel_allowed():
    inter = make_interaction(admin=True)
    await baba.admin_marketplace_panel.callback(inter)
    embed = inter.response.messages[0]["embed"]
    assert embed.title == "Marketplace Admin Panel"


async def test_marketplace_admin_view():
    inter = make_interaction(admin=True)
    await baba.marketplace.callback(inter)
    assert inter.response.messages, "marketplace sent nothing"


async def test_marketplace_without_role():
    inter = make_interaction(uid=1, admin=False)
    await baba.marketplace.callback(inter)
    assert inter.response.messages


# ---------------------------------------------------------------------------
# Signals and shutdown
# ---------------------------------------------------------------------------

async def test_signal_handler_schedules_shutdown(monkeypatch):
    called = []

    async def fake_shutdown():
        called.append(1)

    monkeypatch.setattr(baba, "shutdown_handler", fake_shutdown)
    baba.signal_handler(None, None)
    await asyncio.sleep(0)
    assert called == [1]


async def test_shutdown_handler_writes_all_files(monkeypatch):
    """Regression: data used to be lost because save_json() no-ops after shutdown."""
    written = []

    def fake_sync(path, data):
        written.append(path)

    async def no_sleep(_seconds):
        return None

    async def no_close():
        return None

    def stop(_code=0):
        raise SystemExit(0)

    monkeypatch.setattr(baba, "_save_json_sync", fake_sync)
    monkeypatch.setattr(baba.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(baba.bot, "close", no_close)
    monkeypatch.setattr(baba.sys, "exit", stop)

    baba.tickets_data["501"] = {"user_id": 42, "status": "open"}
    baba.levels_data["42"] = {"xp": 10, "level": 0}

    with pytest.raises(SystemExit):
        await baba.shutdown_handler()

    expected = {
        baba.LEVELS_FILE, baba.TICKETS_FILE, baba.WARNINGS_FILE, baba.IDLE_STATE_FILE,
        baba.CONFIG_FILE, baba.TRAINER_STATS_FILE, baba.TRAINER_LOGS_COUNT_FILE,
        baba.TRAINING_LOGS_FILE, baba.TRAINING_LOG_BETA_FILE, baba.USER_TICKETS_FILE,
        baba.MESSAGE_LOG_FILE, baba.SHOP_DATA_FILE, baba.SWEAR_USERS_FILE,
    }
    assert expected.issubset(set(written))
    assert baba._shutdown_flag is True
