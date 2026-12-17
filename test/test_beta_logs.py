"""Tests for the beta training log system (forum posts with topic rollover)."""

from __future__ import annotations

import types

import pytest

import main
from fakes import FakeRole, FakeThread, make_interaction

IDLE_ROLE = main.IDLE_ROLE_ID


@pytest.fixture
def no_promotion(monkeypatch):
    async def _noop(*args, **kwargs):
        return None

    monkeypatch.setattr(main, "process_trainer_log_promotion", _noop)


@pytest.fixture
def forum(monkeypatch):
    class FakeForum:
        id = main.BETA_LOG_FORUM_ID
        available_tags = [types.SimpleNamespace(name="Pilot"), types.SimpleNamespace(name="ATC")]

        def __init__(self):
            self.created = []
            self.thread = FakeThread(7001, "Training Log #1")

        async def create_thread(self, **kwargs):
            self.created.append(kwargs)
            return types.SimpleNamespace(thread=self.thread)

        def get_thread(self, tid):
            return self.thread if tid == self.thread.id else None

    fake = FakeForum()
    monkeypatch.setattr(main, "_beta_forum", lambda: fake)
    return fake


def _ticket(**overrides):
    ticket = {
        "user_id": 42,
        "purpose": "Flight Training",
        "created_at": "2026-12-14T00:00:00+00:00",
        "status": "open",
        "stage": "training",
        "mode": "training",
    }
    ticket.update(overrides)
    return ticket


def _modal(channel, ticket, ttype):
    return main.BetaLogModal(channel, ticket, ttype)


def _set_fields(modal, topics: str, notes: str):
    modal.topics = types.SimpleNamespace(value=topics)
    modal.notes = types.SimpleNamespace(value=notes)


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------

def test_beta_training_type():
    assert main._beta_training_type({"purpose": "Flight Training"}) == "pilot"
    assert main._beta_training_type({"purpose": "ATC Training"}) == "atc"
    assert main._beta_training_type({"purpose": "Ground Crew Training"}) == "gc"
    assert main._beta_training_type({"purpose": "Something ATC"}) == "atc"
    assert main._beta_training_type({"purpose": "unknown"}) == "pilot"


def test_beta_parse_topics():
    assert main._beta_parse_topics("1 4 6", 12) == ([1, 4, 6], [])
    assert main._beta_parse_topics("4, 4, 2", 12) == ([2, 4], [])
    assert main._beta_parse_topics("0 99", 12) == ([], ["0", "99"])
    assert main._beta_parse_topics("", 12) == ([], [])


def test_beta_pick_tag(forum):
    assert [t.name for t in main._beta_pick_tag(forum, "pilot")] == ["Pilot"]
    assert [t.name for t in main._beta_pick_tag(forum, "atc")] == ["ATC"]
    assert main._beta_pick_tag(forum, "gc") == []


def test_beta_covered_for_applies_rollover():
    main.training_log_beta["logs"] = {
        "1": {"id": 1, "trainee_id": 42, "training_type": "pilot", "topics": [1, 4]},
        "2": {"id": 2, "trainee_id": 42, "training_type": "pilot", "topics": [2]},
        "3": {"id": 3, "trainee_id": 99, "training_type": "pilot", "topics": [9]},
    }
    assert main._beta_covered_for(main.training_log_beta["logs"]["1"]) == [1, 4]
    assert main._beta_covered_for(main.training_log_beta["logs"]["2"]) == [1, 2, 4]


def test_beta_refresh_state():
    main.training_log_beta["logs"] = {
        "1": {"id": 1, "trainee_id": 42, "training_type": "atc", "topics": [3]},
        "2": {"id": 2, "trainee_id": 42, "training_type": "atc", "topics": [1]},
        "3": {"id": 3, "trainee_id": 42, "training_type": "pilot", "topics": [5]},
    }
    main._beta_refresh_state(42, "atc")
    assert main.training_log_beta["trainee_topics"]["42:atc"] == [1, 3]


def test_beta_post_embed_contains_everything(guild):
    main.training_log_beta["logs"] = {
        "1": {"id": 1, "trainee_id": 42, "training_type": "pilot", "topics": [1]},
        "2": {
            "id": 2, "trainee_id": 42, "training_type": "pilot", "topics": [4],
            "ticket_id": "501", "ticket_name": "training-1",
            "trainer_id": 555, "notes": "Good work",
            "created_at": "2026-12-14T10:00:00+00:00",
        },
    }
    embed = main._beta_post_embed(main.training_log_beta["logs"]["2"], guild)

    assert embed.title == "Training Log #2"
    assert "<@555>" in embed.description
    assert "<@42>" in embed.description
    assert "https://discord.com/channels/999/501" in embed.description
    assert "IFR Clearance + Radio Check ✅" in embed.description
    assert "SIDs ✅" in embed.description
    assert "Taxiing" in embed.description
    assert "Good work" in embed.description
    assert "2/12" in embed.footer.text


def test_beta_start_embed_lists_numbered_topics():
    embed = main._beta_start_embed(types.SimpleNamespace(mention="#training-1"),
                                   _ticket(), "atc")
    assert "`1` Radio Phraseology" in embed.description
    assert "#training-1" in embed.description


def test_can_view_trainer_stats():
    target = 1451656810451828845
    assert main._can_view_trainer_stats(make_interaction(uid=target)) is True
    assert main._can_view_trainer_stats(make_interaction(uid=1)) is False

    inter = make_interaction(uid=1)
    inter.user.roles = [FakeRole(target)]
    assert main._can_view_trainer_stats(inter) is True


# ---------------------------------------------------------------------------
# Modal: create a log
# ---------------------------------------------------------------------------

async def test_modal_submit_creates_post_and_saves(forum, no_promotion, guild):
    inter = make_interaction(uid=555, guild=guild)
    channel = types.SimpleNamespace(id=501, name="training-1")
    modal = _modal(channel, _ticket(), "pilot")
    _set_fields(modal, "1 4 6", "First session")

    await modal.on_submit(inter)

    assert main.training_log_beta["counter"] == 1
    rec = main.training_log_beta["logs"]["1"]
    assert rec["topics"] == [1, 4, 6]
    assert rec["trainer_id"] == 555
    assert rec["thread_id"] == "7001"
    assert main.training_log_beta["trainee_topics"]["42:pilot"] == [1, 4, 6]

    assert forum.created[0]["name"] == "Training Log #1"
    assert forum.created[0]["applied_tags"][0].name == "Pilot"

    # mirrored into the old training log data
    mirror = main.training_logs_data["501"][0]
    assert "IFR Clearance" in mirror["summary"]
    assert "First session" in mirror["summary"]


async def test_modal_rejects_out_of_range_topics(forum, no_promotion, guild):
    inter = make_interaction(uid=555, guild=guild)
    modal = _modal(types.SimpleNamespace(id=501, name="training-1"), _ticket(), "pilot")
    _set_fields(modal, "1 99", "")

    await modal.on_submit(inter)

    assert main.training_log_beta["counter"] == 0
    assert "not topics" in inter.text()
    assert forum.created == []


async def test_modal_rolls_back_counter_when_post_fails(monkeypatch, no_promotion, guild):
    async def boom(interaction, rec):
        raise RuntimeError("forum gone")

    monkeypatch.setattr(main, "_beta_create_post", boom)
    main.training_log_beta["counter"] = 5

    inter = make_interaction(uid=555, guild=guild)
    modal = _modal(types.SimpleNamespace(id=501, name="training-1"), _ticket(), "pilot")
    _set_fields(modal, "1", "")

    await modal.on_submit(inter)

    assert main.training_log_beta["counter"] == 5
    assert "could not create" in inter.text().lower()


# ---------------------------------------------------------------------------
# Modal: edit a log
# ---------------------------------------------------------------------------

async def test_edit_modal_updates_record_and_post(forum, guild):
    main.training_log_beta["logs"]["1"] = {
        "id": 1, "ticket_id": "501", "ticket_name": "training-1",
        "trainer_id": 555, "trainee_id": 42, "training_type": "pilot",
        "topics": [1], "notes": "old", "created_at": "2026-12-14T10:00:00+00:00",
        "thread_id": "7001", "edited_at": None,
    }
    rec = main.training_log_beta["logs"]["1"]
    modal = main.BetaEditLogModal(rec)

    assert modal.topics.default == "1"
    assert modal.notes.default == "old"

    _set_fields(modal, "2 3", "new notes")
    await modal.on_submit(make_interaction(uid=555, guild=guild))

    assert rec["topics"] == [2, 3]
    assert rec["notes"] == "new notes"
    assert rec["edited_at"] is not None
    assert main.training_log_beta["trainee_topics"]["42:pilot"] == [2, 3]


async def test_edit_modal_survives_missing_thread(monkeypatch, guild):
    main.training_log_beta["logs"]["1"] = {
        "id": 1, "ticket_id": "501", "ticket_name": "training-1",
        "trainer_id": 555, "trainee_id": 42, "training_type": "pilot",
        "topics": [1], "notes": None, "created_at": "2026-12-14T10:00:00+00:00",
        "thread_id": None, "edited_at": None,
    }
    rec = main.training_log_beta["logs"]["1"]
    modal = main.BetaEditLogModal(rec)
    _set_fields(modal, "4", "kept")

    inter = make_interaction(uid=555, guild=guild)
    await modal.on_submit(inter)

    assert rec["topics"] == [4]
    assert "could not be edited" in inter.text()


# ---------------------------------------------------------------------------
# Slash commands
# ---------------------------------------------------------------------------

async def test_beta_command_needs_training_department():
    inter = make_interaction(uid=1)
    await main.training_log_beta_command.callback(inter)
    assert "Training department only" in inter.text()


async def test_beta_command_needs_ticket_channel():
    inter = make_interaction(roles=[FakeRole(IDLE_ROLE)], channel_name="general")
    await main.training_log_beta_command.callback(inter)
    assert "inside a training ticket" in inter.text()


async def test_beta_command_needs_open_ticket():
    inter = make_interaction(roles=[FakeRole(IDLE_ROLE)])
    await main.training_log_beta_command.callback(inter)
    assert "No active training ticket" in inter.text()


async def test_beta_command_needs_training_stage(forum):
    inter = make_interaction(roles=[FakeRole(IDLE_ROLE)])
    main.tickets_data["501"] = _ticket(stage="waiting")
    await main.training_log_beta_command.callback(inter)
    assert "proceed_training" in inter.text()


async def test_beta_command_opens_panel(forum):
    inter = make_interaction(roles=[FakeRole(IDLE_ROLE)])
    main.tickets_data["501"] = _ticket()

    await main.training_log_beta_command.callback(inter)

    assert inter.response.messages, "panel was not sent"
    embed = inter.response.messages[0]["embed"]
    assert embed.title == "✈️ Training Log (Beta)"
    assert isinstance(inter.response.messages[0]["view"], main.BetaStartView)


async def test_edit_command_without_logs():
    inter = make_interaction(roles=[FakeRole(IDLE_ROLE)])
    await main.edit_training_log.callback(inter)
    assert "no training logs" in inter.text().lower()


async def test_edit_command_single_log_opens_modal(monkeypatch):
    main.training_log_beta["logs"]["1"] = {
        "id": 1, "ticket_id": "501", "trainer_id": 100, "trainee_id": 42,
        "training_type": "pilot", "topics": [1], "notes": None,
        "created_at": "2026-12-14T10:00:00+00:00", "thread_id": "7001", "edited_at": None,
    }
    inter = make_interaction(uid=100, roles=[FakeRole(IDLE_ROLE)])
    await main.edit_training_log.callback(inter)
    assert len(inter.response.modals) == 1


async def test_edit_command_multiple_logs_shows_select():
    for log_id in (1, 2):
        main.training_log_beta["logs"][str(log_id)] = {
            "id": log_id, "ticket_id": "501", "trainer_id": 100, "trainee_id": 42,
            "training_type": "pilot", "topics": [1], "notes": None,
            "created_at": "2026-12-14T10:00:00+00:00", "thread_id": None, "edited_at": None,
        }
    inter = make_interaction(uid=100, roles=[FakeRole(IDLE_ROLE)])
    await main.edit_training_log.callback(inter)
    view = inter.response.messages[0]["view"]
    assert isinstance(view, main.BetaEditSelectView)
    assert len(view.children[0].options) == 2


async def test_posts_command_lists_links(guild):
    for log_id in (1, 2):
        main.training_log_beta["logs"][str(log_id)] = {
            "id": log_id, "ticket_id": "501", "trainer_id": 100, "trainee_id": 42,
            "training_type": "pilot", "topics": [], "notes": None,
            "created_at": "2026-12-14T10:00:00+00:00", "thread_id": str(8000 + log_id),
        }
    inter = make_interaction(uid=100, roles=[FakeRole(IDLE_ROLE)], guild=guild)
    await main.training_log_posts.callback(inter)

    embed = inter.response.messages[0]["embed"]
    assert "Training Log #1" in embed.description
    assert "channels/999/8001" in embed.description


async def test_posts_command_without_posts():
    inter = make_interaction(roles=[FakeRole(IDLE_ROLE)])
    await main.training_log_posts.callback(inter)
    assert "No training log posts" in inter.text()


# ---------------------------------------------------------------------------
# Bug fixes: mirror sync, later-post refresh, counter race
# ---------------------------------------------------------------------------

def test_beta_mirror_summary():
    rec = {"training_type": "pilot", "topics": [1, 4], "notes": "ok"}
    assert main._beta_mirror_summary(rec) == (
        "Topics: IFR Clearance + Radio Check, SIDs | Notes: ok"
    )
    assert main._beta_mirror_summary(
        {"training_type": "atc", "topics": [], "notes": None}
    ) == "Topics: none"


async def test_beta_update_embed_for_failures(monkeypatch, guild):
    assert await main._beta_update_embed_for({"thread_id": None}, guild) is False

    monkeypatch.setattr(main, "_beta_forum", lambda: None)

    async def boom(_tid):
        raise RuntimeError("no thread")

    monkeypatch.setattr(main.bot, "fetch_channel", boom)
    assert await main._beta_update_embed_for({"thread_id": "7001"}, guild) is False


async def test_edit_refreshes_later_posts_and_mirror(forum, guild):
    second = FakeThread(7002, "Training Log #2")
    threads = {7001: forum.thread, 7002: second}
    forum.get_thread = lambda tid: threads.get(tid)

    main.training_log_beta["logs"]["1"] = {
        "id": 1, "ticket_id": "501", "ticket_name": "training-1",
        "trainer_id": 555, "trainee_id": 42, "training_type": "pilot",
        "topics": [1], "notes": "old", "created_at": "2026-12-14T10:00:00+00:00",
        "thread_id": "7001", "edited_at": None,
    }
    main.training_log_beta["logs"]["2"] = {
        "id": 2, "ticket_id": "501", "ticket_name": "training-1",
        "trainer_id": 555, "trainee_id": 42, "training_type": "pilot",
        "topics": [2], "notes": None, "created_at": "2026-12-15T10:00:00+00:00",
        "thread_id": "7002", "edited_at": None,
    }
    main.training_logs_data["501"] = [
        {"source": "training_log_beta", "beta_log_id": 1,
         "timestamp": "2026-12-14T10:00:00+00:00", "summary": "old summary"},
        {"source": "training_log_beta", "beta_log_id": 2,
         "timestamp": "2026-12-15T10:00:00+00:00", "summary": "other"},
    ]

    rec = main.training_log_beta["logs"]["1"]
    modal = main.BetaEditLogModal(rec)
    _set_fields(modal, "1 4", "updated")
    await modal.on_submit(make_interaction(uid=555, guild=guild))

    own_embed = forum.thread.messages[7001].edits[-1]["embed"]
    assert "SIDs ✅" in own_embed.description
    assert "updated" in own_embed.description

    later_embed = second.messages[7002].edits[-1]["embed"]
    assert "SIDs ✅" in later_embed.description
    assert "Taxiing ✅" in later_embed.description

    assert "SIDs" in main.training_logs_data["501"][0]["summary"]
    assert "updated" in main.training_logs_data["501"][0]["summary"]
    assert main.training_logs_data["501"][1]["summary"] == "other"


async def test_failed_post_does_not_roll_back_newer_counter(monkeypatch, no_promotion, guild):
    async def boom(interaction, rec):
        raise RuntimeError("forum gone")

    monkeypatch.setattr(main, "_beta_create_post", boom)
    main.training_log_beta["counter"] = 5

    async def bump_counter(func, path, data):
        # Simulate another submit that already took number 7 while this one waited.
        main.training_log_beta["counter"] = 7
        return None

    monkeypatch.setattr(main.asyncio, "to_thread", bump_counter)
    inter = make_interaction(uid=555, guild=guild)
    modal = _modal(types.SimpleNamespace(id=501, name="training-1"), _ticket(), "pilot")
    _set_fields(modal, "1", "")

    await modal.on_submit(inter)

    assert main.training_log_beta["counter"] == 7
