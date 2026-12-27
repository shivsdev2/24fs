"""Tests for tickets, the message hook, idle timers and the flush loops."""

from __future__ import annotations

import asyncio
import types

import pytest

import main
from fakes import FakeChannel, FakeGuild, FakeMember, FakeRole, make_interaction


class FakeTask:
    def __init__(self):
        self.cancelled = False

    def cancel(self):
        self.cancelled = True


class FakeMessage:
    def __init__(self, author, channel, content="hello", guild=None):
        self.author = author
        self.channel = channel
        self.guild = guild or channel.guild
        self.content = content
        self.id = 4242
        self.deleted = False
        self.replies: list = []

    async def delete(self):
        self.deleted = True
        return True


@pytest.fixture
def hooked(monkeypatch):
    """Stop on_message from touching logs, Discord or XP config."""
    async def _noop(*args, **kwargs):
        return None

    processed = []

    async def _process(message):
        processed.append(message)

    monkeypatch.setattr(main, "log_message_full", _noop)
    monkeypatch.setattr(main, "log_to_server_archive", _noop)
    monkeypatch.setattr(main.bot, "process_commands", _process)

    main.config["xp_allowed_channels"] = []
    main.config["blacklisted_channels"] = []
    main.config["blacklisted_roles"] = []
    main.config["xp_cooldown_ms"] = 0
    main.config["xp_per_message_min"] = 10
    main.config["xp_per_message_max"] = 10
    main.config["xp_multiplier_channels"] = {}
    main.config["xp_multiplier_roles"] = {}
    return processed


def _open_ticket(stage):
    ticket = {
        "user_id": 42, "purpose": "Flight Training", "status": "open",
        "stage": stage, "created_at": "2026-12-14T00:00:00+00:00",
        "last_instructor_ping": None, "mode": "training",
    }
    main.tickets_data["501"] = ticket
    return ticket


def _channel_with_message(author_id=42):
    guild = FakeGuild()
    channel = FakeChannel(501, "training-5", guild=guild)
    guild.channels.append(channel)
    author = FakeMember(author_id, "trainee", guild=guild)
    guild.members.append(author)
    return channel, FakeMessage(author, channel)


# ---------------------------------------------------------------------------
# Idle timer: creator reply
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("stage", ["waiting", "training", None])
async def test_creator_reply_stops_idle_timer_in_any_stage(hooked, stage):
    channel, message = _channel_with_message()
    _open_ticket(stage)
    task = FakeTask()
    main.idle_tickets[501] = {"task": task, "staff_mention": "<@9>", "staff_id": 9}
    main.idle_state["501"] = {"staff_mention": "<@9>"}

    await main.on_message(message)

    assert task.cancelled is True
    assert 501 not in main.idle_tickets
    assert "501" not in main.idle_state
    assert channel.sent, "reply notice was not posted"
    assert "Creator Has Replied" in channel.sent[0]["embed"].title


async def test_non_creator_reply_keeps_idle_timer(hooked):
    channel, message = _channel_with_message(author_id=7)
    _open_ticket("training")
    task = FakeTask()
    main.idle_tickets[501] = {"task": task, "staff_mention": "<@9>"}

    await main.on_message(message)

    assert task.cancelled is False
    assert 501 in main.idle_tickets


async def test_reply_without_ticket_does_nothing(hooked):
    channel, message = _channel_with_message()
    task = FakeTask()
    main.idle_tickets[501] = {"task": task, "staff_mention": "<@9>"}

    await main.on_message(message)

    assert task.cancelled is False
    assert 501 in main.idle_tickets


# ---------------------------------------------------------------------------
# XP on message
# ---------------------------------------------------------------------------

async def test_on_message_awards_xp_and_marks_dirty(hooked):
    channel, message = _channel_with_message(author_id=42)
    main.tickets_data.clear()

    await main.on_message(message)

    user = main.levels_data["42"]
    assert user["xp"] == 10
    assert main._levels_dirty is True
    assert hooked, "commands were not processed"
    assert 501 in main._ticket_activity
    assert main._ticket_activity[501][1] == 42


async def test_on_message_respects_cooldown(hooked):
    channel, message = _channel_with_message(author_id=42)
    main.levels_data["42"] = {"xp": 0, "level": 0, "last_message": 9e15}

    await main.on_message(message)

    assert main.levels_data["42"]["xp"] == 0


async def test_cooldown_processes_commands_after_releasing_levels_lock(monkeypatch, hooked):
    channel, message = _channel_with_message(author_id=42)
    main.levels_data["42"] = {"xp": 0, "level": 0, "last_message": 9e15}
    lock_states = []

    async def process_commands(_message):
        lock_states.append(main._levels_lock.locked())

    monkeypatch.setattr(main.bot, "process_commands", process_commands)

    await main.on_message(message)

    assert lock_states == [False]


async def test_on_message_skips_blacklisted_role(hooked):
    channel, message = _channel_with_message(author_id=42)
    message.author.roles = [types.SimpleNamespace(id=777, name="muted")]
    main.config["blacklisted_roles"] = [777]

    await main.on_message(message)

    assert main.levels_data.get("42") is None


async def test_instructor_messages_batch_ticket_json_writes(monkeypatch, hooked):
    channel, message = _channel_with_message(author_id=42)
    _open_ticket("training")
    role = FakeRole(700)
    message.author.roles = [role]
    main.config["training_department_role"] = role.id
    saves = []

    async def fake_save(path, data):
        saves.append(path)

    monkeypatch.setattr(main, "save_json", fake_save)

    await main.on_message(message)

    assert main._tickets_dirty is True
    assert main.tickets_data["501"]["last_instructor_ping"] is not None
    assert main.TICKETS_FILE not in saves

    await main.flush_tickets()
    await main.flush_tickets()

    assert saves.count(main.TICKETS_FILE) == 1
    assert main._tickets_dirty is False


async def test_mark_tickets_dirty_sets_pending_flush():
    main._tickets_dirty = False

    main._mark_tickets_dirty()

    assert main._tickets_dirty is True


# ---------------------------------------------------------------------------
# Profanity filter
# ---------------------------------------------------------------------------

async def test_profanity_deletes_message_and_stops(hooked, monkeypatch):
    channel, message = _channel_with_message(author_id=42)
    monkeypatch.setattr(main, "PROFANITY_CHANNELS", {501})
    monkeypatch.setattr(main, "BLOCKED_SINGLE", {"badword"})
    monkeypatch.setattr(main, "BLOCKED_PHRASES", [])
    message.content = "you badword"

    await main.on_message(message)

    assert message.deleted is True
    assert channel.sent, "no warning was sent"
    assert hooked == [], "commands should not run for a deleted message"
    assert main.swear_data["42"]["total_count"] == 1


async def test_profanity_log_writes_are_batched(monkeypatch):
    writes = []

    async def fake_save(path, data):
        writes.append((path, data))

    monkeypatch.setattr(main, "save_json", fake_save)
    await main.log_swear_event(42, "user", 501, "chat", "badword")

    assert main._swear_dirty is True
    assert writes == []

    await main.flush_swear_data()
    await main.flush_swear_data()

    assert len(writes) == 1
    assert writes[0][0] == main.SWEAR_USERS_FILE
    assert writes[0][1]["42"]["total_count"] == 1
    assert main._swear_dirty is False


# ---------------------------------------------------------------------------
# Restore idle timers after restart
# ---------------------------------------------------------------------------

async def test_restore_idle_timers_drops_bad_entries(monkeypatch, guild):
    good = FakeChannel(501, "training-5", guild=guild)
    guild.channels.append(good)
    _open_ticket("training")
    monkeypatch.setattr(main.bot, "get_guild", lambda gid: guild if gid == 999 else None)

    now = main.datetime.now(main.timezone.utc).timestamp()
    main.idle_state.update({
        "501": {"guild_id": 999, "marked_at": now, "staff_id": 9,
                "staff_mention": "<@9>", "creator_id": 42},
        "502": {"guild_id": 999},                       # incomplete
        "503": {"guild_id": 123, "marked_at": now, "staff_id": 9,
                "staff_mention": "<@9>", "creator_id": 42},  # unknown guild
    })

    await main.restore_idle_timers()

    assert 501 in main.idle_tickets
    assert "502" not in main.idle_state
    assert "503" not in main.idle_state
    main.idle_tickets[501]["task"].cancel()


async def test_restore_without_state_returns_early():
    await main.restore_idle_timers()
    assert main.idle_tickets == {}


# ---------------------------------------------------------------------------
# Log flushing
# ---------------------------------------------------------------------------

async def test_flush_message_logs_writes_once(monkeypatch):
    calls = []

    async def fake_save(path, data):
        calls.append(path)

    monkeypatch.setattr(main, "save_json", fake_save)

    await main.flush_message_logs()
    assert calls == []

    main._message_logs_dirty = True
    await main.flush_message_logs()
    assert calls == [main.MESSAGE_LOG_FILE]
    assert main._message_logs_dirty is False


def _rich_message():
    from datetime import datetime, timezone

    author = types.SimpleNamespace(
        id=2, name="bob", display_name="Bob", global_name=None, discriminator="0000",
        bot=False, system=False, avatar=None, created_at=datetime.now(timezone.utc),
    )
    channel = types.SimpleNamespace(id=501, name="training-5")
    return types.SimpleNamespace(
        id=4242, channel=channel, author=author, content="hello", clean_content="hello",
        jump_url="https://discord.com/x", created_at=datetime.now(timezone.utc),
        edited_at=None, mention_everyone=False, mentions=[], role_mentions=[],
        attachments=[], embeds=[], stickers=[], reactions=[], reference=None,
        flags=types.SimpleNamespace(value=0), type="default", webhook_id=None,
        application_id=None, activity=None, interaction=None,
    )


def test_build_log_entry_keeps_basic_fields():
    entry = main._build_log_entry(_rich_message())
    assert entry["author"]["id"] == 2
    assert entry["content"] == "hello"
    assert entry["channel_name"] == "training-5"
    assert entry["message_id"] == 4242


async def test_clear_idle_state_removes_and_saves(monkeypatch):
    calls = []

    async def fake_save(path, data):
        calls.append(path)

    monkeypatch.setattr(main, "save_json", fake_save)
    main.idle_state["501"] = {"x": 1}
    await main._clear_idle_state(501)
    assert "501" not in main.idle_state
    assert calls == [main.IDLE_STATE_FILE]
    await main._clear_idle_state(501)
    assert calls == [main.IDLE_STATE_FILE]


async def test_restore_idle_timers_waits_only_remaining_time(monkeypatch, guild):
    channel = FakeChannel(501, "training-5", guild=guild)
    guild.channels.append(channel)
    _open_ticket("training")
    monkeypatch.setattr(main.bot, "get_guild", lambda gid: guild if gid == 999 else None)

    calls = []

    async def fake_close(ch, staff, creator, wait_seconds=86_400, duration_hours=24):
        calls.append((wait_seconds, duration_hours))

    monkeypatch.setattr(main, "idle_auto_close", fake_close)
    now = main.datetime.now(main.timezone.utc).timestamp()
    main.idle_state["501"] = {
        "guild_id": 999, "marked_at": now - 3600, "staff_id": 9,
        "staff_mention": "<@9>", "creator_id": 42, "duration_hours": 36,
    }
    await main.restore_idle_timers()

    assert len(calls) == 1
    assert 36 == calls[0][1]
    assert 36 * 3600 - 3700 < calls[0][0] < 36 * 3600 - 3500


@pytest.mark.parametrize(("requested_hours", "expected_hours"), [(None, 24), (12, 12)])
async def test_markidle_uses_requested_duration_or_default(monkeypatch, requested_hours, expected_hours):
    inter = make_interaction(roles=[FakeRole(main.IDLE_ROLE_ID)])
    main.tickets_data["501"] = {"user_id": 42, "status": "open"}
    calls = []

    async def fake_close(channel, staff, creator, wait_seconds=86_400, duration_hours=24):
        calls.append((wait_seconds, duration_hours))

    async def fake_save(*args):
        return None

    monkeypatch.setattr(main, "idle_auto_close", fake_close)
    monkeypatch.setattr(main, "save_json", fake_save)

    await main.markidle.callback(inter, duration_hours=requested_hours)
    await asyncio.sleep(0)

    assert calls == [(expected_hours * 3600, expected_hours)]
    assert main.idle_state["501"]["duration_hours"] == expected_hours
    assert f"{expected_hours} hours" in inter.text()
    sent = inter.channel.sent[-1]
    assert sent["content"] == "<@42>"
    assert "<@42>" not in sent["embed"].description
    main.idle_tickets[501]["task"].cancel()


async def test_send_training_welcome_pings_trainee_after_delay(monkeypatch):
    monkeypatch.setattr(main.asyncio, "sleep", _instant_sleep)
    channel = FakeChannel(501, "training-5")
    main.tickets_data["501"] = {"user_id": 42, "status": "open"}

    await main._send_training_welcome(channel, 42)

    assert len(channel.sent) == 1
    content = channel.sent[0]["content"]
    assert content.startswith(main.TRAINING_WELCOME_MESSAGE)
    assert content.endswith("<@42>")
    assert "embed" not in channel.sent[0]
    assert "501" not in main.training_welcome_tasks


async def test_send_training_welcome_skips_closed_ticket(monkeypatch):
    monkeypatch.setattr(main.asyncio, "sleep", _instant_sleep)
    channel = FakeChannel(501, "training-5")
    main.tickets_data["501"] = {"user_id": 42, "status": "closed"}

    await main._send_training_welcome(channel, 42)

    assert channel.sent == []


async def _instant_sleep(*args, **kwargs):
    return None


async def test_on_message_ignores_direct_messages(monkeypatch):
    from fakes import FakeMessage

    msg = FakeMessage(content="hello")
    msg.author = types.SimpleNamespace(id=42, bot=False, roles=[])
    msg.channel = types.SimpleNamespace(id=1)  # DM: no name, no guild
    msg.guild = None

    await main.on_message(msg)
    assert main.levels_data == {}
