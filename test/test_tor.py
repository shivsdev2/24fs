from __future__ import annotations

import types
from datetime import datetime, timedelta, timezone

import pytest

import main
from fakes import FakeChannel, FakeGuild, FakeMember, FakePermissions, FakeRole, make_interaction


async def _save(*args):
    return None


class FakeForum:
    def __init__(self):
        self.created = []
        self.thread = FakeChannel(7001, "TIME-OFF-REQUEST - tester")
        self.available_tags = [
            types.SimpleNamespace(name="1-3 days"),
            types.SimpleNamespace(name="1-2 weeks"),
            types.SimpleNamespace(name="Idk how much time."),
            types.SimpleNamespace(name="2+ weeks"),
        ]

    async def create_thread(self, **kwargs):
        self.created.append(kwargs)
        return types.SimpleNamespace(thread=self.thread)


def _fill_modal(modal, *, start, end, timezone_name="GMT+0"):
    modal.roblox = types.SimpleNamespace(value="roblox-user")
    modal.reason = types.SimpleNamespace(value="Personal leave")
    modal.start_date = types.SimpleNamespace(value=start)
    modal.end_date = types.SimpleNamespace(value=end)
    modal.timezone = types.SimpleNamespace(value=timezone_name)


def test_tor_datetime_parses_timezone_and_rejects_bad_input():
    parsed = main._tor_parse_datetime("2027-01-02 12:30", "GMT+7")
    assert parsed.utcoffset().total_seconds() == 7 * 3600
    fractional = main._tor_parse_datetime("2027-01-02 12:30", "GMT+5:30")
    assert fractional.utcoffset().total_seconds() == 5.5 * 3600
    with pytest.raises(ValueError):
        main._tor_parse_datetime("tomorrow", "GMT+7")
    with pytest.raises(ValueError):
        main._tor_parse_datetime("2027-01-02 12:30", "GMT+15")


def test_tor_helpers_match_roles_tags_and_nickname_limits():
    member = FakeMember(name="x" * 32)
    duration_tag = types.SimpleNamespace(name="1-3 days")
    forum = types.SimpleNamespace(available_tags=[duration_tag])

    assert main._has_unrestricted_command_role(FakeMember(roles=[FakeRole(main.UNRESTRICTED_COMMAND_ROLE_ID)]))
    assert not main._has_unrestricted_command_role(FakeMember())
    assert main._tor_has_role(FakeMember(roles=[FakeRole(1)]), {1})
    assert main._tor_has_role(FakeMember(roles=[FakeRole(main.TOR_OVERRIDE_ROLE_ID)]), {2})
    assert main._tor_normalize_tag(" *1-3 days* ") == "1-3 days"
    assert main._tor_pick_tags(forum, "1-3 days") == [duration_tag]
    assert main._tor_prefixed_nickname(member) == "[LOA]" + "x" * 27


@pytest.mark.parametrize(("days", "category"), [
    (2, "1-3 days"),
    (5, "1-2 weeks"),
    (10, "1-2 weeks"),
    (20, "2+ weeks"),
])
def test_tor_duration_categories(days, category):
    start = datetime(2027, 1, 1, tzinfo=timezone.utc)
    actual, seconds = main._tor_duration_category(start, start + timedelta(days=days))
    assert actual == category
    assert seconds == days * 86_400


def test_tor_unknown_duration_category():
    category, seconds = main._tor_duration_category(datetime.now(timezone.utc), None)
    assert category == "Idk how much time."
    assert seconds is None


def test_tor_remaining_duration_format():
    assert main._tor_format_remaining(3 * 86400 + 4 * 3600 + 5 * 60) == "3d 4h 5m"


async def test_tor_restore_nickname_preserves_manual_changes():
    member = FakeMember(name="staff")
    member.nick = "[LOA]Updated"
    await main._tor_restore_nickname(
        member,
        {"original_nickname": "staff", "applied_nickname": "[LOA]staff"},
    )
    assert member.nick == "Updated"


async def test_tor_end_check_waits_for_bot_ready(monkeypatch):
    ready = []

    async def wait_until_ready():
        ready.append(True)

    monkeypatch.setattr(main.bot, "wait_until_ready", wait_until_ready)
    await main.before_tor_end_check()
    assert ready == [True]


async def test_applytor_requires_allowlisted_role():
    interaction = make_interaction()

    await main.apply_tor.callback(interaction)

    assert "allowed to apply" in interaction.text()
    assert interaction.response.modals == []


async def test_override_role_bypasses_decorated_command_checks():
    unrestricted = make_interaction(roles=[FakeRole(main.UNRESTRICTED_COMMAND_ROLE_ID)])
    unrestricted.permissions = FakePermissions()
    ordinary = make_interaction()
    ordinary.permissions = FakePermissions()

    assert await main.show_config._check_can_run(unrestricted)
    with pytest.raises(main.app_commands.MissingPermissions):
        await main.show_config._check_can_run(ordinary)


async def test_override_role_bypasses_inline_admin_guard():
    interaction = make_interaction(roles=[FakeRole(main.UNRESTRICTED_COMMAND_ROLE_ID)])

    await main.trainingconfig.callback(interaction)

    assert "Admin only" not in interaction.text()


async def test_applytor_modal_creates_accepted_post_and_sets_prefix(monkeypatch):
    interaction = make_interaction(roles=[FakeRole(1467889141013413970)])
    forum = FakeForum()
    monkeypatch.setattr(main, "_tor_forum", lambda: forum)
    monkeypatch.setattr(main, "save_json", _save)

    start = (datetime.now(timezone.utc) + timedelta(days=1)).strftime("%Y-%m-%d %H:%M")
    end = (datetime.now(timezone.utc) + timedelta(days=2)).strftime("%Y-%m-%d %H:%M")
    modal = main.TORApplicationModal("Some notes")
    _fill_modal(modal, start=start, end=end)
    await modal.on_submit(interaction)

    record = main.tor_requests["7001"]
    assert record["status"] == "active"
    assert record["user_id"] == interaction.user.id
    assert record["roblox"] == "roblox-user"
    assert record["reason"] == "Personal leave"
    assert record["start_date_input"] == start
    assert record["end_date_input"] == end
    assert record["timezone"] == "GMT+0"
    assert record["notes"] == "Some notes"
    assert record["duration_category"] == "1-3 days"
    assert interaction.user.nick == "[LOA]tester"
    assert forum.created[0]["content"] == interaction.user.mention
    assert forum.created[0]["applied_tags"] == [forum.available_tags[0]]
    assert forum.created[0]["embed"].fields[-1].value == "Accepted"
    assert "Some notes" in [field.value for field in forum.created[0]["embed"].fields]


async def test_applytor_unknown_end_uses_unknown_duration_tag(monkeypatch):
    interaction = make_interaction(roles=[FakeRole(main.TOR_OVERRIDE_ROLE_ID)])
    forum = FakeForum()
    monkeypatch.setattr(main, "_tor_forum", lambda: forum)
    monkeypatch.setattr(main, "save_json", _save)
    start = (datetime.now(timezone.utc) + timedelta(days=1)).strftime("%Y-%m-%d %H:%M")
    modal = main.TORApplicationModal(None)
    assert modal.end_date.required is False
    assert "GMT+7" in modal.timezone.placeholder
    _fill_modal(modal, start=start, end="")

    await modal.on_submit(interaction)

    record = main.tor_requests["7001"]
    assert record["duration_category"] == "Idk how much time."
    assert record["end_date_input"] == ""
    assert record["end_timestamp"] is None
    assert forum.created[0]["applied_tags"] == [forum.available_tags[2]]
    assert interaction.user.nick == "[LOA]tester"


async def test_rejecttor_is_limited_to_allowed_role_and_active_forum_post(monkeypatch):
    guild = FakeGuild()
    requester = FakeMember(77, "staff", guild=guild, roles=[FakeRole(800)])
    requester.nick = "[LOA]staff"
    guild.members.append(requester)
    interaction = make_interaction(roles=[FakeRole(1467889141013413970)], guild=guild)
    interaction.channel.parent_id = main.TOR_FORUM_ID
    main.tor_requests["501"] = {
        "user_id": 77,
        "status": "active",
        "original_nickname": "staff",
        "applied_nickname": "[LOA]staff",
    }
    monkeypatch.setattr(main, "save_json", _save)

    await main.reject_tor.callback(interaction)

    assert main.tor_requests["501"]["status"] == "rejected"
    assert requester.nick == "staff"
    assert "TOR rejected" in interaction.channel.sent[0]["content"]


async def test_rejecttor_denies_other_roles():
    interaction = make_interaction(roles=[FakeRole(1483908665642848267)])
    interaction.channel.parent_id = main.TOR_FORUM_ID
    main.tor_requests["501"] = {"user_id": 42, "status": "active"}

    await main.reject_tor.callback(interaction)

    assert "don't have permission" in interaction.text()
    assert main.tor_requests["501"]["status"] == "active"


async def test_tor_end_check_notifies_and_restores_nickname(monkeypatch):
    guild = FakeGuild()
    member = FakeMember(77, "staff", guild=guild)
    member.nick = "[LOA]staff"
    guild.members.append(member)
    thread = FakeChannel(7001, "TOR", guild=guild)
    thread.parent_id = main.TOR_FORUM_ID
    guild.channels.append(thread)
    main.tor_requests["7001"] = {
        "user_id": 77,
        "guild_id": guild.id,
        "status": "active",
        "end_timestamp": datetime.now(timezone.utc).timestamp() - 1,
        "original_nickname": "staff",
        "applied_nickname": "[LOA]staff",
    }
    monkeypatch.setattr(main.bot, "get_guild", lambda gid: guild)
    monkeypatch.setattr(main.bot, "get_channel", lambda cid: thread)
    monkeypatch.setattr(main, "save_json", _save)

    await main.tor_end_check.coro()

    assert main.tor_requests["7001"]["status"] == "ended"
    assert main.tor_requests["7001"]["finish_method"] == "scheduled"
    assert member.nick == "staff"
    assert thread.sent[0]["content"] == "<@77> your TOR has ended."


async def test_applicant_can_finish_tor_by_replying(monkeypatch):
    guild = FakeGuild()
    member = FakeMember(77, "staff", guild=guild)
    member.nick = "[LOA]staff"
    guild.members.append(member)
    thread = FakeChannel(7001, "TOR", guild=guild)
    thread.parent_id = main.TOR_FORUM_ID
    main.tor_requests["7001"] = {
        "user_id": 77,
        "guild_id": guild.id,
        "status": "active",
        "original_nickname": "staff",
        "applied_nickname": "[LOA]staff",
    }

    async def noop(*args, **kwargs):
        return None

    monkeypatch.setattr(main, "log_message_full", noop)
    monkeypatch.setattr(main, "log_to_server_archive", noop)
    monkeypatch.setattr(main, "save_json", _save)
    original_finish = main._finish_tor_request
    original_handler = main._handle_tor_finish_message

    async def finish_wrapper(*args, **kwargs):
        return await original_finish(*args, **kwargs)

    async def handler_wrapper(message):
        return await original_handler(message)

    monkeypatch.setattr(main, "_finish_tor_request", finish_wrapper)
    monkeypatch.setattr(main, "_handle_tor_finish_message", handler_wrapper)
    message = types.SimpleNamespace(
        author=member,
        channel=thread,
        guild=guild,
        content="  tOr fInIsH ",
        id=9001,
    )

    await main.on_message(message)

    assert main.tor_requests["7001"]["status"] == "ended"
    assert main.tor_requests["7001"]["finish_method"] == "message"
    assert main.tor_requests["7001"]["finish_message_content"] == "  tOr fInIsH "
    assert member.nick == "staff"
    assert thread.sent[0]["content"] == "<@77> your TOR has ended."


async def test_viewtor_is_restricted_to_configured_role():
    interaction = make_interaction(roles=[FakeRole(main.TOR_VIEW_ROLE_ID)])
    main.tor_requests["7001"] = {
        "user_id": 77,
        "status": "active",
        "applicant_name": "Staff",
        "duration_category": "1-3 days",
        "start_date_input": "2027-01-01 09:00",
        "end_date_input": "2027-01-03 09:00",
        "timezone": "UTC",
        "end_timestamp": datetime.now(timezone.utc).timestamp() + 86400,
    }

    await main.view_tor.callback(interaction)

    embed = interaction.response.messages[0]["embed"]
    assert embed.title == "Active TORs"
    assert "Start: 2027-01-01 09:00" in embed.fields[0].value
    assert "End: 2027-01-03 09:00 UTC" in embed.fields[0].value
