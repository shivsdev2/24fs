"""Tests for the small helpers: XP, formatting, cache, permissions, tickets."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone

import pytest

import baba
from fakes import FakeMember, FakePermissions, FakeRole, make_interaction

IDLE_ROLE = baba.IDLE_ROLE_ID
STAFF_ROLE = 1400000000000000001
MOD_ROLE = 1400000000000000002


# ---------------------------------------------------------------------------
# XP and levels
# ---------------------------------------------------------------------------

def test_calculate_xp_for_level():
    assert baba.calculate_xp_for_level(1) == 750
    assert baba.calculate_xp_for_level(2) == 2000
    assert baba.calculate_xp_for_level(10) == 12000


@pytest.mark.parametrize("level", list(range(0, 41)))
def test_get_level_from_xp_matches_thresholds(level):
    total = sum(baba.calculate_xp_for_level(i) for i in range(1, level + 1))
    assert baba.get_level_from_xp(total) == level
    if total > 0:
        assert baba.get_level_from_xp(total - 1) == level - 1


def test_get_level_from_xp_edge_cases():
    assert baba.get_level_from_xp(0) == 0
    assert baba.get_level_from_xp(-50) == 0
    assert baba.get_level_from_xp(749) == 0
    assert baba.get_level_from_xp(750) == 1


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def test_format_price():
    assert baba.format_price(0) == "0"
    assert baba.format_price(1500) == "1,500"


def test_normalize_text():
    assert baba.normalize_text("4ss") == "ass"
    assert baba.normalize_text(r"BAD\(word\)") == "badword"


def test_sanitize_name():
    assert baba._sanitize_name('a/b:c*?') == "a_b_c__"
    assert baba._sanitize_name("  ok-name  ") == "ok-name"


# ---------------------------------------------------------------------------
# JSON helpers
# ---------------------------------------------------------------------------

def test_save_and_load_json_sync_roundtrip(tmp_path):
    path = str(tmp_path / "data.json")
    baba._save_json_sync(path, {"a": 1})
    assert baba._load_json_sync(path, {}) == {"a": 1}
    assert baba._load_json_sync(str(tmp_path / "missing.json"), "fallback") == "fallback"


async def test_save_json_is_a_no_op_after_shutdown(tmp_path):
    path = str(tmp_path / "data.json")
    baba._shutdown_flag = True
    await baba.save_json(path, {"a": 1})
    assert not (tmp_path / "data.json").exists()


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------

def test_lru_cache_get_set_and_hits():
    cache = baba.LRUCache(maxsize=2)
    cache.set("a", 1)
    cache.set("b", 2)
    assert cache.get("a") == 1
    assert cache.get("missing") is None
    assert cache.hits == 1
    assert cache.misses == 1


def test_lru_cache_evicts_oldest():
    cache = baba.LRUCache(maxsize=2)
    cache.set("a", 1)
    cache.set("b", 2)
    cache.set("c", 3)
    assert cache.get("a") is None
    assert cache.get("c") == 3
    assert len(cache.cache) == 2


def test_lru_cache_invalidate_and_stats():
    cache = baba.LRUCache(maxsize=4)
    cache.set("a", 1)
    cache.get("a")
    assert "1/4 entries" in cache.stats()
    cache.invalidate("a")
    assert cache.get("a") is None
    cache.set("b", 2)
    cache.invalidate()
    assert len(cache.cache) == 0


# ---------------------------------------------------------------------------
# Permissions
# ---------------------------------------------------------------------------

def _interaction_with_roles(*role_ids):
    inter = make_interaction()
    inter.user.roles = [FakeRole(rid) for rid in role_ids]
    return inter


def test_is_staff():
    baba.config["ticket_staff_role"] = STAFF_ROLE
    assert baba._is_staff(_interaction_with_roles(STAFF_ROLE)) is True
    assert baba._is_staff(_interaction_with_roles()) is False
    admin = make_interaction(admin=True)
    assert baba._is_staff(admin) is True


def test_is_moderator_and_member_variant():
    baba.config["mod_role"] = MOD_ROLE
    assert baba._is_moderator(_interaction_with_roles(MOD_ROLE)) is True
    assert baba._is_moderator(_interaction_with_roles()) is False
    member = FakeMember(5, "m", roles=[FakeRole(MOD_ROLE)])
    assert baba._member_is_moderator(member) is True
    plain = FakeMember(6, "p", permissions=FakePermissions())
    assert baba._member_is_moderator(plain) is False


def test_is_trainer():
    assert baba._is_trainer(_interaction_with_roles(IDLE_ROLE)) is True
    assert baba._is_trainer(make_interaction(admin=True)) is True
    assert baba._is_trainer(_interaction_with_roles()) is False


def test_is_training_dept():
    baba.config["training_department_role"] = STAFF_ROLE
    assert baba._is_training_dept(_interaction_with_roles(STAFF_ROLE)) is True
    assert baba._is_training_dept(_interaction_with_roles(IDLE_ROLE)) is True
    assert baba._is_training_dept(_interaction_with_roles()) is False


# ---------------------------------------------------------------------------
# Force close press counter
# ---------------------------------------------------------------------------

def test_purge_force_close_keeps_only_this_user_and_recent():
    channel = 7001
    now = datetime.now(timezone.utc).timestamp()
    baba.force_close_presses[channel] = [(1, now), (2, now), (1, now - 120)]

    fresh = baba._purge_force_close(channel, 1)
    assert [uid for uid, _ in fresh] == [1]
    assert len(fresh) == 1                      # the 120 s old press is gone
    assert all(uid == 1 for uid, _ in baba.force_close_presses[channel])


def test_purge_force_close_caps_channel_count():
    for cid in range(baba._FORCE_CLOSE_CHANNEL_CAP):
        baba.force_close_presses[cid] = []
    baba._purge_force_close(99999, 1)
    assert len(baba.force_close_presses) == baba._FORCE_CLOSE_CHANNEL_CAP
    assert 99999 in baba.force_close_presses
    assert 0 not in baba.force_close_presses    # the oldest channel was dropped


# ---------------------------------------------------------------------------
# Ranking cache
# ---------------------------------------------------------------------------

async def test_get_ranked_users_sorts_and_caches():
    baba.levels_data["1"] = {"xp": 100, "level": 0}
    baba.levels_data["2"] = {"xp": 5000, "level": 4}
    baba.levels_data["3"] = {"xp": 0, "level": 0}

    ranked = await baba.get_ranked_users()
    assert [uid for uid, _ in ranked] == ["2", "1"]

    baba.levels_data["4"] = {"xp": 9000, "level": 5}
    assert len(await baba.get_ranked_users()) == 2   # still cached

    baba.invalidate_rank_cache()
    assert len(await baba.get_ranked_users()) == 3


# ---------------------------------------------------------------------------
# Ticket bookkeeping
# ---------------------------------------------------------------------------

async def test_record_ticket_creation_and_closure():
    await baba.record_ticket_creation(42, "bob", 501, "training-1", "Flight Training", "training")

    record = baba.user_tickets_data["42"]
    assert record["counts"]["Flight Training"] == 1
    assert record["counts"]["total"] == 1
    assert record["tickets"]["501"]["status"] == "open"

    await baba.record_ticket_closure(501, "closed")
    assert baba.user_tickets_data["42"]["tickets"]["501"]["status"] == "closed"
    assert baba.user_tickets_data["42"]["tickets"]["501"]["closed_at"] is not None


async def test_record_ticket_closure_unknown_channel_is_safe():
    await baba.record_ticket_closure(123456, "closed")
    assert baba.user_tickets_data == {}


# ---------------------------------------------------------------------------
# Swear log
# ---------------------------------------------------------------------------

async def test_log_swear_event_counts_and_trims():
    await baba.log_swear_event(9, "eve", 77, "general", "word")
    assert baba.swear_data["9"]["total_count"] == 1

    baba.swear_data["9"]["events"] = [{"timestamp": "x"} for _ in range(1000)]
    await baba.log_swear_event(9, "eve", 77, "general", "word")
    assert len(baba.swear_data["9"]["events"]) == 1000
    assert baba.swear_data["9"]["total_count"] == 2


# ---------------------------------------------------------------------------
# Debounced level writes
# ---------------------------------------------------------------------------

async def test_flush_levels_writes_only_when_dirty(tmp_path, monkeypatch):
    calls = []

    async def fake_save(path, data):
        calls.append((path, dict(data)))

    monkeypatch.setattr(baba, "save_json", fake_save)

    await baba.flush_levels()
    assert calls == []

    baba._mark_levels_dirty()
    await baba.flush_levels()
    assert len(calls) == 1
    assert baba._levels_dirty is False


# ---------------------------------------------------------------------------
# Config loading
# ---------------------------------------------------------------------------

def test_load_config_adds_defaults_and_fixes_reward_keys(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    payload = dict(baba.DEFAULT_CONFIG)
    payload["level_rewards"] = {1: "A", "3": "B", "bad": "C"}
    path.write_text(json.dumps(payload))

    monkeypatch.setattr(baba, "CONFIG_FILE", str(path))
    loaded = baba.load_config()

    assert loaded["level_rewards"] == {"1": "A", "3": "B"}
    assert "welcome_image_url" in loaded
    assert json.loads(path.read_text())["level_rewards"] == {"1": "A", "3": "B"}
