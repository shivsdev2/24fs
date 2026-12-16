# Tests for baba.py

Run all tests from the project root:

```
pytest
```

or just this folder:

```
pytest test
```

## How it works

- `conftest.py` imports `baba.py` inside a temporary folder, so the tests never
  touch the real `bot_data/`, `flights.db` or archive files. It also resets the
  in-memory dicts before each test.
- `fakes.py` holds small fake Discord objects (guild, channel, member, role,
  interaction). They copy only what the bot reads: ids, names, permissions and
  the async send/edit calls.
- No test needs a Discord token or a network connection.

## Files

| File | Covers |
| --- | --- |
| `test_helpers.py` | XP formula, formatting, JSON, cache, permissions, force-close, ranking, tickets, swear log, config load |
| `test_commands.py` | Command registration, rank, leaderboard, setlevel, addpoints, profile, moderation, swear stats, config panel |
| `test_tickets.py` | `on_message`, idle-timer cancel, XP on message, profanity filter, idle restore, log flushing |
| `test_beta_logs.py` | Beta training logs: topics, rollover, forum embeds, modal submit/edit, all 3 commands |
| `test_trainer_stats.py` | Trainer stats panel: snapshot, embeds, dropdown, command |
| `test_shop.py` | Purchases, shop users, transaction log, archives |
| `test_database.py` | SQLite flight database and its RAM cache |
| `test_more.py` | Categories, level rewards, promotions, config commands, flight guards, loops, shutdown |
| `test_coverage.py` | Fails if a function in `baba.py` has no test |

## The coverage test

`test_coverage.py` reads every function in `baba.py` and checks that each one
appears in a test file. A few functions cannot run without a live gateway,
network access or a real 24 hour wait. Those are listed in `ALLOWED` with the
reason. Add a new function to `baba.py` and this test fails until you test it
or add it to `ALLOWED`.
