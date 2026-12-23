"""Tests for the remaining helpers: categories, promotions, config commands."""

from __future__ import annotations

import asyncio
import json
import types
from datetime import datetime, timezone

import pytest

import main
from fakes import FakeCategory, FakeMember, FakeRole, make_interaction

IDLE_ROLE = main.IDLE_ROLE_ID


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
    assert main._get_transcript_category(name, purpose) == expected


def test_validate_airport():
    airport = next(iter(main.ALLOWED_AIRPORTS))
    assert main.validate_airport(airport.lower()) is True
    assert main.validate_airport("ZZZZ") is False


def test_get_user_data_creates_default():
    user = main.get_user_data(77)
    assert user == {"xp": 0, "level": 0, "last_message": 0}
    assert "77" in main.levels_data


async def test_get_xp_rank():
    main.levels_data["1"] = {"xp": 100, "level": 0}
    main.levels_data["2"] = {"xp": 900, "level": 1}
    main.invalidate_rank_cache()

    assert await main.get_xp_rank(2) == 1
    assert await main.get_xp_rank(1) == 2
    assert await main.get_xp_rank(999) is None


def test_is_marketplace_admin():
    main.config["marketplace_admin_role_id"] = 555
    assert main._is_marketplace_admin(make_interaction(admin=True)) is True
    assert main._is_marketplace_admin(make_interaction(uid=1)) is False

    inter = make_interaction(uid=1)
    inter.user.roles = [FakeRole(555)]
    assert main._is_marketplace_admin(inter) is True


# ---------------------------------------------------------------------------
# Category pickers
# ---------------------------------------------------------------------------

async def test_get_training_category_creates_when_missing(guild, monkeypatch):
    main.config["flight_training_category"] = None
    main.config["flight_training_category_name"] = "Flight Training"

    async def direct(func, *args, **kwargs):
        return await func(*args, **kwargs)

    monkeypatch.setattr(main, "rate_limited_call", direct)

    category = await main._get_training_category(guild, "Flight Training")

    assert category.name == "Flight Training"
    assert main.config["flight_training_category"] == category.id


async def test_get_exam_category_creates_when_missing(guild, monkeypatch):
    main.config["atc_exam_category"] = None

    async def direct(func, *args, **kwargs):
        return await func(*args, **kwargs)

    monkeypatch.setattr(main, "rate_limited_call", direct)

    category = await main._get_exam_category(guild, "ATC Training")
    assert category.name == "ATC Exam"


async def test_get_waiting_room_category_creates_and_saves(guild, monkeypatch):
    main.config["waiting_room_category"] = None

    async def direct(func, *args, **kwargs):
        return await func(*args, **kwargs)

    monkeypatch.setattr(main, "rate_limited_call", direct)
    saved = []

    async def fake_save(path, data):
        saved.append(path)

    monkeypatch.setattr(main, "save_json", fake_save)

    category = await main._get_waiting_room_category(guild)
    assert category.name == "Waiting Room"
    assert main.config["waiting_room_category"] == category.id


# ---------------------------------------------------------------------------
# Level up rewards
# ---------------------------------------------------------------------------

async def test_handle_level_up_gives_reward_role(guild, monkeypatch):
    role = FakeRole(321, "Economy")
    guild.roles.append(role)
    main.config["level_rewards"] = {"3": "Economy"}
    main.config["level_up_channel"] = 501
    main.config["level_up_mode"] = "all"
    channel = guild.channels[0] if guild.channels else None
    if channel is None:
        from fakes import FakeChannel
        channel = FakeChannel(501, "bot-log", guild=guild)
        guild.channels.append(channel)

    member = FakeMember(100, "bob", guild=guild, roles=[])

    async def direct(func, *args, **kwargs):
        return await func(*args, **kwargs)

    monkeypatch.setattr(main, "rate_limited_call", direct)
    await main.handle_level_up(member, guild, 2, 3)

    assert role in member.added_roles
    assert channel.sent, "level up message was not sent"


async def test_handle_level_up_without_reward(guild):
    main.config["level_rewards"] = {}
    main.config["level_up_channel"] = None
    await main.handle_level_up(FakeMember(100, "bob"), guild, 0, 1)


# ---------------------------------------------------------------------------
# Trainer promotion
# ---------------------------------------------------------------------------

async def test_increment_trainer_completed_ticket(monkeypatch):
    calls = []

    async def fake_promotion(trainer_id, guild):
        calls.append(trainer_id)

    monkeypatch.setattr(main, "check_trainer_promotion", fake_promotion)

    await main.increment_trainer_completed_ticket(555, 501, None)

    assert main.trainer_stats_data["555"]["completed_tickets"] == 1
    assert calls == [555]


async def test_check_trainer_promotion_adds_role(guild):
    main.config["standard_instructor_role"] = 700
    main.config["senior_instructor_role"] = 701
    old = FakeRole(700, "Instructor")
    new = FakeRole(701, "Senior Instructor")
    guild.roles.extend([old, new])
    member = FakeMember(555, "ann", guild=guild, roles=[old])
    guild.members.append(member)
    main.trainer_stats_data["555"] = {"completed_tickets": 20}

    await main.check_trainer_promotion(555, guild)

    assert new in member.added_roles
    assert old in member.removed_roles


async def test_check_trainer_promotion_ignores_small_counts(guild):
    main.config["standard_instructor_role"] = 700
    member = FakeMember(555, "ann", guild=guild, roles=[])
    guild.members.append(member)
    main.trainer_stats_data["555"] = {"completed_tickets": 3}

    await main.check_trainer_promotion(555, guild)
    assert member.added_roles == []


async def test_process_training_ticket_closure_counts_trainers(monkeypatch, guild):
    calls = []

    async def fake_increment(trainer_id, ticket_id, guild_arg):
        calls.append(trainer_id)

    monkeypatch.setattr(main, "increment_trainer_completed_ticket", fake_increment)

    channel = types.SimpleNamespace(id=501, name="training-5")
    main.training_logs_data["501"] = [{"trainer_id": 555}, {"trainer_id": 555}]

    await main.process_training_ticket_closure(channel, guild)
    assert calls == [555]


async def test_process_training_ticket_closure_ignores_other_channels(guild):
    channel = types.SimpleNamespace(id=501, name="general")
    await main.process_training_ticket_closure(channel, guild)


# ---------------------------------------------------------------------------
# Config commands
# ---------------------------------------------------------------------------

async def test_ticket_config_requires_admin():
    inter = make_interaction(uid=1)
    await main.ticket_config.callback(inter)
    assert "Admin only" in inter.text()


async def test_ticket_config_updates_values():
    inter = make_interaction(admin=True)
    channel = types.SimpleNamespace(id=900, mention="<#900>")
    role = types.SimpleNamespace(id=901, mention="<@&901>")

    await main.ticket_config.callback(inter, channel, role)

    assert main.config["ticket_log_channel"] == 900
    assert main.config["ticket_staff_role"] == 901


async def test_ticket_config_shows_current_values():
    inter = make_interaction(admin=True)
    await main.ticket_config.callback(inter)
    embed = inter.response.messages[0]["embed"]
    assert embed.title == "Current Ticket Config"


async def test_modconfig_updates_role():
    inter = make_interaction(admin=True)
    role = types.SimpleNamespace(id=902, mention="<@&902>")

    await main.modconfig.callback(inter, None, role)
    assert main.config["mod_role"] == 902


async def test_welcomeconfig_requires_admin():
    inter = make_interaction(uid=1)
    await main.welcomeconfig.callback(inter)
    assert "Admin only" in inter.text()


async def test_trainingconfig_requires_admin():
    inter = make_interaction(uid=1)
    await main.trainingconfig.callback(inter)
    assert "Admin only" in inter.text()


def test_markidle_duration_text():
    assert main._idle_duration_text(1) == "1 hour"
    assert main._idle_duration_text(24) == "24 hours"


# ---------------------------------------------------------------------------
# Ticket flow guards
# ---------------------------------------------------------------------------

async def test_ready_for_exam_needs_permission():
    inter = make_interaction(uid=1)
    await main.ready_for_exam.callback(inter)
    assert "permission" in inter.text().lower()


async def test_ready_for_exam_needs_ticket_channel():
    inter = make_interaction(roles=[FakeRole(IDLE_ROLE)], channel_name="general")
    await main.ready_for_exam.callback(inter)
    assert "training ticket" in inter.text().lower()


async def test_back_to_training_needs_permission():
    inter = make_interaction(uid=1)
    await main.back_to_training.callback(inter)
    assert "permission" in inter.text().lower()


async def test_check_free_detailed_wrong_channel():
    inter = make_interaction()
    await main.check_free_detailed.callback(inter)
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
    predicate = _predicate(main.check_flight_log_channel)
    inter = make_interaction()
    inter.channel_id = main.FLIGHT_LOG_CHANNEL_ID
    assert await predicate(inter) is True

    bad = make_interaction()
    bad.channel_id = 1
    assert await predicate(bad) is False
    assert "Flight log command" in bad.text()


async def test_flight_commands_channel_check():
    predicate = _predicate(main.check_flight_commands_channel)
    inter = make_interaction()
    inter.channel_id = main.FLIGHT_COMMANDS_CHANNEL_ID
    assert await predicate(inter) is True


# ---------------------------------------------------------------------------
# Archive and profanity loading
# ---------------------------------------------------------------------------

async def test_archive_old_logs(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "LOG_ARCHIVE_DIR", str(tmp_path))
    await main._archive_old_logs([])
    assert list(tmp_path.iterdir()) == []

    await main._archive_old_logs([{"msg": 1}])
    files = list(tmp_path.iterdir())
    assert json.loads(files[0].read_text())["messages"] == [{"msg": 1}]


def test_load_profanity_data_missing_file(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "PROFANITY_FILE", str(tmp_path / "none.json"))
    assert main.load_profanity_data() == (set(), [])


def test_load_profanity_data_splits_words_and_phrases(monkeypatch, tmp_path):
    path = tmp_path / "profanity.json"
    path.write_text(json.dumps([{"word": "BadWord"}, {"word": "bad phrase"}, {"word": ""}]))
    monkeypatch.setattr(main, "PROFANITY_FILE", str(path))

    single, phrases = main.load_profanity_data()
    assert "badword" in single
    assert "bad phrase" in phrases


# ---------------------------------------------------------------------------
# Edit modal gate
# ---------------------------------------------------------------------------

async def test_open_edit_modal_only_for_author():
    rec = {"id": 1, "trainer_id": 555, "training_type": "pilot", "topics": [1],
           "ticket_id": "501", "notes": None, "created_at": "2026-12-14T00:00:00+00:00"}
    inter = make_interaction(uid=100)
    await main._open_edit_modal(inter, rec)
    assert "Only the instructor" in inter.text()

    admin = make_interaction(uid=100, admin=True)
    await main._open_edit_modal(admin, rec)
    assert len(admin.response.modals) == 1


# ---------------------------------------------------------------------------
# Background loop bodies
# ---------------------------------------------------------------------------

@pytest.fixture
def ready(monkeypatch):
    async def _ready():
        return None

    monkeypatch.setattr(main.bot, "wait_until_ready", _ready)


async def test_before_loop_hooks_wait_for_ready(ready):
    await main._before_cleanup()
    await main._before_flush()
    await main.before_periodic_check()
    await main.before_flight_cleanup()
    await main.before_auto_archive()


async def test_cleanup_task_prunes_old_presses():
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc).timestamp()
    main.force_close_presses[1] = [(10, now), (10, now - 120)]
    main.force_close_presses[2] = [(10, now - 120)]

    await main._cleanup_task()

    assert main.force_close_presses[1] == [(10, now)]
    assert 2 not in main.force_close_presses


async def test_flush_task_calls_all_flushes(monkeypatch):
    calls = []

    async def fake_logs():
        calls.append("logs")

    async def fake_levels():
        calls.append("levels")

    async def fake_tickets():
        calls.append("tickets")

    async def fake_swear():
        calls.append("swear")

    monkeypatch.setattr(main, "flush_message_logs", fake_logs)
    monkeypatch.setattr(main, "flush_levels", fake_levels)
    monkeypatch.setattr(main, "flush_tickets", fake_tickets)
    monkeypatch.setattr(main, "flush_swear_data", fake_swear)

    await main._flush_task()
    assert calls == ["logs", "levels", "tickets", "swear"]


async def test_loops_skip_after_shutdown(monkeypatch):
    main._shutdown_flag = True
    calls = []

    async def fake(*args, **kwargs):
        calls.append(1)

    monkeypatch.setattr(main, "send_inactive_tickets_report", fake)
    monkeypatch.setattr(main, "flush_message_logs", fake)

    await main._flush_task()
    await main._cleanup_task()
    await main.periodic_inactive_check()
    await main.flight_cache_cleanup.coro()
    assert calls == []


async def test_flight_cache_cleanup_reports_stats(monkeypatch):
    class Cache:
        def stats(self):
            return "1/1024 entries"

    monkeypatch.setattr(main.bot, "db", types.SimpleNamespace(_cache=Cache()), raising=False)
    await main.flight_cache_cleanup.coro()


async def test_periodic_check_calls_report(monkeypatch):
    from fakes import FakeChannel

    channel = FakeChannel(main.AUTO_CHECK_CHANNEL_ID, "inactive-check")
    monkeypatch.setattr(main.bot, "get_channel", lambda cid: channel)
    monkeypatch.setattr(main.discord, "TextChannel", FakeChannel)
    calls = []

    async def fake_report(ch, is_auto=True):
        calls.append((ch, is_auto))

    monkeypatch.setattr(main, "send_inactive_tickets_report", fake_report)

    await main.periodic_inactive_check()
    assert calls == [(channel, True)]


async def test_inactive_report_skips_other_channels():
    from fakes import FakeChannel

    await main.send_inactive_tickets_report(FakeChannel(1, "other"), is_auto=True)


# ---------------------------------------------------------------------------
# Server archive
# ---------------------------------------------------------------------------

async def test_init_server_archive_creates_folders(guild, tmp_path, monkeypatch):
    from fakes import FakeCategory, FakeChannel

    monkeypatch.setattr(main, "SERVER_ARCHIVE_DIR", str(tmp_path / "archive"))
    category = FakeCategory(1, "Ground Ops")
    category.channels = [FakeChannel(501, "gate-1")]
    guild.categories = [category]
    guild.channels = [FakeChannel(502, "lobby")]

    await main.init_server_archive(guild)

    base = tmp_path / "archive"
    assert (base / "Ground Ops").is_dir()
    assert (base / "no_category").is_dir()


async def test_auto_archive_server_skips_after_shutdown(monkeypatch):
    main._shutdown_flag = True
    called = []
    monkeypatch.setattr(main.shutil, "make_archive", lambda *a, **k: called.append(1))
    await main.auto_archive_server()
    assert called == []


async def test_auto_archive_server_without_channel(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "SERVER_ARCHIVE_DIR", str(tmp_path))
    main._shutdown_flag = False
    done = []

    def fake_make_archive(base, kind, root):
        path = str(tmp_path / "backup.zip")
        (tmp_path / "backup.zip").write_text("zip")
        done.append(path)
        return path

    monkeypatch.setattr(main.shutil, "make_archive", fake_make_archive)
    monkeypatch.setattr(main.bot, "get_channel", lambda cid: None)

    await main.auto_archive_server()
    assert done, "archive was not created"


async def test_flush_archive_logs_writes_buffered_lines(tmp_path, monkeypatch):
    from fakes import FakeChannel, FakeGuild

    monkeypatch.setattr(main, "SERVER_ARCHIVE_DIR", str(tmp_path / "archive"))
    guild = FakeGuild()
    channel = FakeChannel(501, "gate-1", guild=guild, category=types.SimpleNamespace(name="Ground Ops"))
    author = types.SimpleNamespace(bot=False, name="bob", id=42)
    msg = types.SimpleNamespace(
        guild=guild, channel=channel, author=author, content="hello",
        created_at=datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
        attachments=[], embeds=[],
    )

    await main.log_to_server_archive(msg)
    await main.log_to_server_archive(msg)

    path = tmp_path / "archive" / "Ground Ops" / "gate-1.txt"
    assert not path.exists(), "lines should stay in RAM until flush"
    assert len(main._archive_pending[str(path)]) == 2

    await main.flush_archive_logs()

    lines = path.read_text().splitlines()
    assert len(lines) == 2
    assert "bob (42): hello" in lines[0]
    assert main._archive_pending == {}

    await main.flush_archive_logs()
    assert path.read_text().count("hello") == 2


async def test_inactive_report_uses_cached_activity(tmp_path, monkeypatch):
    from fakes import FakeChannel, FakeGuild

    guild = FakeGuild()
    ticket_ch = FakeChannel(501, "training-5", guild=guild)
    guild.channels.append(ticket_ch)
    guild.members.append(FakeMember(42, "bob", guild=guild))

    def no_history(*args, **kwargs):
        raise AssertionError("history should not be read when activity is in RAM")

    ticket_ch.history = no_history
    main.tickets_data["501"] = {
        "user_id": 42, "purpose": "Flight Training", "status": "open",
        "stage": "training", "mode": "training",
        "created_at": "2026-12-14T00:00:00+00:00",
    }
    old = main.datetime.now(main.timezone.utc).timestamp() - 72 * 3600
    main._ticket_activity[501] = (old, 42)
    check_ch = FakeChannel(main.AUTO_CHECK_CHANNEL_ID, "check", guild=guild)
    main.last_check_messages.clear()

    try:
        await main.send_inactive_tickets_report(check_ch, is_auto=True)
    finally:
        main.last_check_messages.clear()

    assert check_ch.sent
    summary = check_ch.sent[0]["embed"]
    assert "Found **1**" in summary.description
    batch = check_ch.sent[1]["embed"]
    assert any("training-5" in field.name for field in batch.fields)

# ---------------------------------------------------------------------------
# Ticket log helper
# ---------------------------------------------------------------------------

async def test_send_ticket_log_without_log_channel():
    from fakes import FakeChannel, FakeGuild

    guild = FakeGuild()
    channel = FakeChannel(501, "training-1", guild=guild)
    await main.send_ticket_log(channel, "done", "/tmp/x.txt")


async def test_send_ticket_log_without_ticket_data():
    from fakes import FakeChannel, FakeGuild

    guild = FakeGuild()
    channel = FakeChannel(501, "training-1", guild=guild)
    log_channel = FakeChannel(502, "ticket-logs", guild=guild)
    guild.channels.append(log_channel)
    main.config["ticket_log_channel"] = 502

    await main.send_ticket_log(channel, "done", "/tmp/x.txt")
    assert log_channel.sent == []


# ---------------------------------------------------------------------------
# Member removal
# ---------------------------------------------------------------------------

async def test_on_member_remove_without_tickets(guild):
    member = FakeMember(42, "bob", guild=guild)
    await main.on_member_remove(member)


async def test_on_member_remove_closes_open_tickets(guild, monkeypatch):
    from fakes import FakeChannel

    channel = FakeChannel(501, "training-1", guild=guild)
    guild.channels.append(channel)
    main.tickets_data["501"] = {"user_id": 42, "status": "open"}
    scheduled = []

    async def fake_close(ch, m, delay):
        scheduled.append((ch, m, delay))

    monkeypatch.setattr(main, "auto_close_ticket_after_delay", fake_close)
    member = FakeMember(42, "bob", guild=guild)
    guild.members.append(member)

    await main.on_member_remove(member)
    await asyncio.sleep(0)

    assert scheduled == [(channel, member, 1800)]
    assert channel.sent, "no notice was posted"


# ---------------------------------------------------------------------------
# Marketplace commands
# ---------------------------------------------------------------------------

async def test_admin_marketplace_panel_denied():
    inter = make_interaction(uid=1)
    await main.admin_marketplace_panel.callback(inter)
    assert "permission" in inter.text().lower()


async def test_admin_marketplace_panel_allowed():
    inter = make_interaction(admin=True)
    await main.admin_marketplace_panel.callback(inter)
    embed = inter.response.messages[0]["embed"]
    assert embed.title == "Marketplace Admin Panel"


async def test_marketplace_admin_view():
    inter = make_interaction(admin=True)
    await main.marketplace.callback(inter)
    assert inter.response.messages, "marketplace sent nothing"


async def test_marketplace_without_role():
    inter = make_interaction(uid=1, admin=False)
    await main.marketplace.callback(inter)
    assert inter.response.messages


# ---------------------------------------------------------------------------
# Signals and shutdown
# ---------------------------------------------------------------------------

async def test_signal_handler_schedules_shutdown(monkeypatch):
    called = []

    async def fake_shutdown():
        called.append(1)

    monkeypatch.setattr(main, "shutdown_handler", fake_shutdown)
    main.signal_handler(None, None)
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

    monkeypatch.setattr(main, "_save_json_sync", fake_sync)
    monkeypatch.setattr(main.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(main.bot, "close", no_close)
    monkeypatch.setattr(main.sys, "exit", stop)

    main.tickets_data["501"] = {"user_id": 42, "status": "open"}
    main.levels_data["42"] = {"xp": 10, "level": 0}

    with pytest.raises(SystemExit):
        await main.shutdown_handler()

    expected = {
        main.LEVELS_FILE, main.TICKETS_FILE, main.WARNINGS_FILE, main.IDLE_STATE_FILE,
        main.CONFIG_FILE, main.TRAINER_STATS_FILE, main.TRAINER_LOGS_COUNT_FILE,
        main.TRAINING_LOGS_FILE, main.TRAINING_LOG_BETA_FILE, main.USER_TICKETS_FILE,
        main.MESSAGE_LOG_FILE, main.SHOP_DATA_FILE, main.SWEAR_USERS_FILE,
    }
    assert expected.issubset(set(written))
    assert main._shutdown_flag is True
