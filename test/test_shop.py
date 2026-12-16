"""Tests for the XP shop: purchase flow, users, archives, log helpers."""

from __future__ import annotations

import json

import pytest

import baba
from fakes import FakeChannel, FakeMember, make_interaction


@pytest.fixture
def shop(monkeypatch):
    baba.shop_data.clear()
    baba.shop_data.update({"users": {}, "airlines": {}, "transactions": []})
    baba.shop_items_data = {
        "airline1": {
            "display_name": "Test Air",
            "items": {
                "item1": {"name": "Hat", "price": 500},
                "item2": {"name": "Wings", "price": 5000},
            },
        }
    }
    baba.levels_data["100"] = {"xp": 1000, "level": 1}

    async def _noop(*args, **kwargs):
        return None

    monkeypatch.setattr(baba, "log_shop_transaction", _noop)
    yield baba.shop_data
    baba.shop_items_data = {}


async def test_process_purchase_rejects_unknown_airline(shop):
    user = FakeMember(100, "bob")
    ok, message = await baba.process_purchase(user, "nope", "item1")
    assert ok is False
    assert "Invalid airline" in message


async def test_process_purchase_rejects_unknown_item(shop):
    user = FakeMember(100, "bob")
    ok, message = await baba.process_purchase(user, "airline1", "nope")
    assert ok is False
    assert "Invalid item" in message


async def test_process_purchase_insufficient_xp(shop):
    user = FakeMember(100, "bob")
    ok, message = await baba.process_purchase(user, "airline1", "item2")
    assert ok is False
    assert "Insufficient XP" in message
    assert baba.levels_data["100"]["xp"] == 1000


async def test_process_purchase_success(shop):
    guild = make_interaction().guild
    user = FakeMember(100, "bob", guild=guild)

    ok, message = await baba.process_purchase(user, "airline1", "item1")

    assert ok is True
    assert "Hat" in message
    assert baba.levels_data["100"]["xp"] == 500
    purchases = baba.shop_data["users"]["100"]["purchases"]
    assert purchases[0]["item_id"] == "item1"
    assert purchases[0]["price"] == 500


def test_get_shop_user_creates_and_strips_balance(shop):
    baba.shop_data["users"]["5"] = {"user_id": 5, "balance": 99}
    record = baba.get_shop_user(5)
    assert "balance" not in record
    assert baba.get_shop_user(6) == {"user_id": 6, "purchases": []}


async def test_archive_old_transactions_skips_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(baba, "LOG_ARCHIVE_DIR", str(tmp_path))
    await baba._archive_old_transactions([])
    assert list(tmp_path.iterdir()) == []

    await baba._archive_old_transactions([{"id": 1}])
    files = list(tmp_path.iterdir())
    assert len(files) == 1
    assert json.loads(files[0].read_text())["transactions"] == [{"id": 1}]


async def test_log_shop_transaction_sends_embed(monkeypatch):
    channel = FakeChannel(77, "shop-log")
    monkeypatch.setattr(baba.bot, "get_channel", lambda cid: channel)
    transaction = {
        "transaction_id": "txn_1", "user_id": 1, "username": "bob",
        "display_name": "Bob", "action": "purchase", "airline_name": "Test Air",
        "item_name": "Hat", "price": 500, "balance_before": 1000,
        "balance_after": 500, "guild_name": "G", "guild_id": 9,
    }
    await baba.log_shop_transaction(FakeMember(1, "bob"), transaction)

    embed = channel.sent[0]["embed"]
    assert embed.title == "Transaction Log"
    assert "500 xp" in [f.value for f in embed.fields if f.name == "Price"][0]


async def test_log_shop_admin_action_sends_embed(monkeypatch):
    channel = FakeChannel(78, "shop-log")
    monkeypatch.setattr(baba.bot, "get_channel", lambda cid: channel)
    inter = make_interaction(uid=7)
    inter.user.mention = "<@7>"

    await baba.log_shop_admin_action(inter, "add_item", "added a hat")

    embed = channel.sent[0]["embed"]
    assert embed.title == "Marketplace Admin Action"
    assert "added a hat" in [f.value for f in embed.fields][-1]


async def test_log_shop_transaction_without_channel_is_safe(monkeypatch):
    monkeypatch.setattr(baba.bot, "get_channel", lambda cid: None)
    await baba.log_shop_transaction(FakeMember(1, "bob"), {
        "transaction_id": "t", "user_id": 1, "username": "b", "display_name": "B",
        "action": "a", "item_name": "i", "price": 1, "balance_before": 2,
        "balance_after": 1, "guild_name": "G", "guild_id": 9,
    })
