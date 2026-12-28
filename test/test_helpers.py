"""Tests for the small helpers: XP, formatting, cache, permissions, tickets."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone

import pytest

import main
from fakes import FakeMember, FakePermissions, FakeRole, make_interaction

IDLE_ROLE = main.IDLE_ROLE_ID
STAFF_ROLE = 1400000000000000001
MOD_ROLE = 1400000000000000002


# ---------------------------------------------------------------------------
# XP and levels
# ---------------------------------------------------------------------------

def test_calculate_xp_for_level():
    assert main.calculate_xp_for_level(1) == 750
    assert main.calculate_xp_for_level(2) == 2000
    assert main.calculate_xp_for_level(10) == 12000


@pytest.mark.parametrize("level", list(range(0, 31)))
def test_total_xp_for_level_matches_sum(level):
    expected = sum(main.calculate_xp_for_level(i) for i in range(1, level + 1))
    assert main.total_xp_for_level(level) == expected


def test_total_xp_for_level_negative_is_zero():
    assert main.total_xp_for_level(-5) == 0


@pytest.mark.parametrize("level", list(range(0, 41)))
def test_get_level_from_xp_matches_thresholds(level):
    total = sum(main.calculate_xp_for_level(i) for i in range(1, level + 1))
    assert main.get_level_from_xp(total) == level
    if total > 0:
        assert main.get_level_from_xp(total - 1) == level - 1


def test_get_level_from_xp_edge_cases():
    assert main.get_level_from_xp(0) == 0
    assert main.get_level_from_xp(-50) == 0
    assert main.get_level_from_xp(749) == 0
    assert main.get_level_from_xp(750) == 1


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def test_format_price():
    assert main.format_price(0) == "0"
    assert main.format_price(1500) == "1,500"


def test_normalize_text():
    assert main.normalize_text("4ss") == "ass"
    assert main.normalize_text(r"BAD\(word\)") == "badword"


def test_sanitize_name():
    assert main._sanitize_name('a/b:c*?') == "a_b_c__"
    assert main._sanitize_name("  ok-name  ") == "ok-name"


# ---------------------------------------------------------------------------
# JSON helpers
# ---------------------------------------------------------------------------

def test_save_and_load_json_sync_roundtrip(tmp_path):
    path = str(tmp_path / "data.json")
    main._save_json_sync(path, {"a": 1})
    assert main._load_json_sync(path, {}) == {"a": 1}
    assert main._load_json_sync(str(tmp_path / "missing.json"), "fallback") == "fallback"


async def test_save_json_is_a_no_op_after_shutdown(tmp_path):
    path = str(tmp_path / "data.json")
    main._shutdown_flag = True
    await main.save_json(path, {"a": 1})
    assert not (tmp_path / "data.json").exists()


async def test_spawn_task_keeps_reference_until_done():
    import asyncio

    started = asyncio.Event()

    async def work():
        started.set()
        await asyncio.sleep(0)

    task = main._spawn_task(work())
    assert task in main._background_tasks
    await started.wait()
    await task
    await asyncio.sleep(0)
    assert task not in main._background_tasks


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------

def test_lru_cache_get_set_and_hits():
    cache = main.LRUCache(maxsize=2)
    cache.set("a", 1)
    cache.set("b", 2)
    assert cache.get("a") == 1
    assert cache.get("missing") is None
    assert cache.hits == 1
    assert cache.misses == 1


def test_lru_cache_evicts_oldest():
    cache = main.LRUCache(maxsize=2)
    cache.set("a", 1)
    cache.set("b", 2)
    cache.set("c", 3)
    assert cache.get("a") is None
    assert cache.get("c") == 3
    assert len(cache.cache) == 2


def test_lru_cache_invalidate_and_stats():
    cache = main.LRUCache(maxsize=4)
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
    main.config["ticket_staff_role"] = STAFF_ROLE
    assert main._is_staff(_interaction_with_roles(STAFF_ROLE)) is True
    assert main._is_staff(_interaction_with_roles()) is False
    admin = make_interaction(admin=True)
    assert main._is_staff(admin) is True


def test_is_moderator_and_member_variant():
    main.config["mod_role"] = MOD_ROLE
    assert main._is_moderator(_interaction_with_roles(MOD_ROLE)) is True
    assert main._is_moderator(_interaction_with_roles()) is False
    member = FakeMember(5, "m", roles=[FakeRole(MOD_ROLE)])
    assert main._member_is_moderator(member) is True
    plain = FakeMember(6, "p", permissions=FakePermissions())
    assert main._member_is_moderator(plain) is False


def test_is_trainer():
    assert main._is_trainer(_interaction_with_roles(IDLE_ROLE)) is True
    assert main._is_trainer(make_interaction(admin=True)) is True
    assert main._is_trainer(_interaction_with_roles()) is False


def test_is_training_dept():
    main.config["training_department_role"] = STAFF_ROLE
    assert main._is_training_dept(_interaction_with_roles(STAFF_ROLE)) is True
    assert main._is_training_dept(_interaction_with_roles(IDLE_ROLE)) is True
    assert main._is_training_dept(_interaction_with_roles()) is False


# ---------------------------------------------------------------------------
# Force close press counter
# ---------------------------------------------------------------------------

def test_purge_force_close_keeps_only_this_user_and_recent():
    channel = 7001
    now = datetime.now(timezone.utc).timestamp()
    main.force_close_presses[channel] = [(1, now), (2, now), (1, now - 120)]

    fresh = main._purge_force_close(channel, 1)
    assert [uid for uid, _ in fresh] == [1]
    assert len(fresh) == 1                      # the 120 s old press is gone
    assert all(uid == 1 for uid, _ in main.force_close_presses[channel])


def test_purge_force_close_caps_channel_count():
    for cid in range(main._FORCE_CLOSE_CHANNEL_CAP):
        main.force_close_presses[cid] = []
    main._purge_force_close(99999, 1)
    assert len(main.force_close_presses) == main._FORCE_CLOSE_CHANNEL_CAP
    assert 99999 in main.force_close_presses
    assert 0 not in main.force_close_presses    # the oldest channel was dropped


# ---------------------------------------------------------------------------
# Ranking cache
# ---------------------------------------------------------------------------

async def test_get_ranked_users_sorts_and_caches():
    main.levels_data["1"] = {"xp": 100, "level": 0}
    main.levels_data["2"] = {"xp": 5000, "level": 4}
    main.levels_data["3"] = {"xp": 0, "level": 0}

    ranked = await main.get_ranked_users()
    assert [uid for uid, _ in ranked] == ["2", "1"]

    main.levels_data["4"] = {"xp": 9000, "level": 5}
    assert len(await main.get_ranked_users()) == 2   # still cached

    main.invalidate_rank_cache()
    assert len(await main.get_ranked_users()) == 3


async def test_get_xp_rank_reads_cached_map():
    main.levels_data["1"] = {"xp": 100, "level": 0}
    main.levels_data["2"] = {"xp": 900, "level": 1}
    main.invalidate_rank_cache()

    assert await main.get_xp_rank(1) == 2
    assert await main.get_xp_rank(2) == 1
    assert main._rank_cache["ranks"] == {"2": 1, "1": 2}


# ---------------------------------------------------------------------------
# Ticket bookkeeping
# ---------------------------------------------------------------------------

async def test_record_ticket_creation_and_closure():
    await main.record_ticket_creation(42, "bob", 501, "training-1", "Flight Training", "training")

    record = main.user_tickets_data["42"]
    assert record["counts"]["Flight Training"] == 1
    assert record["counts"]["total"] == 1
    assert record["tickets"]["501"]["status"] == "open"

    await main.record_ticket_closure(501, "closed")
    assert main.user_tickets_data["42"]["tickets"]["501"]["status"] == "closed"
    assert main.user_tickets_data["42"]["tickets"]["501"]["closed_at"] is not None


async def test_record_ticket_closure_unknown_channel_is_safe():
    await main.record_ticket_closure(123456, "closed")
    assert main.user_tickets_data == {}


# ---------------------------------------------------------------------------
# Swear log
# ---------------------------------------------------------------------------

async def test_log_swear_event_counts_and_trims():
    await main.log_swear_event(9, "eve", 77, "general", "word")
    assert main.swear_data["9"]["total_count"] == 1

    main.swear_data["9"]["events"] = [{"timestamp": "x"} for _ in range(1000)]
    await main.log_swear_event(9, "eve", 77, "general", "word")
    assert len(main.swear_data["9"]["events"]) == 1000
    assert main.swear_data["9"]["total_count"] == 2


# ---------------------------------------------------------------------------
# Debounced level writes
# ---------------------------------------------------------------------------

async def test_flush_levels_writes_only_when_dirty(tmp_path, monkeypatch):
    calls = []

    async def fake_save(path, data):
        calls.append((path, dict(data)))

    monkeypatch.setattr(main, "save_json", fake_save)

    await main.flush_levels()
    assert calls == []

    main._mark_levels_dirty()
    await main.flush_levels()
    assert len(calls) == 1
    assert main._levels_dirty is False


# ---------------------------------------------------------------------------
# Config loading
# ---------------------------------------------------------------------------

def test_load_config_adds_defaults_and_fixes_reward_keys(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    payload = dict(main.DEFAULT_CONFIG)
    payload["level_rewards"] = {1: "A", "3": "B", "bad": "C"}
    path.write_text(json.dumps(payload))

    monkeypatch.setattr(main, "CONFIG_FILE", str(path))
    loaded = main.load_config()

    assert loaded["level_rewards"] == {"1": "A", "3": "B"}
    assert "welcome_image_url" in loaded
    assert json.loads(path.read_text())["level_rewards"] == {"1": "A", "3": "B"}


# ---------------------------------------------------------------------------
# Cached lookups, shared HTTP session and welcome image helpers
# ---------------------------------------------------------------------------

def test_save_json_sync_writes_compact_json(tmp_path):
    path = tmp_path / "compact.json"
    main._save_json_sync(str(path), {"a": 1, "b": [2, 3]})
    assert path.read_text() == '{"a":1,"b":[2,3]}'


async def test_get_or_fetch_user_prefers_cache(monkeypatch):
    cached = FakeMember(100, "alice")
    calls = []
    monkeypatch.setattr(main.bot, "get_user", lambda uid: cached)

    async def fake_fetch(uid):
        calls.append(uid)
        return None

    monkeypatch.setattr(main.bot, "fetch_user", fake_fetch)
    assert await main._get_or_fetch_user(100) is cached
    assert calls == []


async def test_get_or_fetch_user_fetches_on_miss_and_handles_failure(monkeypatch):
    fetched = FakeMember(100, "alice")
    monkeypatch.setattr(main.bot, "get_user", lambda uid: None)

    async def fake_fetch(uid):
        if uid == 404:
            raise RuntimeError("no user")
        return fetched

    monkeypatch.setattr(main.bot, "fetch_user", fake_fetch)
    assert await main._get_or_fetch_user(100) is fetched
    assert await main._get_or_fetch_user(404) is None


async def test_get_or_fetch_channel_prefers_cache_and_falls_back(monkeypatch):
    from fakes import FakeChannel

    cached = FakeChannel(1, "cached")
    fetched = FakeChannel(2, "fetched")
    calls = []
    monkeypatch.setattr(main.bot, "get_channel", lambda cid: cached if cid == 1 else None)

    async def fake_fetch(cid):
        calls.append(cid)
        if cid == 404:
            raise RuntimeError("no channel")
        return fetched

    monkeypatch.setattr(main.bot, "fetch_channel", fake_fetch)
    assert await main._get_or_fetch_channel(1) is cached
    assert calls == []
    assert await main._get_or_fetch_channel(2) is fetched
    assert await main._get_or_fetch_channel(404) is None
    assert calls == [2, 404]


async def test_get_http_session_is_reused_and_closed():
    try:
        first = main._get_http_session()
        second = main._get_http_session()
        assert first is second
        assert first.closed is False
    finally:
        await main.close_http_session()
    assert main._http_session is None


class _FakeResp:
    def __init__(self, status, body):
        self.status = status
        self._body = body

    async def read(self):
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _FakeSession:
    def __init__(self, status, body):
        self.status = status
        self.body = body
        self.urls = []

    def get(self, url):
        self.urls.append(url)
        return _FakeResp(self.status, self.body)


async def test_download_bytes_uses_shared_session(monkeypatch):
    session = _FakeSession(200, b"data")
    monkeypatch.setattr(main, "_get_http_session", lambda: session)
    assert await main._download_bytes("http://x/bg.png") == b"data"
    assert session.urls == ["http://x/bg.png"]

    session.status = 404
    assert await main._download_bytes("http://x/missing.png") is None


async def test_download_bytes_returns_none_on_error(monkeypatch):
    class Boom:
        def get(self, url):
            raise RuntimeError("offline")

    monkeypatch.setattr(main, "_get_http_session", lambda: Boom())
    assert await main._download_bytes("http://x/bg.png") is None


async def test_get_welcome_background_caches_in_ram(monkeypatch):
    main._welcome_bg_cache.clear()
    calls = []

    async def fake_download(url):
        calls.append(url)
        return b"bg"

    monkeypatch.setattr(main, "_download_bytes", fake_download)
    assert await main._get_welcome_background("http://x/bg.png") == b"bg"
    assert await main._get_welcome_background("http://x/bg.png") == b"bg"
    assert calls == ["http://x/bg.png"]


async def test_get_welcome_background_keeps_cache_on_failure(monkeypatch):
    main._welcome_bg_cache.clear()
    main._welcome_bg_cache["http://x/bg.png"] = (b"old", time.time())

    async def fail(url):
        return None

    monkeypatch.setattr(main, "_download_bytes", fail)
    assert await main._get_welcome_background("http://x/bg.png") == b"old"


def _png_bytes(width, height, colour):
    import io
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGBA", (width, height), colour).save(buf, format="PNG")
    return buf.getvalue()


def test_compose_welcome_image_returns_png():
    bg = _png_bytes(400, 400, (10, 20, 30, 255))
    avatar = _png_bytes(64, 64, (200, 10, 10, 255))
    png = main._compose_welcome_image(bg, avatar, "alice", 7)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"


async def test_create_welcome_image_uses_cached_bg_and_thread(monkeypatch):
    from types import SimpleNamespace

    main.config["welcome_image_url"] = "http://x/bg.png"
    bg = _png_bytes(400, 400, (0, 0, 0, 255))
    avatar = _png_bytes(64, 64, (255, 255, 255, 255))
    calls = []

    async def fake_bg(url):
        calls.append(("bg", url))
        return bg

    async def fake_download(url):
        calls.append(("av", url))
        return avatar

    monkeypatch.setattr(main, "_get_welcome_background", fake_bg)
    monkeypatch.setattr(main, "_download_bytes", fake_download)

    member = SimpleNamespace(
        display_name="alice",
        avatar=None,
        default_avatar=SimpleNamespace(url="http://x/avatar.png"),
    )
    file = await main.create_welcome_image(member, 7)
    assert file is not None
    assert file.filename == "welcome.png"
    assert calls == [("bg", "http://x/bg.png"), ("av", "http://x/avatar.png")]
