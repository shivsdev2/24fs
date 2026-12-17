"""Tests for the SQLite flight database and its RAM cache."""

from __future__ import annotations

import pytest

import main


def _flight(**overrides):
    data = {
        "callsign": "BAW123",
        "aircraft": "B738",
        "flight_rules": "IFR",
        "departing": "EGLL",
        "arriving": "EGKK",
        "route": "DCT",
        "flight_level": "FL350",
    }
    data.update(overrides)
    return data


@pytest.fixture
def db(tmp_path):
    return main.DatabaseManager(str(tmp_path / "flights.db"))


async def test_add_and_count_flights(db):
    await db.add_flight("1", "bob", _flight())
    await db.add_flight("1", "bob", _flight(callsign="BAW456"))
    await db.add_flight("2", "eve", _flight())

    assert await db.get_user_flight_count("1") == 2
    assert await db.get_user_flight_count("2") == 1
    assert await db.get_all_flight_count() == 3


async def test_get_user_flights_returns_rows(db):
    await db.add_flight("1", "bob", _flight(callsign="BAW123"))
    await db.add_flight("1", "bob", _flight(callsign="BAW456"))

    flights = await db.get_user_flights("1", limit=10)
    assert len(flights) == 2
    assert "BAW123" in [f["callsign"] for f in flights]


async def test_leaderboard_is_ordered(db):
    await db.add_flight("1", "bob", _flight())
    await db.add_flight("2", "eve", _flight())
    await db.add_flight("2", "eve", _flight())

    board = await db.get_leaderboard(10)
    assert board[0] == ("eve", 2)
    assert board[1] == ("bob", 1)


async def test_cache_is_used_and_invalidated(db):
    await db.add_flight("1", "bob", _flight())
    await db.get_user_flight_count("1")
    hits_before = db._cache.hits

    await db.get_user_flight_count("1")
    assert db._cache.hits == hits_before + 1

    await db.add_flight("1", "bob", _flight())
    assert await db.get_user_flight_count("1") == 2


async def test_cache_stats_text(db):
    await db.get_user_flight_count("42")
    text = db._cache.stats()
    assert "entries" in text and "hit rate" in text


async def test_long_fields_are_trimmed(db):
    await db.add_flight("1", "x" * 100, _flight(callsign="A" * 40))
    flights = await db.get_user_flights("1")
    assert len(flights[0]["callsign"]) == 20
