"""Tests for the trainer stats panel."""

from __future__ import annotations

import types

import pytest

import main
from fakes import FakeGuild, make_interaction

ADMIN_ID = main.TRAINER_STATS_ADMIN_ID
NOW = "2026-12-14T10:00:00+00:00"


@pytest.fixture
def logs():
    main.training_logs_data.clear()
    main.training_logs_data["1001"] = [
        {"timestamp": NOW, "trainer_id": 555, "trainer_name": "Ann#0001",
         "trainee_id": 1, "trainee_name": "Bob", "summary": "IFR basics",
         "session_duration": 60},
        {"timestamp": NOW, "trainer_id": 555, "trainer_name": "Ann#0001",
         "trainee_id": 2, "trainee_name": "Cid", "summary": "Landings",
         "session_duration": 30},
    ]
    main.training_logs_data["1002"] = [
        {"timestamp": NOW, "trainer_id": 777, "trainer_name": "Sam#0002",
         "trainee_id": 3, "trainee_name": "Dan", "summary": "ATC tower",
         "session_duration": 45},
    ]
    main.trainer_stats_data["555"] = {"completed_tickets": 2}
    return main.training_logs_data


async def test_build_snapshot_totals(logs):
    stats = await main.build_trainer_stats_snapshot()

    assert set(stats) == {"555", "777"}
    ann = stats["555"]
    assert ann["sessions"] == 2
    assert ann["minutes"] == 90
    assert ann["completed"] == 2
    assert len(ann["trainees"]) == 2
    assert stats["777"]["sessions"] == 1
    assert stats["777"]["completed"] == 0
    assert ann["first"] == NOW and ann["last"] == NOW


async def test_build_snapshot_skips_logs_without_trainer(logs):
    main.training_logs_data["1003"] = [{"timestamp": NOW, "summary": "no trainer"}]
    stats = await main.build_trainer_stats_snapshot()
    assert set(stats) == {"555", "777"}


def test_fmt_ts():
    assert main._fmt_ts(None) == "Unknown"
    assert main._fmt_ts("2026-12-14T10:00:00+00:00").startswith("2026-12-14")
    assert main._fmt_ts("not-a-date") == "not-a-date"


async def test_overview_embed(logs):
    stats = await main.build_trainer_stats_snapshot()
    embed = main._trainer_overview_embed(stats)

    assert "2** trainer" in embed.description
    assert "3** session" in embed.description
    assert "2h 15m" in embed.description
    assert len(embed.fields) == 2
    assert "Tickets closed: **2**" in embed.fields[0].value


async def test_overview_embed_truncates_after_24(logs):
    for trainer in range(30):
        main.training_logs_data[str(9000 + trainer)] = [{
            "timestamp": NOW, "trainer_id": 1000 + trainer,
            "trainer_name": f"T{trainer}", "summary": "x", "session_duration": 5,
        }]
    stats = await main.build_trainer_stats_snapshot()
    embed = main._trainer_overview_embed(stats)
    assert len(embed.fields) == 24
    assert "Showing 24 of 32" in embed.footer.text


async def test_detail_embed(logs):
    stats = await main.build_trainer_stats_snapshot()
    embed = main._trainer_detail_embed(stats["555"], FakeGuild())

    names = [field.name for field in embed.fields]
    assert names[:3] == ["Sessions logged", "Total time", "Average session"]
    assert embed.fields[0].value == "2"
    assert embed.fields[2].value == "45 min"
    assert "IFR basics" in embed.fields[-1].value


async def test_stats_select_options_and_callback(logs):
    stats = await main.build_trainer_stats_snapshot()
    view = main.TrainerStatsView(stats)
    select = view.children[0]

    assert [(o.label, o.value) for o in select.options] == [("Ann#0001", "555"), ("Sam#0002", "777")]

    select._values = ["555"]
    inter = make_interaction()
    await select.callback(inter)

    embed = inter.response.messages[-1]["embed"]
    assert embed.title == "🧑‍✈️ Ann#0001"
    assert isinstance(inter.response.messages[-1]["view"], main.TrainerDetailView)


async def test_detail_view_back_button(logs):
    stats = await main.build_trainer_stats_snapshot()
    view = main.TrainerDetailView(stats)
    button = next(c for c in view.children if getattr(c, "label", None) == "◀ All trainers")

    inter = make_interaction()
    await button.callback(inter)

    embed = inter.response.messages[-1]["embed"]
    assert embed.title == "🧑‍✈️ Trainer Stats"


async def test_trainer_stats_command_denied():
    inter = make_interaction(uid=1)
    await main.trainer_stats.callback(inter)
    assert "permission" in inter.text().lower()


async def test_trainer_stats_command_without_logs():
    inter = make_interaction(uid=ADMIN_ID)
    await main.trainer_stats.callback(inter)
    assert "No training sessions" in inter.text()


async def test_trainer_stats_command_sends_panel(logs):
    inter = make_interaction(uid=ADMIN_ID)
    await main.trainer_stats.callback(inter)

    assert inter.response.deferred == 1
    assert inter.followup.messages, "panel not sent"
    assert inter.followup.messages[0]["embed"].title == "🧑‍✈️ Trainer Stats"


def test_select_falls_back_when_no_sessions():
    select = main.TrainerStatsSelect({})
    assert select.options[0].label == "No sessions logged"


async def test_select_callback_for_unknown_value(logs):
    stats = await main.build_trainer_stats_snapshot()
    select = main.TrainerStatsSelect(stats)
    select._values = ["12345"]
    inter = make_interaction()
    await select.callback(inter)
    assert "No data" in inter.text()
