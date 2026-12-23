"""Tests for slash command registration and the main command bodies."""

from __future__ import annotations

import collections
import types

import pytest

import main
from fakes import FakeMember, FakeRole, make_interaction

MOD_ROLE = 1400000000000000002
IDLE_ROLE = main.IDLE_ROLE_ID


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

def test_commands_are_registered_without_duplicates():
    names = [c.name for c in main.bot.tree.get_commands()]
    assert len(names) >= 39
    assert [n for n, c in collections.Counter(names).items() if c > 1] == []
    assert all(isinstance(command, main.UnrestrictedRoleCommand) for command in main.bot.tree.get_commands())


@pytest.mark.parametrize("name", [
    "rank", "leaderboard", "profile", "viewprofile", "addpoints", "setlevel",
    "warn", "kick", "ban", "unban", "warnings", "clearwarns", "swear_stats",
    "markidle", "unmarkidle", "applytor", "rejecttor", "viewtor", "closetraining", "closesupportticket",
    "training_log", "training_log_beta", "edit_training_log",
    "training_log_posts", "trainer_stats", "view_training_log",
    "flight_log", "flight_profile", "flight_leaderboard", "config",
])
def test_named_commands_exist(name):
    assert main.bot.tree.get_command(name) is not None


# ---------------------------------------------------------------------------
# Level commands
# ---------------------------------------------------------------------------

async def test_rank_shows_level_and_xp():
    inter = make_interaction(uid=100)
    main.levels_data["100"] = {"xp": 1000, "level": 1}

    await main.rank.callback(inter)

    embed = inter.response.messages[0]["embed"]
    fields = {f.name: f.value for f in embed.fields}
    assert fields["Level"] == "1"
    assert fields["Total XP"] == "1,000"
    assert fields["Progress"] == "250/2000 XP"


async def test_leaderboard_uses_cached_ranking(monkeypatch):
    main.levels_data["1"] = {"xp": 100, "level": 0}
    main.levels_data["2"] = {"xp": 500, "level": 0}

    async def fake_fetch(uid):
        return types.SimpleNamespace(name=f"user{uid}")

    monkeypatch.setattr(main.bot, "fetch_user", fake_fetch)
    inter = make_interaction()

    await main.leaderboard.callback(inter)

    embed = inter.followup.messages[0]["embed"]
    assert "user2" in embed.fields[0].name


async def test_get_user_name_caches_fetch(monkeypatch):
    calls = []

    async def fake_fetch(uid):
        calls.append(uid)
        return types.SimpleNamespace(name="alice")

    monkeypatch.setattr(main.bot, "fetch_user", fake_fetch)
    monkeypatch.setattr(main.bot, "get_user", lambda uid: None)

    assert await main._get_user_name("100") == "alice"
    assert await main._get_user_name("100") == "alice"
    assert calls == [100]


async def test_get_user_name_prefers_fresh_discord_cache(monkeypatch):
    main._user_name_cache[100] = ("old-name", 10**20)
    monkeypatch.setattr(main.bot, "get_user", lambda uid: types.SimpleNamespace(name="new-name"))

    assert await main._get_user_name("100") == "new-name"
    assert main._user_name_cache[100][0] == "new-name"


def test_invalidate_user_name_cache():
    main._user_name_cache[100] = ("alice", 1.0)
    main._invalidate_user_name_cache(100)
    assert 100 not in main._user_name_cache


async def test_get_user_name_returns_none_when_fetch_fails(monkeypatch):
    async def fake_fetch(uid):
        raise RuntimeError("unknown user")

    monkeypatch.setattr(main.bot, "get_user", lambda uid: None)
    monkeypatch.setattr(main.bot, "fetch_user", fake_fetch)
    assert await main._get_user_name("404") is None


async def test_get_user_name_does_not_return_expired_stale_value(monkeypatch):
    async def fake_fetch(uid):
        raise RuntimeError("Discord unavailable")

    monkeypatch.setattr(main.bot, "get_user", lambda uid: None)
    monkeypatch.setattr(main.bot, "fetch_user", fake_fetch)
    main._user_name_cache[404] = ("old-name", 0.0)

    assert await main._get_user_name("404") is None
    assert 404 not in main._user_name_cache


async def test_user_update_invalidates_cached_name():
    before = types.SimpleNamespace(id=100, name="old")
    after = types.SimpleNamespace(id=100, name="new")
    main._user_name_cache[100] = ("old", 123.0)

    await main.on_user_update(before, after)

    assert 100 not in main._user_name_cache


async def test_setlevel_sets_total_xp():
    inter = make_interaction()
    member = FakeMember(100, "bob")

    await main.setlevel.callback(inter, member, 3)

    assert main.levels_data["100"]["level"] == 3
    assert main.levels_data["100"]["xp"] == sum(
        main.calculate_xp_for_level(i) for i in range(1, 4)
    )


async def test_setlevel_rejects_out_of_range():
    inter = make_interaction()
    await main.setlevel.callback(inter, FakeMember(100, "bob"), 999)
    assert "0–500" in inter.text()


async def test_addpoints_admin_only():
    inter = make_interaction(uid=1, admin=False)
    await main.addpoints.callback(inter, FakeMember(100, "bob"), 50)
    assert "Admin only" in inter.text()


async def test_addpoints_rejects_negative_result():
    inter = make_interaction(admin=True)
    main.levels_data["100"] = {"xp": 10, "level": 0}

    await main.addpoints.callback(inter, FakeMember(100, "bob"), -50)
    assert "negative" in inter.text()
    assert main.levels_data["100"]["xp"] == 10


async def test_addpoints_success(monkeypatch):
    async def _noop(*args, **kwargs):
        return None

    monkeypatch.setattr(main, "log_shop_transaction", _noop)
    inter = make_interaction(admin=True)
    member = FakeMember(100, "bob")

    await main.addpoints.callback(inter, member, 500)

    assert main.levels_data["100"]["xp"] == 500
    assert "bob" in inter.text() or member.mention in inter.text()


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------

async def test_profile_shows_ticket_count_from_ram():
    inter = make_interaction(uid=100)
    main.user_tickets_data["100"] = {"counts": {"total": 4}}

    await main.profile.callback(inter)

    assert inter.response.messages[0]["ephemeral"] is True
    embed = inter.response.messages[0]["embed"]
    assert embed.fields[0].name == "Server Name"


async def test_viewprofile_needs_admin():
    inter = make_interaction(uid=1)
    await main.viewprofile.callback(inter, FakeMember(100, "bob"))
    assert "permission" in inter.text().lower()


# ---------------------------------------------------------------------------
# Moderation
# ---------------------------------------------------------------------------

async def test_warn_saves_warning(monkeypatch):
    async def _noop(*args, **kwargs):
        return None

    monkeypatch.setattr(main, "send_mod_log", _noop)
    main.config["mod_role"] = MOD_ROLE
    inter = make_interaction(roles=[FakeRole(MOD_ROLE)])
    member = FakeMember(100, "bob")

    await main.warn.callback(inter, member, "spam")

    assert len(main.warnings_data["100"]) == 1
    assert main.warnings_data["100"][0]["reason"] == "spam"
    assert "warned" in inter.text().lower()


async def test_warn_blocks_staff_target(monkeypatch):
    main.config["mod_role"] = MOD_ROLE
    inter = make_interaction(roles=[FakeRole(MOD_ROLE)])
    target = FakeMember(100, "mod", roles=[FakeRole(MOD_ROLE)])

    await main.warn.callback(inter, target, "spam")
    assert "Cannot warn staff" in inter.text()
    assert main.warnings_data == {}


async def test_kick_calls_discord(monkeypatch):
    async def _noop(*args, **kwargs):
        return None

    monkeypatch.setattr(main, "send_mod_log", _noop)
    main.config["mod_role"] = MOD_ROLE
    inter = make_interaction(roles=[FakeRole(MOD_ROLE)])
    target = FakeMember(100, "bob")

    await main.kick.callback(inter, target, "bye")
    assert target.kicked is True


async def test_ban_clamps_delete_days(monkeypatch):
    calls = []

    async def fake_rate_limited(func, *args, **kwargs):
        calls.append(kwargs)
        return await func(*args, **kwargs)

    monkeypatch.setattr(main, "rate_limited_call", fake_rate_limited)
    main.config["mod_role"] = MOD_ROLE
    inter = make_interaction(roles=[FakeRole(MOD_ROLE)])

    async def _noop(*args, **kwargs):
        return None

    monkeypatch.setattr(main, "send_mod_log", _noop)
    target = FakeMember(100, "bob")

    await main.ban.callback(inter, target, "bye", 99)
    assert calls[0]["delete_message_days"] == 7
    assert target.banned is True


async def test_unban_rejects_bad_id():
    main.config["mod_role"] = MOD_ROLE
    inter = make_interaction(roles=[FakeRole(MOD_ROLE)])

    async def fake_fetch(uid):
        return FakeMember(uid, "x")

    main.bot.fetch_user = fake_fetch
    await main.unban.callback(inter, "not-a-number")
    assert "Invalid user ID" in inter.text()


async def test_warnings_empty():
    main.config["mod_role"] = MOD_ROLE
    inter = make_interaction(roles=[FakeRole(MOD_ROLE)])
    await main.warnings_cmd.callback(inter, FakeMember(100, "bob"))
    assert "no warnings" in inter.text()


async def test_clearwarns(monkeypatch):
    main.config["mod_role"] = MOD_ROLE
    main.warnings_data["100"] = [{"reason": "x"}]
    inter = make_interaction(roles=[FakeRole(MOD_ROLE)])

    await main.clearwarns.callback(inter, FakeMember(100, "bob"))
    assert main.warnings_data["100"] == []
    assert "Cleared 1" in inter.text()


async def test_swear_stats(monkeypatch):
    main.config["mod_role"] = MOD_ROLE
    inter = make_interaction(roles=[FakeRole(MOD_ROLE)])
    await main.swear_stats.callback(inter)
    assert "No filtered messages" in inter.text()

    main.swear_data["9"] = {
        "user_id": 9, "username": "eve", "total_count": 2, "events": [
            {"word": "bad", "channel_id": 501, "channel_name": "c",
             "timestamp": "2026-12-14T00:00:00+00:00"},
        ],
    }
    inter = make_interaction(roles=[FakeRole(MOD_ROLE)])
    await main.swear_stats.callback(inter)
    embed = inter.response.messages[0]["embed"]
    assert "eve" in embed.fields[0].name
    assert "Total filtered messages: **2**" in embed.description


# ---------------------------------------------------------------------------
# Config panel
# ---------------------------------------------------------------------------

async def test_show_config_shows_uptime_and_cache(monkeypatch):
    from datetime import datetime, timedelta, timezone

    class FakeCache:
        def stats(self):
            return "1/1024 entries, 50.0% hit rate (2 lookups)"

    monkeypatch.setattr(main.bot, "flight_start_time",
                        datetime.now(timezone.utc) - timedelta(minutes=5), raising=False)
    monkeypatch.setattr(main.bot, "db", types.SimpleNamespace(_cache=FakeCache()), raising=False)

    inter = make_interaction()
    await main.show_config.callback(inter)

    embed = inter.response.messages[0]["embed"]
    names = [f.name for f in embed.fields]
    assert "Uptime" in names and "Flight Cache" in names
    assert "hit rate" in [f.value for f in embed.fields if f.name == "Flight Cache"][0]
