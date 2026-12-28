"""Tests for the new moderation records, member history and ticket spam rules."""

from __future__ import annotations

import types
from datetime import datetime, timedelta, timezone

import main
from fakes import FakeChannel, FakeGuild, FakeMember, FakePermissions, FakeRole, make_interaction

MOD_ROLE = 1400000000000000002


# ---------------------------------------------------------------------------
# Moderation records
# ---------------------------------------------------------------------------

def test_member_is_staff():
    main.config["ticket_staff_role"] = 77
    staff = FakeMember(1, "s", roles=[FakeRole(77)], permissions=FakePermissions())
    assert main._member_is_staff(staff) is True
    assert main._member_is_staff(FakeMember(2, "plain")) is False
    assert main._member_is_staff(make_interaction(admin=True).user) is True


async def test_timeout_command_saves_action(monkeypatch):
    async def _noop(*args, **kwargs):
        return None

    monkeypatch.setattr(main, "send_mod_log", _noop)
    main.config["mod_role"] = MOD_ROLE
    inter = make_interaction(roles=[FakeRole(MOD_ROLE)])
    target = FakeMember(100, "bob", guild=inter.guild)

    await main.timeout_user.callback(inter, target, 30, "spam")

    entry = main.mod_actions_data["actions"][-1]
    assert entry["action"] == "timeout"
    assert entry["target_id"] == 100
    assert entry["details"]["duration_minutes"] == 30
    assert "Timed Out" in inter.text()


async def test_timeout_command_blocks_staff_target():
    main.config["mod_role"] = MOD_ROLE
    inter = make_interaction(roles=[FakeRole(MOD_ROLE)])
    target = FakeMember(100, "mod", roles=[FakeRole(MOD_ROLE)])

    await main.timeout_user.callback(inter, target, 10, "spam")

    assert "Cannot timeout staff" in inter.text()
    assert main.mod_actions_data["actions"] == []


async def test_log_mod_action_and_modhistory(monkeypatch):
    await main.log_mod_action("kick", FakeMember(1, "mod"), FakeMember(100, "bob"), "bye")
    member = FakeMember(100, "bob")
    await main.record_member_leave(member)

    inter = make_interaction(roles=[FakeRole(main.MOD_HISTORY_ROLE_ID)])
    await main.modhistory.callback(inter, member)

    text = inter.text()
    assert "Moderation history for bob" in text
    assert "kick" in text
    assert "1 leaves" in text


def test_can_view_mod_history_only_with_role():
    role_member = FakeMember(1, "a", roles=[FakeRole(main.MOD_HISTORY_ROLE_ID)])
    mod_member = FakeMember(2, "b", roles=[FakeRole(MOD_ROLE)])
    admin = FakeMember(3, "c", permissions=FakePermissions(administrator=True))
    assert main._can_view_mod_history(role_member) is True
    assert main._can_view_mod_history(mod_member) is False
    assert main._can_view_mod_history(admin) is False


async def test_modhistory_denies_moderator_role():
    main.config["mod_role"] = MOD_ROLE
    inter = make_interaction(roles=[FakeRole(MOD_ROLE)])
    await main.modhistory.callback(inter, FakeMember(100, "bob"))
    assert "No permission" in inter.text()


async def test_modhistory_needs_moderator():
    inter = make_interaction()
    await main.modhistory.callback(inter, FakeMember(100, "bob"))
    assert "No permission" in inter.text()


# ---------------------------------------------------------------------------
# Config change audit
# ---------------------------------------------------------------------------

async def test_ticket_config_change_is_audited():
    inter = make_interaction(admin=True)
    channel = types.SimpleNamespace(id=55, mention="<#55>")

    await main.ticket_config.callback(inter, channel, None)

    assert main.config["ticket_log_channel"] == 55
    change = main.config_audit_data["changes"][-1]
    assert change["command"] == "ticket_config"
    assert change["actor_id"] == inter.user.id
    assert "Log channel" in change["changes"][0]


async def test_log_config_change_appends_directly():
    await main.log_config_change(FakeMember(1, "admin"), "modconfig", ["Mod log changed"])
    assert main.config_audit_data["changes"][-1]["command"] == "modconfig"
    assert main.config_audit_data["changes"][-1]["changes"] == ["Mod log changed"]


# ---------------------------------------------------------------------------
# Member history and risk flags
# ---------------------------------------------------------------------------

def test_join_risk_flags():
    now = datetime.now(timezone.utc)
    suspect = FakeMember(3, "FreshMod1234")
    suspect.created_at = now - timedelta(days=1)
    flags = main._join_risk_flags(suspect)
    assert "new_account" in flags
    assert "no_avatar" in flags
    assert "suspicious_name" in flags

    normal = FakeMember(4, "normalname")
    normal.created_at = now - timedelta(days=400)
    normal.avatar = types.SimpleNamespace(url="https://cdn/avatar.png")
    assert main._join_risk_flags(normal) == []


class InviteGuild(FakeGuild):
    def __init__(self, invites):
        super().__init__()
        self._invites = invites

    async def invites(self):
        return list(self._invites)


async def test_detect_join_invite_uses_cache():
    invite = types.SimpleNamespace(code="abc", uses=2)
    guild = InviteGuild([invite])

    assert await main._fetch_invite_uses(guild) == {"abc": 2}
    assert await main._detect_join_invite(guild, FakeMember(1, "x")) == "abc"

    invite.uses = 2
    assert await main._detect_join_invite(guild, FakeMember(1, "x")) is None
    invite.uses = 3
    assert await main._detect_join_invite(guild, FakeMember(1, "x")) == "abc"


async def test_member_history_records_join_leave_and_roles():
    member = FakeMember(7, "bob")
    member.created_at = datetime.now(timezone.utc) - timedelta(days=2)

    await main.record_member_join(member, "abc", main._join_risk_flags(member))
    await main.record_member_leave(member, kicked=True)
    await main.record_role_changes(member, ["Mod"], ["Guest"], {"id": 9, "name": "admin"})

    entry = main._member_history_entry(member)
    assert main.member_history_data["7"] is entry
    assert entry["joins"][0]["invite"] == "abc"
    assert entry["joins"][0]["risk_flags"]
    assert entry["leaves"][0]["kicked"] is True
    assert entry["role_changes"][0]["added"] == ["Mod"]
    assert entry["role_changes"][0]["removed"] == ["Guest"]
    assert entry["role_changes"][0]["actor_name"] == "admin"


class AuditGuild(FakeGuild):
    def __init__(self, entries):
        super().__init__()
        self._entries = entries

    def audit_logs(self, limit=5, action=None):
        async def gen():
            for entry in self._entries:
                yield entry
        return gen()


async def test_audit_helpers_without_audit_logs():
    guild = FakeGuild()
    member = FakeMember(8, "x", guild=guild)
    assert await main._was_member_kicked(guild, member) is False
    assert await main._find_role_change_actor(guild, member) is None


async def test_audit_helpers_read_entries():
    member = FakeMember(8, "x")
    actor = FakeMember(9, "admin")
    entry = types.SimpleNamespace(
        target=types.SimpleNamespace(id=8), user=actor, created_at=datetime.now(timezone.utc),
    )
    guild = AuditGuild([entry])

    assert await main._was_member_kicked(guild, member) is True
    assert await main._find_role_change_actor(guild, member) == {"id": 9, "name": str(actor)}


async def test_mark_first_staff_reply():
    main.config["ticket_staff_role"] = 77
    guild = FakeGuild()
    channel = FakeChannel(501, "ticket-3", guild=guild)
    main.tickets_data["501"] = {"status": "open", "user_id": 1}
    main.user_tickets_data["1"] = {"tickets": {"501": {"first_staff_reply_at": None}}}
    staff = FakeMember(5, "s", roles=[FakeRole(77)], permissions=FakePermissions())
    message = types.SimpleNamespace(author=staff, channel=channel)

    await main._mark_first_staff_reply(message)

    first = main.tickets_data["501"]["first_staff_reply_at"]
    assert first
    assert main.user_tickets_data["1"]["tickets"]["501"]["first_staff_reply_at"] == first

    await main._mark_first_staff_reply(message)
    assert main.tickets_data["501"]["first_staff_reply_at"] == first

    await main._mark_first_staff_reply(types.SimpleNamespace(author=FakeMember(6, "user"), channel=channel))
    assert main.tickets_data["501"]["first_staff_reply_at"] == first


# ---------------------------------------------------------------------------
# Ticket open limiter
# ---------------------------------------------------------------------------

def test_ticket_open_limit_blocks_too_many_open():
    main.tickets_data["1"] = {"user_id": 100, "status": "open"}
    assert main.check_ticket_open_limit(100) is None
    main.tickets_data["2"] = {"user_id": 100, "status": "open"}
    assert "already have open tickets" in main.check_ticket_open_limit(100)


def test_ticket_open_limit_blocks_burst():
    for _ in range(main.TICKET_OPEN_LIMIT):
        main.record_ticket_open(200)
    assert "too many tickets" in main.check_ticket_open_limit(200)


# ---------------------------------------------------------------------------
# Ticket close spam rules
# ---------------------------------------------------------------------------

async def test_blocked_user_check_blocks_commands():
    main.ticket_spam_state["blocked_users"]["100"] = {"reason": "spam"}
    assert main.is_user_blocked(100) is True

    inter = make_interaction(uid=100)
    assert await main._blocked_user_check(inter) is False
    assert "*member blocked*" in inter.text()

    ok = make_interaction(uid=101)
    assert await main._blocked_user_check(ok) is True


def test_append_spam_log_caps_size(monkeypatch):
    state = {"logs": []}
    monkeypatch.setattr(main, "TICKET_SPAM_LOG_CAP", 2)
    main._append_spam_log(state, {"n": 1})
    main._append_spam_log(state, {"n": 2})
    main._append_spam_log(state, {"n": 3})
    assert state["logs"] == [{"n": 2}, {"n": 3}]


async def test_send_ticket_spam_flag_pings_and_posts(monkeypatch):
    sent = []
    channel = FakeChannel(900, "flags")

    async def fake_send(content=None, **kwargs):
        sent.append((content, kwargs))

    channel.send = fake_send
    monkeypatch.setattr(
        main.bot, "get_channel",
        lambda cid: channel if cid == main.TICKET_SPAM_FLAG_CHANNEL_ID else None,
    )
    guild = FakeGuild()
    user = FakeMember(44, "spammer", guild=guild)

    await main._send_ticket_spam_flag(guild, user, "Title", "Desc")

    content, kwargs = sent[0]
    assert str(main.TICKET_SPAM_PING_USER_ID) in content
    assert "Title" in content
    assert "Desc" in content
    assert "embed" not in kwargs


async def test_block_ticket_spammer_marks_user_and_timeouts(monkeypatch):
    flags = []

    async def fake_flag(guild, user, title, description):
        flags.append((user.id, title))

    monkeypatch.setattr(main, "_send_ticket_spam_flag", fake_flag)
    inter = make_interaction(uid=400)
    timeouts = []

    async def fake_timeout(duration, reason=None):
        timeouts.append(duration)

    inter.user.timeout = fake_timeout
    state = main.ticket_spam_state

    await main._block_ticket_spammer(inter, state)

    assert main.is_user_blocked(400) is True
    assert state["logs"][-1]["case"] == "member_blocked"
    assert timeouts
    assert flags and flags[-1][0] == 400


async def test_ticket_close_spam_blocks_closing_then_blocks_member(monkeypatch):
    flags = []

    async def fake_flag(guild, user, title, description):
        flags.append((user.id, title))

    monkeypatch.setattr(main, "_send_ticket_spam_flag", fake_flag)

    # The first 4 closes are fine.
    for _ in range(4):
        inter = make_interaction(uid=300)
        assert await main.check_ticket_close_allowed(inter) is True

    # The 5th close in 1 minute starts the 1 hour close block.
    inter = make_interaction(uid=300)
    assert await main.check_ticket_close_allowed(inter) is False
    assert "closed too many tickets" in inter.text().lower()
    assert "300" in main.ticket_spam_state["close_offenders"]
    assert main.ticket_spam_state["logs"][-1]["case"] == "closing_blocked"
    assert flags[-1][1] == "⚠️ Ticket close spam — closing blocked"

    # During the cooldown the user cannot close tickets. No second flag.
    inter = make_interaction(uid=300)
    assert await main.check_ticket_close_allowed(inter) is False
    assert "cannot close tickets" in inter.text().lower()
    assert len(flags) == 1

    # After the cooldown, one more close blocks the member.
    main.ticket_spam_state["close_offenders"]["300"]["cooldown_until"] = 0
    timeouts = []

    async def fake_timeout(duration, reason=None):
        timeouts.append((duration, reason))

    inter = make_interaction(uid=300)
    inter.user.timeout = fake_timeout

    assert await main.check_ticket_close_allowed(inter) is False
    assert "*member blocked*" in inter.text()
    assert main.is_user_blocked(300)
    assert main.ticket_spam_state["logs"][-1]["case"] == "member_blocked"
    assert timeouts and timeouts[0][0].total_seconds() == main.TICKET_BLOCK_TIMEOUT
    assert any(a["action"] == "blocked" for a in main.mod_actions_data["actions"])
    assert len(flags) == 2

    # A blocked member cannot close again.
    blocked = make_interaction(uid=300)
    assert await main.check_ticket_close_allowed(blocked) is False
    assert "*member blocked*" in blocked.text()
