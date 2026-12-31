import discord
from discord.ext import commands, tasks
from discord import app_commands
from dotenv import load_dotenv
import json
import os
import shutil
import asyncio
import copy
import math
import random
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Tuple
import io
import aiohttp
from PIL import Image, ImageDraw, ImageFont
from discord.ui import TextInput
import signal
import sys
import sqlite3
import threading
from collections import OrderedDict
import inspect
import gc
import re

load_dotenv()

# ============================================================================
# PATHS & DIRECTORIES (Hardened bot)
# ============================================================================

DATA_DIR = "bot_data"
os.makedirs(DATA_DIR, exist_ok=True)

TRANSCRIPT_BASE_DIR = "ticket-transcript"
TRANSCRIPT_DIRS = {
    "atc":         os.path.join(TRANSCRIPT_BASE_DIR, "atc"),
    "ground_crew": os.path.join(TRANSCRIPT_BASE_DIR, "ground-crew"),
    "pilot":       os.path.join(TRANSCRIPT_BASE_DIR, "pilot"),
    "other":       os.path.join(TRANSCRIPT_BASE_DIR, "other"),
}
for _d in TRANSCRIPT_DIRS.values():
    os.makedirs(_d, exist_ok=True)

CONFIG_FILE       = f"{DATA_DIR}/config.json"
LEVELS_FILE       = f"{DATA_DIR}/levels.json"
TICKETS_FILE      = f"{DATA_DIR}/tickets.json"
WARNINGS_FILE     = f"{DATA_DIR}/warnings.json"
USER_TICKETS_FILE = f"{DATA_DIR}/user_tickets.json"
MESSAGE_LOG_FILE  = f"{DATA_DIR}/message_logs.json"
IDLE_STATE_FILE   = f"{DATA_DIR}/idle_state.json"
TOR_REQUESTS_FILE = f"{DATA_DIR}/tor_requests.json"
LOG_ARCHIVE_DIR   = f"{DATA_DIR}/log_archives"
os.makedirs(LOG_ARCHIVE_DIR, exist_ok=True)

MOD_ACTIONS_FILE    = f"{DATA_DIR}/mod_actions.json"
MEMBER_HISTORY_FILE = f"{DATA_DIR}/member_history.json"
CONFIG_AUDIT_FILE   = f"{DATA_DIR}/config_audit.json"
TICKET_SPAM_FILE    = f"{DATA_DIR}/ticket_spam.json"

# Ticket spam rules (chosen thresholds)
TICKET_OPEN_LIMIT     = 3      # max ticket openings per user in the window
TICKET_OPEN_WINDOW    = 600    # 10 minutes
TICKET_OPEN_MAX_OPEN  = 2      # max open tickets a user may have at once
TICKET_CLOSE_LIMIT    = 5      # closes that trigger the close block
TICKET_CLOSE_WINDOW   = 60     # 1 minute
TICKET_CLOSE_COOLDOWN = 3600   # 1 hour close block
TICKET_BLOCK_TIMEOUT  = 28 * 86400  # Discord max timeout: 28 days
TICKET_SPAM_FLAG_CHANNEL_ID = 1470026792516452456
TICKET_SPAM_PING_USER_ID    = 1451656810523000853
MOD_HISTORY_ROLE_ID         = 1451656810451828845
MOD_ACTIONS_CAP     = 5000
MEMBER_HISTORY_CAP  = 50
CONFIG_AUDIT_CAP    = 5000
TICKET_SPAM_LOG_CAP = 5000


# ============================================================================
# CONFIGURATION (Hardened bot)
# ============================================================================

DEFAULT_CONFIG = {
    "ticket_staff_role": None,
    "ticket_log_channel": None,
    "ticket_category": None,
    "application_category": None,

    "atc_training_category":              None,
    "flight_training_category":           None,
    "ground_crew_training_category":      None,
    "atc_training_category_name":         "ATC Training",
    "flight_training_category_name":      "Flight Training",
    "ground_crew_training_category_name": "Ground Crew Training",

    "flight_exam_category": 1532748808989966436,
    "atc_exam_category": 1532748706720387234,
    "ground_crew_exam_category": 1532748887561863300,

    "mod_log_channel": None,
    "mod_role": None,
    
    # Configurable shop roles
    "marketplace_role_id": None,
    "marketplace_admin_role_id": None,

    "xp_allowed_channels":    [],
    "xp_per_message_min":     50,
    "xp_per_message_max":     95,
    "xp_cooldown_ms":         1400,
    "level_curve":            "easy_linear",
    "level_up_channel":       None,
    "level_up_mode":          "only-role-rewards",
    "blacklisted_channels":   [],
    "blacklisted_roles":      [],
    "level_rewards": {
        "1":  "Economy",
        "3":  "Premium economy",
        "5":  "Business class",
        "10": "First Class",
    },
    "xp_multiplier_roles":    {},
    "xp_multiplier_channels": {"chatroom": 2},
    "only_keep_highest_role": True,
    "reset_level_on_leave":   False,
    "welcome_channel":        None,

    "simple_welcome_channel": None,
    "welcome_image_url":      None,

    "boost_channel": 1469667451531956275,
    "boost_role":    1470069617912451102,
    "auto_role":     1470069617912451102,

    "training_department_role":  None,
    "flight_trainer_role":       None,
    "atc_trainer_role":          None,
    "ground_crew_trainer_role":  None,

    "flight_training_student_role":      1451656810439118879,
    "atc_training_student_role":         1470068280692707409,
    "ground_crew_training_student_role": 1470068360656982160,

    "waiting_room_category": None,

    "junior_instructor_role": 1540409395630841967,
    "standard_instructor_role": 1540409668671635516,
    "senior_instructor_role": 1540409920065765416,
    "elite_senior_instructor_role": None,
    "marketing_department_role": None,
}

# ============================================================================
# THREAD-SAFE LOCKS (Hardened bot)
# ============================================================================

_levels_lock = asyncio.Lock()
_ticket_create_lock = asyncio.Lock()
_tickets_lock = asyncio.Lock()
_warnings_lock = asyncio.Lock()
_user_tickets_lock = asyncio.Lock()
_message_logs_lock = asyncio.Lock()
_config_lock = asyncio.Lock()
_idle_state_lock = asyncio.Lock()
_mod_actions_lock = asyncio.Lock()
_member_history_lock = asyncio.Lock()
_config_audit_lock = asyncio.Lock()
_ticket_spam_lock = asyncio.Lock()

_shutdown_flag = False

# ============================================================================
# SYNC JSON HELPERS (Hardened bot)
# ============================================================================

def _load_json_sync(path: str, default):
    if not os.path.exists(path):
        _save_json_sync(path, default)
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        backup = f"{path}.corrupt-{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
        try:
            shutil.copy2(path, backup)
            print(f"⚠️ Could not read {path}: {e}. Backup saved to {backup}")
        except OSError:
            print(f"⚠️ Could not read {path}: {e}")
        return default


def _save_json_sync(path: str, data):
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":"))
        if os.path.getsize(tmp) > 0:
            os.replace(tmp, path)
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass


def load_config() -> dict:
    if not os.path.exists(CONFIG_FILE):
        _save_json_sync(CONFIG_FILE, DEFAULT_CONFIG)
        return copy.deepcopy(DEFAULT_CONFIG)
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        backup = f"{CONFIG_FILE}.corrupt-{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
        try:
            shutil.copy2(CONFIG_FILE, backup)
            print(f"⚠️ Could not read {CONFIG_FILE}: {e}. Backup saved to {backup}")
        except OSError:
            print(f"⚠️ Could not read {CONFIG_FILE}: {e}")
        data = copy.deepcopy(DEFAULT_CONFIG)
        _save_json_sync(CONFIG_FILE, data)
        return data
    changed = False
    for key, value in DEFAULT_CONFIG.items():
        if key not in data:
            data[key] = copy.deepcopy(value)
            changed = True

    # Level reward keys must be strings: handle_level_up() looks up str(level).
    rewards = data.get("level_rewards")
    if isinstance(rewards, dict):
        fixed = {}
        for lvl, role_name in rewards.items():
            try:
                fixed[str(int(lvl))] = role_name
            except (TypeError, ValueError):
                print(f"⚠️ Ignoring level reward with a bad level key: {lvl!r}")
        if fixed != rewards:
            data["level_rewards"] = fixed
            changed = True

    if changed:
        _save_json_sync(CONFIG_FILE, data)
    return data

idle_state = _load_json_sync(IDLE_STATE_FILE, {})
tor_requests = _load_json_sync(TOR_REQUESTS_FILE, {})

# ============================================================================
# ASYNC JSON HELPERS (Hardened bot)
# ============================================================================

async def save_json(path: str, data) -> None:
    if _shutdown_flag:
        return
    if isinstance(data, dict):
        data = dict(data)
    elif isinstance(data, list):
        data = list(data)
    await asyncio.to_thread(_save_json_sync, path, data)


# Fire-and-forget tasks: keep a strong reference until they finish, otherwise
# asyncio's weak reference lets the garbage collector drop a running task.
_background_tasks: set[asyncio.Task] = set()


def _spawn_task(coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task


# ============================================================================
# RATE LIMIT HANDLER (Hardened bot)
# ============================================================================

async def rate_limited_call(func, *args, max_retries=3, **kwargs):
    for attempt in range(max_retries):
        try:
            return await func(*args, **kwargs)
        except discord.HTTPException as e:
            if e.status == 429 and e.retry_after:
                wait = e.retry_after * (2 ** attempt)
                print(f"⏳ Rate limited, waiting {wait:.1f}s (attempt {attempt+1}/{max_retries})")
                await asyncio.sleep(min(wait, 60))
            elif attempt == max_retries - 1:
                raise
            else:
                await asyncio.sleep(2 ** attempt)
    raise Exception(f"Failed after {max_retries} attempts")


# ============================================================================
# STARTUP DATA LOAD (Hardened bot)
# ============================================================================

config        = load_config()
levels_data   = _load_json_sync(LEVELS_FILE,       {})
tickets_data  = _load_json_sync(TICKETS_FILE,      {})
warnings_data = _load_json_sync(WARNINGS_FILE,     {})
message_logs  = _load_json_sync(MESSAGE_LOG_FILE,  {"messages": []})
mod_actions_data    = _load_json_sync(MOD_ACTIONS_FILE,    {"actions": []})
member_history_data = _load_json_sync(MEMBER_HISTORY_FILE, {})
config_audit_data   = _load_json_sync(CONFIG_AUDIT_FILE,   {"changes": []})
ticket_spam_state   = _load_json_sync(TICKET_SPAM_FILE, {
    "close_offenders": {}, "blocked_users": {}, "logs": []
})
for _state_key, _default in (("close_offenders", {}), ("blocked_users", {}), ("logs", [])):
    ticket_spam_state.setdefault(_state_key, _default)
mod_actions_data.setdefault("actions", [])
config_audit_data.setdefault("changes", [])
# Kept in RAM: no disk read per ticket event or profile view.
user_tickets_data = _load_json_sync(USER_TICKETS_FILE, {})

# XP ranking cache (rebuilt at most every RANK_CACHE_TTL seconds).
# "ranks" maps user id -> 1-based position so /profile is O(1) after the build.
RANK_CACHE_TTL = 30.0
_rank_cache: dict = {"data": [], "ranks": {}, "at": 0.0}


def invalidate_rank_cache() -> None:
    _rank_cache["at"] = 0.0


async def get_ranked_users() -> list[tuple[str, dict]]:
    """All users that have XP, sorted high to low. Cached in RAM."""
    now = datetime.now(timezone.utc).timestamp()
    if _rank_cache["data"] and now - _rank_cache["at"] < RANK_CACHE_TTL:
        return _rank_cache["data"]
    async with _levels_lock:
        ranked = sorted(
            [(uid, d) for uid, d in levels_data.items() if d.get("xp", 0) > 0],
            key=lambda x: x[1]["xp"],
            reverse=True,
        )
    _rank_cache["data"] = ranked
    _rank_cache["ranks"] = {uid: i for i, (uid, _) in enumerate(ranked, 1)}
    _rank_cache["at"] = now
    return ranked


# Small caches kept in RAM: leaderboard names and last ticket activity.
USER_NAME_CACHE_TTL = 300.0
USER_NAME_CACHE_MAX = 2000
_user_name_cache: dict[int, tuple[str, float]] = {}
_ticket_activity: dict[int, tuple[float, int]] = {}


async def _get_user_name(user_id: str) -> str | None:
    """Resolve a Discord user name, reusing it from RAM for 5 minutes."""
    key = int(user_id)
    now = datetime.now(timezone.utc).timestamp()
    user = bot.get_user(key)
    if user is not None:
        if key not in _user_name_cache and len(_user_name_cache) >= USER_NAME_CACHE_MAX:
            oldest = min(_user_name_cache, key=lambda cached_id: _user_name_cache[cached_id][1])
            _user_name_cache.pop(oldest, None)
        _user_name_cache[key] = (user.name, now)
        return user.name
    cached = _user_name_cache.get(key)
    if cached and now - cached[1] < USER_NAME_CACHE_TTL:
        return cached[0]
    _user_name_cache.pop(key, None)
    try:
        user = await bot.fetch_user(key)
    except Exception:
        return None
    if user is None:
        return None
    if len(_user_name_cache) >= USER_NAME_CACHE_MAX:
        oldest = min(_user_name_cache, key=lambda k: _user_name_cache[k][1])
        _user_name_cache.pop(oldest, None)
    _user_name_cache[key] = (user.name, now)
    return user.name


def _invalidate_user_name_cache(user_id: int) -> None:
    _user_name_cache.pop(user_id, None)


async def _get_or_fetch_user(user_id: int):
    """Return a user from RAM cache, and only ask Discord on a miss."""
    user = bot.get_user(user_id)
    if user is not None:
        return user
    try:
        return await bot.fetch_user(user_id)
    except Exception:
        return None


async def _get_or_fetch_channel(channel_id: int):
    """Return a channel or thread from RAM cache, and only ask Discord on a miss."""
    channel = bot.get_channel(channel_id)
    if channel is not None:
        return channel
    try:
        return await bot.fetch_channel(channel_id)
    except Exception:
        return None

# ============================================================================
# MESSAGE LOGGING (Hardened bot)
# ============================================================================

LOG_CHANNELS = [1451656811299209438, 1451656812175818940]
MAX_LOG_ENTRIES = 5000


async def _archive_old_logs(old_entries: list) -> None:
    if not old_entries:
        return
    archive_name = f"logs_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.json"
    archive_path = os.path.join(LOG_ARCHIVE_DIR, archive_name)
    await asyncio.to_thread(_save_json_sync, archive_path, {"messages": old_entries})
    print(f"📦 Archived {len(old_entries)} log entries to {archive_name}")


def _build_log_entry(msg: discord.Message) -> dict:
    return {
        "timestamp":        datetime.now(timezone.utc).isoformat(),
        "message_id":       msg.id,
        "channel_id":       msg.channel.id,
        "channel_name":     msg.channel.name,
        "author": {
            "id":           msg.author.id,
            "name":         msg.author.name,
            "display_name": msg.author.display_name,
            "global_name":  msg.author.global_name,
            "discriminator":msg.author.discriminator,
            "bot":          msg.author.bot,
            "system":       msg.author.system,
            "avatar_url":   str(msg.author.avatar.url) if msg.author.avatar else None,
            "created_at":   msg.author.created_at.isoformat() if msg.author.created_at else None,
        },
        "content":          msg.content,
        "clean_content":    msg.clean_content,
        "jump_url":         msg.jump_url,
        "created_at":       msg.created_at.isoformat(),
        "edited_at":        msg.edited_at.isoformat() if msg.edited_at else None,
        "mention_everyone": msg.mention_everyone,
        "mentions":         [{"id": m.id, "name": m.name} for m in msg.mentions],
        "mention_roles":    [{"id": r.id, "name": r.name} for r in msg.role_mentions],
        "attachments":      [{"id": a.id, "filename": a.filename, "url": a.url, "size": a.size} for a in msg.attachments],
        "embeds":           [{"title": e.title, "description": e.description, "type": e.type} for e in msg.embeds],
        "stickers":         [{"id": s.id, "name": s.name} for s in msg.stickers],
        "reactions":        [{"emoji": str(r.emoji), "count": r.count} for r in msg.reactions] if msg.reactions else [],
        "reference":        {"message_id": msg.reference.message_id, "channel_id": msg.reference.channel_id} if msg.reference else None,
        "flags":            msg.flags.value,
        "type":             str(msg.type),
        "webhook_id":       msg.webhook_id,
        "application_id":   msg.application_id,
        "activity":         msg.activity,
        "interaction":      {"id": msg.interaction.id, "type": str(msg.interaction.type)} if msg.interaction else None,
    }


_message_logs_dirty = False


async def flush_message_logs() -> None:
    """Write the in-RAM message log to disk once, when something changed."""
    global _message_logs_dirty
    if not _message_logs_dirty or _shutdown_flag:
        return
    async with _message_logs_lock:
        if not _message_logs_dirty:
            return
        snapshot = {"messages": list(message_logs["messages"])}
        _message_logs_dirty = False
    try:
        await save_json(MESSAGE_LOG_FILE, snapshot)
    except Exception:
        _message_logs_dirty = True
        raise


async def log_message_full(msg: discord.Message) -> None:
    global _message_logs_dirty
    if msg.channel.id not in LOG_CHANNELS or msg.author.bot:
        return
    async with _message_logs_lock:
        message_logs["messages"].append(_build_log_entry(msg))
        if len(message_logs["messages"]) > MAX_LOG_ENTRIES:
            excess = len(message_logs["messages"]) - MAX_LOG_ENTRIES
            old_entries = message_logs["messages"][:excess]
            message_logs["messages"] = message_logs["messages"][excess:]
            _spawn_task(_archive_old_logs(old_entries))
    # Do not write the whole file for every message; a loop flushes it.
    _message_logs_dirty = True

PROFANITY_CHANNELS = {
    1451656811299209438,
    1451656811299209439,
    1469667451531956275,
    1471577242998931668,
}

LEET_MAP = {
    '4': 'a', '@': 'a', '5': 's', '3': 'e', '1': 'i', '0': 'o', '2': 'z',
    '8': 'b', '6': 'g', '7': 't', '9': 'g'
}
_LEET_TABLE = str.maketrans(LEET_MAP)
_NON_WORD_RE = re.compile(r'[^a-z0-9\s]')

PROFANITY_FILE = os.path.join(DATA_DIR, "profanity.json")
ALLOWED_WORDS = {"fuck", "dumb", "shit", "ass"}


def normalize_text(text: str) -> str:
    # One translate pass and one compiled regex are faster than 11 replaces.
    text = text.lower().translate(_LEET_TABLE)
    return _NON_WORD_RE.sub('', text)

def load_profanity_data():
    if not os.path.exists(PROFANITY_FILE):
        print(f"⚠️ Profanity file {PROFANITY_FILE} not found – filter disabled.")
        return set(), []
    try:
        with open(PROFANITY_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except Exception as e:
        print(f"⚠️ Failed to load profanity file: {e} – filter disabled.")
        return set(), []
    single_words = set()
    phrases = []
    for entry in data:
        word = entry.get("word", "").strip()
        if not word:
            continue
        norm = normalize_text(word)
        if norm in ALLOWED_WORDS:
            continue
        if ' ' in norm:
            phrases.append(norm)
        else:
            single_words.add(norm)
    print(f"✅ Loaded {len(single_words)} single words and {len(phrases)} phrases from profanity file.")
    return single_words, phrases

BLOCKED_SINGLE = set()
BLOCKED_PHRASES = []

SWEAR_USERS_FILE = f"{DATA_DIR}/swear_users.json"
_swear_lock = asyncio.Lock()
swear_data = _load_json_sync(SWEAR_USERS_FILE, {})
_swear_dirty = False

# ============================================================================
# USER TICKET TRACKING (Hardened bot)
# ============================================================================

async def record_ticket_creation(
    user_id: int, user_name: str,
    channel_id: int, channel_name: str,
    purpose: str, category: str,
) -> None:
    uid      = str(user_id)
    tid      = str(channel_id)
    async with _user_tickets_lock:
        data     = user_tickets_data
        if uid not in data:
            data[uid] = {
                "user_id": user_id, "user_name": user_name,
                "tickets": {},
                "counts": {
                    "General Support": 0, "Partnership Request": 0,
                    "Report a User": 0, "Flight Training": 0,
                    "ATC Training": 0, "Ground Crew Training": 0, "total": 0,
                },
            }
        data[uid]["tickets"][tid] = {
            "channel_id": channel_id, "channel_name": channel_name,
            "purpose": purpose, "category": category,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "status": "open", "closed_at": None,
            "first_staff_reply_at": None,
            "closed_by_id": None, "closed_by_name": None,
            "close_reason": None,
        }
        data[uid]["counts"][purpose] = data[uid]["counts"].get(purpose, 0) + 1
        data[uid]["counts"]["total"] += 1
        data[uid]["user_name"] = user_name
        await save_json(USER_TICKETS_FILE, data)
        print(f"📊 Ticket recorded for {user_name}: {purpose} (total={data[uid]['counts']['total']})")


async def record_ticket_closure(
    channel_id: int, status: str,
    closed_by_id: int | None = None, closed_by_name: str | None = None,
    reason: str | None = None,
) -> None:
    tid  = str(channel_id)
    async with _user_tickets_lock:
        data = user_tickets_data
        for uid, udata in data.items():
            if tid in udata["tickets"]:
                record = udata["tickets"][tid]
                record["status"]    = status
                record["closed_at"] = datetime.now(timezone.utc).isoformat()
                record["closed_by_id"]   = closed_by_id
                record["closed_by_name"] = closed_by_name
                record["close_reason"]   = reason or status
                await save_json(USER_TICKETS_FILE, data)
                print(f"📊 Ticket closure recorded: channel={channel_id} status={status}")
                break


# ============================================================================
# XP (Hardened bot)
# ============================================================================

_levels_dirty = False
_tickets_dirty = False


def _mark_levels_dirty() -> None:
    global _levels_dirty
    _levels_dirty = True


async def flush_levels() -> None:
    """Write the in-RAM level data once per flush cycle instead of per message."""
    global _levels_dirty
    if not _levels_dirty or _shutdown_flag:
        return
    async with _levels_lock:
        if not _levels_dirty:
            return
        snapshot = {uid: dict(d) for uid, d in levels_data.items()}
        _levels_dirty = False
    try:
        await save_json(LEVELS_FILE, snapshot)
    except Exception:
        _levels_dirty = True
        raise


def _mark_tickets_dirty() -> None:
    global _tickets_dirty
    _tickets_dirty = True


async def flush_tickets() -> None:
    global _tickets_dirty
    if not _tickets_dirty or _shutdown_flag:
        return
    async with _tickets_lock:
        if not _tickets_dirty:
            return
        snapshot = {channel_id: dict(ticket) for channel_id, ticket in tickets_data.items()}
        _tickets_dirty = False
    try:
        await save_json(TICKETS_FILE, snapshot)
    except Exception:
        _tickets_dirty = True
        raise


async def log_swear_event(user_id: int, username: str, channel_id: int, channel_name: str, word: str) -> None:
    global _swear_dirty
    async with _swear_lock:
        uid = str(user_id)
        now = datetime.now(timezone.utc).isoformat()
        if uid not in swear_data:
            swear_data[uid] = {
                "user_id": user_id,
                "username": username,
                "total_count": 0,
                "events": []
            }
        swear_data[uid]["username"] = username
        swear_data[uid]["total_count"] += 1
        swear_data[uid]["events"].append({
            "timestamp": now,
            "channel_id": channel_id,
            "channel_name": channel_name,
            "word": word
        })
        if len(swear_data[uid]["events"]) > 1000:
            swear_data[uid]["events"] = swear_data[uid]["events"][-1000:]
        _swear_dirty = True


async def flush_swear_data() -> None:
    global _swear_dirty
    if not _swear_dirty or _shutdown_flag:
        return
    async with _swear_lock:
        if not _swear_dirty:
            return
        snapshot = {
            uid: {**entry, "events": list(entry["events"])}
            for uid, entry in swear_data.items()
        }
        _swear_dirty = False
    try:
        await save_json(SWEAR_USERS_FILE, snapshot)
    except Exception:
        _swear_dirty = True
        raise


def calculate_xp_for_level(level: int) -> int:
    return level * 750 + (level - 1) * 500


def total_xp_for_level(level: int) -> int:
    """Total XP needed to reach a level. Same as summing from 1 to level."""
    if level <= 0:
        return 0
    return 625 * level * level + 125 * level


def get_level_from_xp(xp: int) -> int:
    """Closed form: level n needs a total of 625*n^2 + 125*n XP.
    Same result as the old subtraction loop, without the loop."""
    if xp <= 0:
        return 0
    level = int((-125 + math.sqrt(15625 + 2500 * xp)) / 1250)
    while level > 0 and 625 * level * level + 125 * level > xp:
        level -= 1
    while 625 * (level + 1) * (level + 1) + 125 * (level + 1) <= xp:
        level += 1
    return level


def get_user_data(user_id: int) -> dict:
    uid = str(user_id)
    if uid not in levels_data:
        levels_data[uid] = {"xp": 0, "level": 0, "last_message": 0}
    return levels_data[uid]

# ============================================================================
# Trainer stats & logs files
# ============================================================================
TRAINER_STATS_FILE = f"{DATA_DIR}/trainer_stats.json"
trainer_stats_data = _load_json_sync(TRAINER_STATS_FILE, {})
_trainer_stats_lock = asyncio.Lock()

TRAINER_LOGS_COUNT_FILE = f"{DATA_DIR}/trainer_logs_count.json"
_trainer_logs_count_lock = asyncio.Lock()
trainer_logs_count = _load_json_sync(TRAINER_LOGS_COUNT_FILE, {})

TRAINING_LOGS_FILE = f"{DATA_DIR}/training_logs.json"
training_logs_data = _load_json_sync(TRAINING_LOGS_FILE, {})
_training_logs_lock = asyncio.Lock()

# Beta training logs (forum posts with topic tracking)
TRAINING_LOG_BETA_FILE = f"{DATA_DIR}/training_log_beta.json"
training_log_beta = _load_json_sync(TRAINING_LOG_BETA_FILE, {})
if not isinstance(training_log_beta, dict):
    training_log_beta = {}
training_log_beta.setdefault("counter", 0)
training_log_beta.setdefault("logs", {})
training_log_beta.setdefault("trainee_topics", {})
_beta_logs_lock = asyncio.Lock()

# ============================================================================
# BOT SETUP & IN-MEMORY STATE (Hardened bot)
# ============================================================================

persistent_views_added = False
intents = discord.Intents.all()
UNRESTRICTED_COMMAND_ROLE_ID = 1451656810414211203


def _has_unrestricted_command_role(member) -> bool:
    return any(role.id == UNRESTRICTED_COMMAND_ROLE_ID for role in getattr(member, "roles", []))


class UnrestrictedRoleCommand(app_commands.Command):
    async def _check_can_run(self, interaction: discord.Interaction) -> bool:
        if _has_unrestricted_command_role(interaction.user):
            return True
        return await super()._check_can_run(interaction)


class UnrestrictedRoleCommandTree(app_commands.CommandTree):
    def command(self, **kwargs):
        def decorator(callback):
            if not inspect.iscoroutinefunction(callback):
                raise TypeError("command function must be a coroutine function")

            name = kwargs.get("name", callback.__name__)
            description = kwargs.get("description", callback.__doc__ or "…")
            command = UnrestrictedRoleCommand(
                name=name,
                description=description,
                callback=callback,
                nsfw=kwargs.get("nsfw", False),
                parent=None,
                auto_locale_strings=kwargs.get("auto_locale_strings", True),
                extras=kwargs.get("extras", discord.utils.MISSING),
            )
            self.add_command(
                command,
                guild=kwargs.get("guild", discord.utils.MISSING),
                guilds=kwargs.get("guilds", discord.utils.MISSING),
            )
            return command

        return decorator


bot = commands.Bot(command_prefix="!", intents=intents, tree_cls=UnrestrictedRoleCommandTree)
force_close_presses: dict[int, list[tuple[int, float]]] = {}
_FORCE_CLOSE_CHANNEL_CAP = 50

training_reminder_tasks: dict[int, asyncio.Task] = {}
training_welcome_tasks: dict[int, asyncio.Task] = {}

TRAINING_WELCOME_MESSAGE = (
    "🎓 Hello! Welcome to the training program.\n\n"
    "To help the team arrange your training, please answer the following questions:\n"
    "1. What times and dates work best for you?\n"
    "2. What else would you like to learn, if you did not include everything in your initial ticket?\n"
    "3. What Phraseology standard do you use (CAA, FAA, ICAO)?\n\n"
    "Thank you, and we look forward to getting you started!\n"
)

IDLE_ROLE_ID = 1451656810451828844
idle_tickets: dict[int, dict] = {}
TOR_FORUM_ID = 1473456535018672305
TOR_APPLY_ROLE_IDS = {
    1467889141013413970,
    1483908665642848267,
    1451656810523000856,
    1451656810523000855,
    1469727391222857838,
    1451656810451828845,
    1452427144062828625,
    1470066847721324564,
    1470067653220634635,
}
TOR_REJECT_ROLE_IDS = {1467889141013413970, 1451656810523000856}
TOR_VIEW_ROLE_ID = 1513280292692037802
TOR_OVERRIDE_ROLE_ID = UNRESTRICTED_COMMAND_ROLE_ID
_tor_lock = asyncio.Lock()
_TOR_NICK_PREFIX = "[LOA]"

# ============================================================================
# GRACEFUL SHUTDOWN HANDLER (Hardened bot)
# ============================================================================

async def shutdown_handler():
    global _shutdown_flag
    print("\n🛑 Shutting down gracefully...")
    for task in list(training_reminder_tasks.values()):
        task.cancel()
    for task in list(training_welcome_tasks.values()):
        task.cancel()
    for idle_data in list(idle_tickets.values()):
        task = idle_data.get("task")
        if task:
            task.cancel()
    for task in list(_background_tasks):
        task.cancel()
    for loop_task in (_cleanup_task, auto_archive_server, periodic_inactive_check,
                      flight_cache_cleanup, _flush_task, tor_end_check):
        try:
            if loop_task.is_running():
                loop_task.cancel()
        except Exception:
            pass
    await asyncio.sleep(1)

    # Order is deliberate: set _shutdown_flag first so no new async save starts,
    # then write each file straight to disk because save_json() is now a no-op.
    snapshots = (
        (LEVELS_FILE,            levels_data),
        (TICKETS_FILE,           tickets_data),
        (WARNINGS_FILE,          warnings_data),
        (IDLE_STATE_FILE,        idle_state),
        (TOR_REQUESTS_FILE,      tor_requests),
        (CONFIG_FILE,            config),
        (TRAINER_STATS_FILE,     trainer_stats_data),
        (TRAINER_LOGS_COUNT_FILE, trainer_logs_count),
        (TRAINING_LOGS_FILE,     training_logs_data),
        (TRAINING_LOG_BETA_FILE, training_log_beta),
        (USER_TICKETS_FILE,      user_tickets_data),
        (MESSAGE_LOG_FILE,       message_logs),
        (SHOP_DATA_FILE,         shop_data),
        (SHOP_ITEMS_FILE,        shop_items_data),
        (SWEAR_USERS_FILE,       swear_data),
        (MOD_ACTIONS_FILE,       mod_actions_data),
        (MEMBER_HISTORY_FILE,    member_history_data),
        (CONFIG_AUDIT_FILE,      config_audit_data),
        (TICKET_SPAM_FILE,       ticket_spam_state),
    )
    try:
        await flush_archive_logs()
    except Exception as e:
        print(f"⚠️ Failed to flush server archive: {e}")
    try:
        await close_http_session()
    except Exception as e:
        print(f"⚠️ Failed to close HTTP session: {e}")
    _shutdown_flag = True
    for path, data in snapshots:
        try:
            await asyncio.to_thread(_save_json_sync, path, data)
        except Exception as e:
            print(f"⚠️ Failed to save {path}: {e}")
    print("✅ All data saved. Goodbye!")
    await bot.close()
    sys.exit(0)


_shutdown_task: asyncio.Task | None = None


def signal_handler(sig, frame):
    global _shutdown_task
    # Keep a strong reference so the task cannot be dropped before it saves data.
    if _shutdown_task is None or _shutdown_task.done():
        _shutdown_task = asyncio.create_task(shutdown_handler())


signal.signal(signal.SIGINT, signal_handler)
signal.signal(signal.SIGTERM, signal_handler)


# ============================================================================
# BACKGROUND MAINTENANCE TASK (Hardened bot)
# ============================================================================

@tasks.loop(minutes=5)
async def _cleanup_task():
    if _shutdown_flag:
        return
    try:
        now     = datetime.now(timezone.utc).timestamp()
        to_del  = []
        for ch_id, presses in force_close_presses.items():
            fresh = [(uid, ts) for uid, ts in presses if now - ts < 60]
            if fresh:
                force_close_presses[ch_id] = fresh
            else:
                to_del.append(ch_id)
        for ch_id in to_del:
            force_close_presses.pop(ch_id, None)
        stale = [cid for cid, (ts, _) in _ticket_activity.items() if now - ts > 7 * 86400]
        for cid in stale:
            _ticket_activity.pop(cid, None)
        expired_names = [
            uid for uid, (_, ts) in _user_name_cache.items()
            if now - ts >= USER_NAME_CACHE_TTL
        ]
        for uid in expired_names:
            _user_name_cache.pop(uid, None)
        stale_open_users = [
            uid for uid, times in _ticket_open_history.items()
            if not any(now - ts < TICKET_OPEN_WINDOW for ts in times)
        ]
        for uid in stale_open_users:
            _ticket_open_history.pop(uid, None)
        stale_close_users = [
            uid for uid, times in _ticket_close_history.items()
            if not any(now - ts < TICKET_CLOSE_WINDOW for ts in times)
        ]
        for uid in stale_close_users:
            _ticket_close_history.pop(uid, None)
    except Exception as e:
        print(f"⚠️ Cleanup task error: {e}")


@_cleanup_task.before_loop
async def _before_cleanup():
    await bot.wait_until_ready()


@tasks.loop(seconds=10)
async def _flush_task():
    """Keep hot data in RAM and write it to disk in batches."""
    if _shutdown_flag:
        return
    try:
        await flush_message_logs()
        await flush_levels()
        await flush_tickets()
        await flush_swear_data()
        await flush_archive_logs()
    except Exception as e:
        print(f"⚠️ Flush task error: {e}")


@_flush_task.before_loop
async def _before_flush():
    await bot.wait_until_ready()


# ============================================================================
# TRANSCRIPT HELPERS (Hardened bot)
# ============================================================================

def _get_transcript_category(channel_name: str, ticket_purpose: str | None) -> str:
    combined = f"{channel_name} {ticket_purpose or ''}".lower()
    if "atc"    in combined: return "atc"
    if "ground" in combined: return "ground_crew"
    if "flight" in combined or "pilot" in combined: return "pilot"
    return "other"


async def build_transcript_file(channel: discord.TextChannel) -> str:
    async with _tickets_lock:
        ticket   = tickets_data.get(str(channel.id))
    purpose  = ticket.get("purpose") if ticket else None
    cat_key  = _get_transcript_category(channel.name, purpose)
    local_dir = TRANSCRIPT_DIRS[cat_key]

    date_str       = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M-%S")
    local_path     = os.path.join(local_dir, f"{channel.name}_{date_str}.txt")
    temp_path      = f"{DATA_DIR}/transcript_{channel.id}.txt"
    header         = (f"Transcript for #{channel.name}\n"
                      f"Generated at {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')} UTC\n"
                      f"{'='*50}\n\n")

    def _write(lines: list[str]):
        for path in (local_path, temp_path):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(header)
                fh.write("\n".join(lines))

    lines: list[str] = []
    msg_count = 0
    async for msg in channel.history(limit=None, oldest_first=True):
        ts = msg.created_at.strftime("%Y-%m-%d %H:%M:%S")
        lines.append(f"[{ts}] {msg.author.name}: {msg.content}")
        for emb in msg.embeds:
            if emb.title:       lines.append(f"  [Embed Title: {emb.title}]")
            if emb.description: lines.append(f"  [Embed: {emb.description}]")
            for field in emb.fields:
                lines.append(f"  [{field.name}: {field.value}]")
        for att in msg.attachments:
            lines.append(f"  [Attachment: {att.url}]")
        lines.append("")
        msg_count += 1
        if msg_count % 100 == 0:
            await asyncio.sleep(0)

    await asyncio.to_thread(_write, lines)
    print(f"📁 Transcript saved: {local_path}")
    return temp_path


async def send_ticket_log(channel: discord.TextChannel, feedback: str, transcript_path: str) -> None:
    log_channel = channel.guild.get_channel(config.get("ticket_log_channel") or 0)
    if not log_channel:
        return
    async with _tickets_lock:
        ticket = tickets_data.get(str(channel.id))
    if not ticket:
        print(f"⚠️ No ticket data for #{channel.name}; transcript log skipped.")
        return
    try:
        user = await channel.guild.fetch_member(ticket["user_id"])
    except Exception:
        user = None

    embed = discord.Embed(
        title=f"🔒 Ticket Closed — #{channel.name}",
        color=discord.Color.red(), timestamp=datetime.now(timezone.utc),
    )
    embed.add_field(name="User",     value=user.mention if user else f"ID: {ticket.get('user_id','?')}", inline=True)
    embed.add_field(name="Purpose",  value=ticket.get("purpose", "Unknown"), inline=True)
    embed.add_field(name="Feedback", value=feedback[:1024], inline=False)
    await rate_limited_call(log_channel.send, embed=embed, file=discord.File(transcript_path))


# ============================================================================
# PERMISSION HELPERS (Hardened bot)
# ============================================================================

def _is_staff(interaction: discord.Interaction) -> bool:
    if _has_unrestricted_command_role(interaction.user) or interaction.user.guild_permissions.administrator:
        return True
    sid = config.get("ticket_staff_role")
    return bool(sid and any(r.id == int(sid) for r in interaction.user.roles))


def _is_moderator(interaction: discord.Interaction) -> bool:
    if _has_unrestricted_command_role(interaction.user) or interaction.user.guild_permissions.administrator:
        return True
    mid = config.get("mod_role")
    return bool(mid and any(r.id == int(mid) for r in interaction.user.roles))


def _member_is_moderator(member: discord.Member) -> bool:
    if _has_unrestricted_command_role(member):
        return True
    if member.guild_permissions.administrator:
        return True
    mid = config.get("mod_role")
    return bool(mid and any(r.id == int(mid) for r in member.roles))


def _member_is_staff(member: discord.Member) -> bool:
    if _has_unrestricted_command_role(member):
        return True
    if getattr(member.guild_permissions, "administrator", False):
        return True
    sid = config.get("ticket_staff_role")
    return bool(sid and any(r.id == int(sid) for r in getattr(member, "roles", [])))


def _can_view_mod_history(member) -> bool:
    return any(r.id == MOD_HISTORY_ROLE_ID for r in getattr(member, "roles", []))


# ============================================================================
# MODERATION RECORDS (kick/ban/unban/timeout)
# ============================================================================

async def log_mod_action(action, moderator, target, reason="", details=None, guild=None):
    """Save one moderation action to mod_actions.json."""
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "action": str(action).lower(),
        "moderator_id": getattr(moderator, "id", None),
        "moderator_name": str(moderator) if moderator is not None else "Bot",
        "target_id": getattr(target, "id", None),
        "target_name": str(target) if target is not None else "Unknown",
        "reason": reason or "",
        "details": dict(details or {}),
        "guild_id": getattr(guild or getattr(target, "guild", None), "id", None),
    }
    async with _mod_actions_lock:
        mod_actions_data["actions"].append(entry)
        if len(mod_actions_data["actions"]) > MOD_ACTIONS_CAP:
            mod_actions_data["actions"] = mod_actions_data["actions"][-MOD_ACTIONS_CAP:]
        await save_json(MOD_ACTIONS_FILE, mod_actions_data)


async def log_config_change(actor, command_name: str, changes: list[str], guild=None) -> None:
    """Save who changed bot config, from which command, and what changed."""
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "actor_id": getattr(actor, "id", None),
        "actor_name": str(actor) if actor is not None else "Unknown",
        "command": command_name,
        "changes": list(changes or []),
        "guild_id": getattr(guild, "id", None),
    }
    async with _config_audit_lock:
        config_audit_data["changes"].append(entry)
        if len(config_audit_data["changes"]) > CONFIG_AUDIT_CAP:
            config_audit_data["changes"] = config_audit_data["changes"][-CONFIG_AUDIT_CAP:]
        await save_json(CONFIG_AUDIT_FILE, config_audit_data)


# ============================================================================
# MEMBER HISTORY (joins, leaves, risk flags, role changes)
# ============================================================================

_invite_uses_cache: dict[str, int] = {}


def _join_risk_flags(member) -> list[str]:
    """Risk flags for a new member: new account, no avatar, suspicious name."""
    flags = []
    created = getattr(member, "created_at", None)
    if created is not None:
        try:
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            if (datetime.now(timezone.utc) - created).total_seconds() < 7 * 86400:
                flags.append("new_account")
        except Exception:
            pass
    if getattr(member, "avatar", None) is None:
        flags.append("no_avatar")
    name = (getattr(member, "name", "") or "").lower()
    words = ("discord", "nitro", "free", "giveaway", "promo", "hype",
             "admin", "moderator", "staff")
    if any(word in name for word in words) or re.search(r"\d{4,}", name):
        flags.append("suspicious_name")
    return flags


async def _fetch_invite_uses(guild) -> dict[str, int]:
    uses: dict[str, int] = {}
    if guild is None or not hasattr(guild, "invites"):
        return uses
    try:
        for invite in await guild.invites():
            if getattr(invite, "code", None):
                uses[invite.code] = int(getattr(invite, "uses", 0) or 0)
    except Exception:
        return {}
    return uses


async def _detect_join_invite(guild, member) -> str | None:
    """Find which invite code was used, by comparing cached use counts."""
    current = await _fetch_invite_uses(guild)
    if not current:
        return None
    used = None
    for code, count in current.items():
        if count > _invite_uses_cache.get(code, 0):
            used = code
            break
    _invite_uses_cache.clear()
    _invite_uses_cache.update(current)
    return used


def _member_history_entry(member) -> dict:
    uid = str(member.id)
    entry = member_history_data.get(uid)
    if not isinstance(entry, dict):
        entry = {}
        member_history_data[uid] = entry
    entry["user_id"] = member.id
    entry["name"] = getattr(member, "name", str(member))
    for key in ("joins", "leaves", "role_changes"):
        if not isinstance(entry.get(key), list):
            entry[key] = []
    return entry


async def record_member_join(member, invite_code=None, risk_flags=None) -> None:
    async with _member_history_lock:
        entry = _member_history_entry(member)
        account_age_days = None
        created = getattr(member, "created_at", None)
        if created is not None:
            try:
                if created.tzinfo is None:
                    created = created.replace(tzinfo=timezone.utc)
                account_age_days = round(
                    (datetime.now(timezone.utc) - created).total_seconds() / 86400, 2
                )
            except Exception:
                pass
        entry["joins"].append({
            "at": datetime.now(timezone.utc).isoformat(),
            "invite": invite_code,
            "account_age_days": account_age_days,
            "risk_flags": list(risk_flags or []),
        })
        entry["joins"] = entry["joins"][-MEMBER_HISTORY_CAP:]
        await save_json(MEMBER_HISTORY_FILE, member_history_data)


async def record_member_leave(member, kicked: bool = False) -> None:
    async with _member_history_lock:
        entry = _member_history_entry(member)
        entry["leaves"].append({
            "at": datetime.now(timezone.utc).isoformat(),
            "kicked": bool(kicked),
        })
        entry["leaves"] = entry["leaves"][-MEMBER_HISTORY_CAP:]
        await save_json(MEMBER_HISTORY_FILE, member_history_data)


async def _was_member_kicked(guild, member) -> bool:
    if guild is None or not hasattr(guild, "audit_logs"):
        return False
    try:
        async for entry in guild.audit_logs(limit=5, action=discord.AuditLogAction.kick):
            target = getattr(entry, "target", None)
            if getattr(target, "id", None) != member.id:
                continue
            created = getattr(entry, "created_at", None)
            if created is None:
                return True
            if (datetime.now(timezone.utc) - created).total_seconds() < 30:
                return True
    except Exception:
        pass
    return False


async def _find_role_change_actor(guild, member) -> dict | None:
    if guild is None or not hasattr(guild, "audit_logs"):
        return None
    try:
        async for entry in guild.audit_logs(limit=5, action=discord.AuditLogAction.member_role_update):
            target = getattr(entry, "target", None)
            if getattr(target, "id", None) != member.id:
                continue
            user = getattr(entry, "user", None)
            if user is not None:
                return {"id": user.id, "name": str(user)}
            return None
    except Exception:
        pass
    return None


async def record_role_changes(member, added: list[str], removed: list[str], actor: dict | None = None) -> None:
    if not added and not removed:
        return
    async with _member_history_lock:
        entry = _member_history_entry(member)
        entry["role_changes"].append({
            "at": datetime.now(timezone.utc).isoformat(),
            "added": list(added),
            "removed": list(removed),
            "actor_id": (actor or {}).get("id"),
            "actor_name": (actor or {}).get("name"),
        })
        entry["role_changes"] = entry["role_changes"][-MEMBER_HISTORY_CAP:]
        await save_json(MEMBER_HISTORY_FILE, member_history_data)


async def _mark_first_staff_reply(message) -> None:
    """Record when staff first answers in a ticket channel."""
    if getattr(getattr(message, "author", None), "bot", False):
        return
    channel_name = getattr(message.channel, "name", "") or ""
    if not channel_name.startswith(("ticket-", "training-")):
        return
    if not _member_is_staff(message.author):
        return
    ts = datetime.now(timezone.utc).isoformat()
    channel_id = getattr(message.channel, "id", None)
    marked = False
    async with _tickets_lock:
        ticket = tickets_data.get(str(channel_id))
        if ticket and ticket.get("status") == "open" and not ticket.get("first_staff_reply_at"):
            ticket["first_staff_reply_at"] = ts
            marked = True
            await save_json(TICKETS_FILE, tickets_data)
    if not marked:
        return
    async with _user_tickets_lock:
        for udata in user_tickets_data.values():
            record = udata.get("tickets", {}).get(str(channel_id))
            if record is not None and not record.get("first_staff_reply_at"):
                record["first_staff_reply_at"] = ts
                await save_json(USER_TICKETS_FILE, user_tickets_data)
                break


# ============================================================================
# TICKET SPAM (opening limit and closing block)
# ============================================================================

_ticket_open_history: dict[int, list[float]] = {}
_ticket_close_history: dict[int, list[float]] = {}
_TICKET_HISTORY_USER_CAP = 5000


def check_ticket_open_limit(user_id: int) -> str | None:
    now = datetime.now(timezone.utc).timestamp()
    opens = [ts for ts in _ticket_open_history.get(user_id, []) if now - ts < TICKET_OPEN_WINDOW]
    if opens:
        _ticket_open_history[user_id] = opens
    else:
        _ticket_open_history.pop(user_id, None)
    if len(opens) >= TICKET_OPEN_LIMIT:
        return f"❌ You opened too many tickets. Try again in {TICKET_OPEN_WINDOW // 60} minutes."
    active = sum(
        1 for td in tickets_data.values()
        if td.get("user_id") == user_id and td.get("status") == "open"
    )
    if active >= TICKET_OPEN_MAX_OPEN:
        return "❌ You already have open tickets. Wait for them to close first."
    return None


def record_ticket_open(user_id: int) -> None:
    if user_id not in _ticket_open_history and len(_ticket_open_history) >= _TICKET_HISTORY_USER_CAP:
        _ticket_open_history.pop(next(iter(_ticket_open_history)), None)
    _ticket_open_history.setdefault(user_id, []).append(datetime.now(timezone.utc).timestamp())


def is_user_blocked(user_id: int) -> bool:
    return str(user_id) in ticket_spam_state.get("blocked_users", {})


async def _blocked_user_check(interaction: discord.Interaction) -> bool:
    if is_user_blocked(interaction.user.id):
        try:
            if not interaction.response.is_done():
                await interaction.response.send_message("*member blocked*", ephemeral=True)
        except Exception:
            pass
        return False
    return True


async def _send_ticket_spam_flag(guild, user, title: str, description: str) -> None:
    channel = bot.get_channel(TICKET_SPAM_FLAG_CHANNEL_ID)
    if channel is None:
        try:
            channel = await bot.fetch_channel(TICKET_SPAM_FLAG_CHANNEL_ID)
        except Exception:
            return
    lines = [
        f"<@{TICKET_SPAM_PING_USER_ID}> 🚩 **{title}**",
        description,
        f"User: {user.mention} ({user.id})",
    ]
    if guild is not None:
        lines.append(f"Server: {getattr(guild, 'name', 'Unknown')}")
    try:
        await channel.send("\n".join(lines))
    except Exception as e:
        print(f"⚠️ Failed to send ticket spam flag: {e}")


def _append_spam_log(state: dict, entry: dict) -> None:
    logs = state.setdefault("logs", [])
    logs.append(entry)
    if len(logs) > TICKET_SPAM_LOG_CAP:
        state["logs"] = logs[-TICKET_SPAM_LOG_CAP:]


async def _block_ticket_spammer(interaction: discord.Interaction, state: dict) -> None:
    user = interaction.user
    uid = user.id
    key = str(uid)
    now_iso = datetime.now(timezone.utc).isoformat()
    state.setdefault("blocked_users", {})[key] = {
        "blocked_at": now_iso, "user_id": uid, "user_name": str(user),
        "reason": "Closed a ticket after the ticket-close spam cooldown",
    }
    _append_spam_log(state, {
        "timestamp": now_iso, "case": "member_blocked",
        "user_id": uid, "user_name": str(user),
        "channel_id": getattr(interaction.channel, "id", None),
        "channel_name": getattr(interaction.channel, "name", None),
    })
    async with _ticket_spam_lock:
        await save_json(TICKET_SPAM_FILE, state)
    try:
        await rate_limited_call(
            user.timeout, timedelta(seconds=TICKET_BLOCK_TIMEOUT),
            reason="Ticket close spam after cooldown",
        )
    except Exception as e:
        print(f"⚠️ Failed to timeout blocked user {uid}: {e}")
    await log_mod_action(
        "blocked", None, user,
        reason="Closed a ticket after the ticket-close spam cooldown",
        details={"ticket_spam": True, "timeout_seconds": TICKET_BLOCK_TIMEOUT},
        guild=interaction.guild,
    )
    await _send_ticket_spam_flag(
        interaction.guild, user,
        "🚫 Member blocked — ticket close spam",
        f"{user.mention} closed tickets again after the 1 hour cooldown. "
        f"Bot commands are blocked and the member is timed out.",
    )


async def check_ticket_close_allowed(interaction: discord.Interaction) -> bool:
    """Apply the ticket close spam rules. Return False when this close must stop."""
    user = interaction.user
    uid = user.id
    key = str(uid)
    state = ticket_spam_state
    if key in state.get("blocked_users", {}):
        await interaction.response.send_message("*member blocked*", ephemeral=True)
        return False
    now = datetime.now(timezone.utc).timestamp()
    offender = state.get("close_offenders", {}).get(key)
    if offender:
        cooldown_until = float(offender.get("cooldown_until", 0))
        if now < cooldown_until:
            minutes = max(1, int(math.ceil((cooldown_until - now) / 60)))
            await interaction.response.send_message(
                f"❌ You cannot close tickets for {minutes} more minute(s).", ephemeral=True
            )
            return False
        await _block_ticket_spammer(interaction, state)
        await interaction.response.send_message("*member blocked*", ephemeral=True)
        return False

    times = [ts for ts in _ticket_close_history.get(uid, []) if now - ts < TICKET_CLOSE_WINDOW]
    times.append(now)
    if uid not in _ticket_close_history and len(_ticket_close_history) >= _TICKET_HISTORY_USER_CAP:
        _ticket_close_history.pop(next(iter(_ticket_close_history)), None)
    _ticket_close_history[uid] = times
    if len(times) < TICKET_CLOSE_LIMIT:
        return True

    state.setdefault("close_offenders", {})[key] = {
        "flagged_at": datetime.now(timezone.utc).isoformat(),
        "cooldown_until": now + TICKET_CLOSE_COOLDOWN,
        "user_id": uid, "user_name": str(user),
        "closes_in_window": len(times),
    }
    _append_spam_log(state, {
        "timestamp": datetime.now(timezone.utc).isoformat(), "case": "closing_blocked",
        "user_id": uid, "user_name": str(user),
        "channel_id": getattr(interaction.channel, "id", None),
        "channel_name": getattr(interaction.channel, "name", None),
        "closes_in_window": len(times),
        "window_seconds": TICKET_CLOSE_WINDOW,
        "cooldown_seconds": TICKET_CLOSE_COOLDOWN,
    })
    async with _ticket_spam_lock:
        await save_json(TICKET_SPAM_FILE, state)
    await _send_ticket_spam_flag(
        interaction.guild, user,
        "⚠️ Ticket close spam — closing blocked",
        f"{user.mention} closed {len(times)} tickets within {TICKET_CLOSE_WINDOW} seconds. "
        f"Ticket closing is blocked for {TICKET_CLOSE_COOLDOWN // 60} minutes.",
    )
    await interaction.response.send_message(
        f"❌ You closed too many tickets. You cannot close tickets for "
        f"{TICKET_CLOSE_COOLDOWN // 60} minutes.", ephemeral=True
    )
    return False


bot.tree.interaction_check = _blocked_user_check


# ============================================================================
# TRAINING & EXAM CATEGORY HELPERS
# ============================================================================

async def _get_training_category(guild: discord.Guild, purpose: str) -> discord.CategoryChannel:
    pl = purpose.lower()
    if "atc"    in pl: cfg_key, name_key = "atc_training_category",         "atc_training_category_name"
    elif "ground" in pl: cfg_key, name_key = "ground_crew_training_category", "ground_crew_training_category_name"
    elif "flight" in pl or "pilot" in pl:
        cfg_key, name_key = "flight_training_category", "flight_training_category_name"
    else:
        cfg_key, name_key = "application_category", None

    cid = config.get(cfg_key)
    if cid:
        cat = guild.get_channel(int(cid))
        if cat and isinstance(cat, discord.CategoryChannel):
            return cat

    cat_name = config.get(name_key, "Training") if name_key else "Training"
    cat      = await rate_limited_call(guild.create_category, cat_name)
    config[cfg_key] = cat.id
    await asyncio.to_thread(_save_json_sync, CONFIG_FILE, config)
    return cat


async def _get_exam_category(guild: discord.Guild, purpose: str) -> discord.CategoryChannel:
    pl = purpose.lower()
    if "atc" in pl:
        cfg_key = "atc_exam_category"
        default_name = "ATC Exam"
    elif "ground" in pl:
        cfg_key = "ground_crew_exam_category"
        default_name = "Ground Crew Exam"
    elif "flight" in pl or "pilot" in pl:
        cfg_key = "flight_exam_category"
        default_name = "Flight Exam"
    else:
        cfg_key = None
        default_name = "Exam"

    if cfg_key:
        cid = config.get(cfg_key)
        if cid:
            cat = guild.get_channel(int(cid))
            if cat and isinstance(cat, discord.CategoryChannel):
                return cat

    cat = await rate_limited_call(guild.create_category, default_name)
    if cfg_key:
        config[cfg_key] = cat.id
        await asyncio.to_thread(_save_json_sync, CONFIG_FILE, config)
    return cat


async def _get_waiting_room_category(guild: discord.Guild) -> discord.CategoryChannel:
    cid = config.get("waiting_room_category")
    if cid:
        cat = guild.get_channel(int(cid))
        if cat and isinstance(cat, discord.CategoryChannel):
            return cat
    cat = await rate_limited_call(guild.create_category, "Waiting Room")
    config["waiting_room_category"] = cat.id
    await asyncio.to_thread(_save_json_sync, CONFIG_FILE, config)
    return cat


# ============================================================================
# IDLE AUTO-CLOSE (Hardened bot)
# ============================================================================

def _idle_duration_text(hours: int) -> str:
    return f"{hours} hour{'s' if hours != 1 else ''}"


async def idle_auto_close(
    channel: discord.TextChannel,
    staff_member: discord.Member,
    creator,
    wait_seconds: float = 86_400,
    duration_hours: int = 24,
) -> None:
    try:
        if wait_seconds > 0:
            await asyncio.sleep(wait_seconds)
    except asyncio.CancelledError:
        return

    if channel.id not in idle_tickets:
        return
    idle_tickets.pop(channel.id, None)
    async with _idle_state_lock:
        idle_state.pop(str(channel.id), None)
        _spawn_task(save_json(IDLE_STATE_FILE, idle_state))

    async with _tickets_lock:
        ticket = tickets_data.get(str(channel.id))
    if not ticket or ticket.get("status") != "open":
        return

    embed = discord.Embed(
        title="🔒 Training Ticket Auto-Closed (Idle)",
        description=(
            f"{creator.mention if creator else 'The ticket creator'} did not reply within "
            f"{_idle_duration_text(duration_hours)}.\n"
            "This ticket has been automatically closed."
        ),
        color=discord.Color.red(), timestamp=datetime.now(timezone.utc),
    )
    embed.set_footer(text=f"Originally marked idle by {staff_member.name}")
    try:
        await channel.send(embed=embed)
    except discord.HTTPException:
        pass

    transcript_path = await build_transcript_file(channel)
    async with _tickets_lock:
        ticket["feedback"]  = f"Auto-closed: idle — no creator reply within {_idle_duration_text(duration_hours)} (marked by {staff_member.name})"
        ticket["status"]    = "auto_closed_idle"
        ticket["closed_at"] = datetime.now(timezone.utc).isoformat()
        await save_json(TICKETS_FILE, tickets_data)
    await record_ticket_closure(channel.id, "auto_closed_idle")

    t = training_reminder_tasks.pop(channel.id, None)
    if t: t.cancel()

    if creator:
        try:
            await creator.send(
                f"📄 Your training ticket `#{channel.name}` was automatically closed after "
                f"{_idle_duration_text(duration_hours)} of no reply.\nPlease open a new ticket if you still need training.",
                file=discord.File(transcript_path),
            )
        except discord.Forbidden:
            pass

    if config.get("ticket_log_channel"):
        await send_ticket_log(channel, f"Auto-closed (idle) — marked by {staff_member.name}", transcript_path)

    try:
        os.remove(transcript_path)
    except Exception:
        pass

    await process_training_ticket_closure(channel, channel.guild)

    await asyncio.sleep(5)
    try:
        await channel.delete()
    except Exception as e:
        print(f"⚠️ Failed to delete idle-closed channel {channel.name}: {e}")


# ============================================================================
# TRAINING REMINDER (Hardened bot)
# ============================================================================

async def _send_training_welcome(channel: discord.TextChannel, trainee_id: int) -> None:
    try:
        await asyncio.sleep(90)
    except asyncio.CancelledError:
        return

    async with _tickets_lock:
        ticket = tickets_data.get(str(channel.id))
    if not ticket or ticket.get("status") != "open":
        training_welcome_tasks.pop(channel.id, None)
        return

    try:
        await channel.send(f"{TRAINING_WELCOME_MESSAGE}<@{trainee_id}>")
    except Exception:
        pass
    finally:
        if training_welcome_tasks.get(channel.id) is asyncio.current_task():
            training_welcome_tasks.pop(channel.id, None)


async def check_training_response(channel: discord.TextChannel, instructor_roles: list) -> None:
    try:
        await asyncio.sleep(86_400)
    except asyncio.CancelledError:
        return
    try:
        async with _tickets_lock:
            ticket = tickets_data.get(str(channel.id))
        if not ticket or ticket.get("status") != "open":
            return

        last_ping_time    = datetime.fromisoformat(ticket.get("last_instructor_ping", ticket["created_at"]))
        instructor_role_ids = [
            v for k in ("training_department_role", "flight_trainer_role",
                         "atc_trainer_role", "ground_crew_trainer_role")
            if (v := config.get(k))
        ]

        has_response = False
        try:
            async for msg in channel.history(limit=100, after=last_ping_time):
                if any(any(r.id == rid for r in getattr(msg.author, "roles", [])) for rid in instructor_role_ids):
                    has_response = True
                    break
        except Exception:
            pass

        if not has_response and instructor_roles:
            ping_text = " ".join(r.mention for r in instructor_roles)
            embed = discord.Embed(
                title="⏰ Training Request Reminder",
                description=f"{ping_text} - This training request needs attention!",
                color=discord.Color.orange(),
            )
            await channel.send(embed=embed)
            async with _tickets_lock:
                ticket["last_instructor_ping"] = datetime.now(timezone.utc).isoformat()
                await save_json(TICKETS_FILE, tickets_data)
            training_reminder_tasks[channel.id] = asyncio.create_task(
                check_training_response(channel, instructor_roles)
            )
    finally:
        if training_reminder_tasks.get(channel.id) is asyncio.current_task():
            training_reminder_tasks.pop(channel.id, None)


async def _clear_idle_state(channel_id: int) -> None:
    """Drop a channel from the saved idle state and save it, if it was there."""
    if str(channel_id) not in idle_state:
        return
    async with _idle_state_lock:
        idle_state.pop(str(channel_id), None)
        await save_json(IDLE_STATE_FILE, idle_state)


# ============================================================================
# FORCE-CLOSE HELPER (Hardened bot)
# ============================================================================

def _purge_force_close(channel_id: int, user_id: int) -> list[tuple[int, float]]:
    """Drop presses older than 60 s or from another user, then return the rest.
    The caller adds the new press, so the 6-click check counts only this user."""
    now      = datetime.now(timezone.utc).timestamp()
    existing = force_close_presses.get(channel_id, [])
    fresh    = [(uid, ts) for uid, ts in existing if now - ts < 60 and uid == user_id]

    if channel_id not in force_close_presses and len(force_close_presses) >= _FORCE_CLOSE_CHANNEL_CAP:
        force_close_presses.pop(next(iter(force_close_presses)), None)

    force_close_presses[channel_id] = fresh
    return fresh


# ============================================================================
# VIEWS — UnmarkIdleConfirmView
# ============================================================================

class UnmarkIdleConfirmView(discord.ui.View):
    def __init__(self, channel: discord.TextChannel, invoker: discord.Member):
        super().__init__(timeout=60)
        self.channel = channel
        self.invoker = invoker
        self.message: discord.Message | None = None

    async def _check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.invoker.id:
            await interaction.response.send_message(
                "❌ Only the person who ran /unmarkidle can confirm.", ephemeral=True
            )
            return False
        return True

    def _disable_all(self):
        for item in self.children:
            item.disabled = True

    @discord.ui.button(label="Yes, Cancel Timer", style=discord.ButtonStyle.success, emoji="✅")
    async def confirm_unmark(self, interaction: discord.Interaction, _button):
        if not await self._check(interaction):
            return
        entry = idle_tickets.pop(self.channel.id, None)
        async with _idle_state_lock:
            idle_state.pop(str(self.channel.id), None)
            _spawn_task(save_json(IDLE_STATE_FILE, idle_state))
        if not entry:
            await interaction.response.send_message("❌ Ticket is not idle.", ephemeral=True)
            return
        entry["task"].cancel()
        self._disable_all()
        try: await interaction.message.edit(view=self)
        except Exception: pass
        embed = discord.Embed(
            title="✅ Idle Timer Cancelled",
            description="This ticket will no longer auto-close.",
            color=discord.Color.green(), timestamp=datetime.now(timezone.utc),
        )
        embed.set_footer(text=f"Unmarked by {interaction.user.name}")
        await interaction.response.send_message(embed=embed)

    @discord.ui.button(label="No, Keep Timer", style=discord.ButtonStyle.danger, emoji="❌")
    async def keep_timer(self, interaction: discord.Interaction, _button):
        if not await self._check(interaction):
            return
        self._disable_all()
        try: await interaction.message.edit(view=self)
        except Exception: pass
        await interaction.response.send_message("⏳ Timer kept active.", ephemeral=True)

    async def on_timeout(self):
        self._disable_all()
        if self.message:
            try: await self.message.edit(view=self)
            except Exception: pass


# ============================================================================
# VIEWS — Ticket / Application selects & controls
# ============================================================================

class TicketPurposeSelect(discord.ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(label="General Support",     description="General help and questions", emoji="🎫"),
            discord.SelectOption(label="Partnership Request", description="Request a partnership",      emoji="🤝"),
            discord.SelectOption(label="Report a User",       description="Report rule violations",     emoji="🚨"),
        ]
        super().__init__(placeholder="Select ticket purpose...", options=options,
                         min_values=1, max_values=1, custom_id="ticket_purpose_select")

    async def callback(self, interaction: discord.Interaction):
        purpose = self.values[0]
        if   purpose == "Report a User":       await interaction.response.send_modal(ReportUserModal())
        elif purpose == "Partnership Request": await interaction.response.send_modal(PartnershipModal())
        else:                                  await create_ticket(interaction, purpose)


class TicketDropdown(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(TicketPurposeSelect())


class ApplicationPurposeSelect(discord.ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(label="Flight Training",      description="VFR and IFR training",                 emoji="✈️"),
            discord.SelectOption(label="ATC Training",         description="Learn to operate as an ATC controller", emoji="📡"),
            discord.SelectOption(label="Ground Crew Training", description="Learn to operate as Ground crew",       emoji="🚧"),
        ]
        super().__init__(placeholder="Book Training...", options=options,
                         min_values=1, max_values=1, custom_id="application_purpose_select")

    async def callback(self, interaction: discord.Interaction):
        purpose = self.values[0]
        if   purpose == "Flight Training":      await interaction.response.send_modal(FlightTrainingModal())
        elif purpose == "ATC Training":         await interaction.response.send_modal(ATCTrainingModal())
        elif purpose == "Ground Crew Training": await interaction.response.send_modal(GroundCrewTrainingModal())
        else:                                   await create_application(interaction, purpose)


class ApplicationDropdown(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(ApplicationPurposeSelect())


# ─── Training Modals ────────────────────────────────────────────────────────

class FlightTrainingModal(discord.ui.Modal, title="Flight Training Request"):
    timezone          = TextInput(label="Your Timezone",              placeholder="e.g., UTC+6, EST",                             required=True, max_length=50)
    availability      = TextInput(label="Your Availability",          style=discord.TextStyle.paragraph, placeholder="e.g., Mon/Wed 6-9pm",      required=True, max_length=300)
    current_knowledge = TextInput(label="Current Flight Knowledge",   style=discord.TextStyle.paragraph, placeholder="e.g., Basic VFR",          required=True, max_length=500)
    what_to_learn     = TextInput(label="What Do You Want to Learn?", style=discord.TextStyle.paragraph, placeholder="e.g., IFR procedures",      required=True, max_length=500)
    additional_info   = TextInput(label="Airline & Previous Training",style=discord.TextStyle.paragraph, placeholder="Partnered: Delta | Prev: XTOC", required=True, max_length=500)

    async def on_submit(self, interaction: discord.Interaction):
        info = (f"**Timezone:** {self.timezone.value}\n"
                f"**Availability:** {self.availability.value}\n"
                f"**Current Knowledge:** {self.current_knowledge.value}\n"
                f"**What They Want to Learn:** {self.what_to_learn.value}\n"
                f"**Airline & Previous Training:** {self.additional_info.value}")
        await create_application(interaction, "Flight Training", additional_info=info)


class ATCTrainingModal(discord.ui.Modal, title="ATC Training Request"):
    timezone          = TextInput(label="Your Timezone",              placeholder="e.g., UTC+6",                                   required=True, max_length=50)
    availability      = TextInput(label="Your Availability",          style=discord.TextStyle.paragraph, placeholder="e.g., Weekends 2-5pm",       required=True, max_length=300)
    current_knowledge = TextInput(label="Current ATC Knowledge",      style=discord.TextStyle.paragraph, placeholder="e.g., Tower basics",         required=True, max_length=500)
    what_to_learn     = TextInput(label="What Do You Want to Learn?", style=discord.TextStyle.paragraph, placeholder="e.g., Approach control",      required=True, max_length=500)
    additional_info   = TextInput(label="Airline & Previous Training",style=discord.TextStyle.paragraph, placeholder="Partnered: Singapore | Prev: VATSIM", required=True, max_length=500)

    async def on_submit(self, interaction: discord.Interaction):
        info = (f"**Timezone:** {self.timezone.value}\n"
                f"**Availability:** {self.availability.value}\n"
                f"**Current Knowledge:** {self.current_knowledge.value}\n"
                f"**What They Want to Learn:** {self.what_to_learn.value}\n"
                f"**Airline & Previous Training:** {self.additional_info.value}")
        await create_application(interaction, "ATC Training", additional_info=info)


class GroundCrewTrainingModal(discord.ui.Modal, title="Ground Crew Training Request"):
    timezone          = TextInput(label="Your Timezone",              placeholder="e.g., UTC+2",                                   required=True, max_length=50)
    availability      = TextInput(label="Your Availability",          style=discord.TextStyle.paragraph, placeholder="e.g., Mon/Wed/Fri",          required=True, max_length=300)
    current_knowledge = TextInput(label="Current Ground Crew Knowledge", style=discord.TextStyle.paragraph, placeholder="e.g., Pushback basics",   required=True, max_length=500)
    what_to_learn     = TextInput(label="What Do You Want to Learn?", style=discord.TextStyle.paragraph, placeholder="e.g., Marshalling",           required=True, max_length=500)
    additional_info   = TextInput(label="Airline & Previous Training",style=discord.TextStyle.paragraph, placeholder="Partnered: Air Canada | Prev: XTOC", required=True, max_length=500)

    async def on_submit(self, interaction: discord.Interaction):
        info = (f"**Timezone:** {self.timezone.value}\n"
                f"**Availability:** {self.availability.value}\n"
                f"**Current Knowledge:** {self.current_knowledge.value}\n"
                f"**What They Want to Learn:** {self.what_to_learn.value}\n"
                f"**Airline & Previous Training:** {self.additional_info.value}")
        await create_application(interaction, "Ground Crew Training", additional_info=info)


# ─── Support Modals ─────────────────────────────────────────────────────────

class ReportUserModal(discord.ui.Modal, title="Report a User"):
    username = TextInput(label="Username or User ID", placeholder="e.g., @user or 123456", required=True, max_length=100)
    reason   = TextInput(label="Reason for Report",   style=discord.TextStyle.paragraph,   required=True, max_length=500)
    evidence = TextInput(label="Evidence/Screenshots",style=discord.TextStyle.paragraph,   required=False,max_length=1000)

    async def on_submit(self, interaction: discord.Interaction):
        info = f"**Reported User:** {self.username.value}\n**Reason:** {self.reason.value}\n"
        if self.evidence.value:
            info += f"**Evidence:** {self.evidence.value}"
        await create_ticket(interaction, "Report a User", additional_info=info)


class PartnershipModal(discord.ui.Modal, title="Partnership Request"):
    server_name  = TextInput(label="Server Name",             placeholder="Your server's name",  required=True, max_length=100)
    member_count = TextInput(label="Member Count",            placeholder="e.g., 500",           required=True, max_length=50)
    description  = TextInput(label="Server Description",      style=discord.TextStyle.paragraph, required=True, max_length=500)
    requirements = TextInput(label="Partnership Requirements",style=discord.TextStyle.paragraph, required=False,max_length=500)

    async def on_submit(self, interaction: discord.Interaction):
        info = (f"**Server Name:** {self.server_name.value}\n"
                f"**Member Count:** {self.member_count.value}\n"
                f"**Description:** {self.description.value}\n")
        if self.requirements.value:
            info += f"**Requirements:** {self.requirements.value}"
        await create_ticket(interaction, "Partnership Request", additional_info=info)


# ─── Ticket Controls (persistent) ────────────────────────────────────────────

class TicketControls(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Close Ticket", style=discord.ButtonStyle.danger, emoji="🔒", custom_id="close_ticket_button")
    async def close_ticket(self, interaction: discord.Interaction, _button):
        is_admin  = _has_unrestricted_command_role(interaction.user) or interaction.user.guild_permissions.administrator
        sid       = config.get("ticket_staff_role")
        has_staff = bool(sid and any(r.id == int(sid) for r in interaction.user.roles))

        if not is_admin and not has_staff:
            await interaction.response.send_message("❌ Only staff members can close tickets.", ephemeral=True)
            return
        if is_user_blocked(interaction.user.id):
            await interaction.response.send_message("*member blocked*", ephemeral=True)
            return

        async with _tickets_lock:
            ticket = tickets_data.get(str(interaction.channel.id))
        if not ticket:
            await interaction.response.send_message("❌ Could not find ticket data.", ephemeral=True)
            return

        if is_admin:
            ch_id = interaction.channel.id
            fresh = _purge_force_close(ch_id, interaction.user.id)
            fresh.append((interaction.user.id, datetime.now(timezone.utc).timestamp()))
            force_close_presses[ch_id] = fresh

            if len(fresh) >= 6:
                if not await check_ticket_close_allowed(interaction):
                    force_close_presses.pop(ch_id, None)
                    return
                await interaction.response.send_message("🔒 **Force closing ticket** (Admin override — 6 clicks)")
                force_close_presses.pop(ch_id, None)
                entry = idle_tickets.pop(ch_id, None)
                if entry: entry["task"].cancel()
                reminder = training_reminder_tasks.pop(ch_id, None)
                if reminder: reminder.cancel()
                await _clear_idle_state(ch_id)

                transcript_path = await build_transcript_file(interaction.channel)
                async with _tickets_lock:
                    ticket.update({"feedback": "Force closed by admin", "status": "force_closed",
                                    "closed_at": datetime.now(timezone.utc).isoformat()})
                    await save_json(TICKETS_FILE, tickets_data)
                await record_ticket_closure(
                    interaction.channel.id, "force_closed",
                    interaction.user.id, str(interaction.user), "Force closed by admin",
                )
                if config.get("ticket_log_channel"):
                    await send_ticket_log(interaction.channel, "Force closed by admin", transcript_path)
                try: os.remove(transcript_path)
                except Exception: pass

                await process_training_ticket_closure(interaction.channel, interaction.guild)

                await asyncio.sleep(3)
                await interaction.channel.delete()
            else:
                await interaction.response.send_message(
                    f"🔒 **Force close:** {len(fresh)}/6 clicks "
                    f"(Press {6 - len(fresh)} more within 1 minute)", ephemeral=True
                )
            return

        if not await check_ticket_close_allowed(interaction):
            return

        try:    creator = await interaction.guild.fetch_member(ticket["user_id"])
        except: creator = None

        embed = discord.Embed(
            title="🔒 Ticket Closure Request",
            description=f"{creator.mention if creator else 'User'}, do you have any more questions?\n\nIf no, we will close this ticket.",
            color=discord.Color.orange(), timestamp=datetime.now(timezone.utc),
        )
        embed.set_footer(text=f"Closure requested by {interaction.user.name}")
        await interaction.response.send_message(embed=embed, view=CloseConfirmView(interaction.channel, creator))

    @discord.ui.button(label="Add User", style=discord.ButtonStyle.primary, emoji="➕", custom_id="add_user_button")
    async def add_user(self, interaction: discord.Interaction, _button):
        is_admin  = _has_unrestricted_command_role(interaction.user) or interaction.user.guild_permissions.administrator
        sid       = config.get("ticket_staff_role")
        has_staff = bool(sid and any(r.id == int(sid) for r in interaction.user.roles))
        if not is_admin and not has_staff:
            await interaction.response.send_message("❌ Only staff members can add users to tickets.", ephemeral=True)
            return
        if is_user_blocked(interaction.user.id):
            await interaction.response.send_message("*member blocked*", ephemeral=True)
            return
        await interaction.response.send_modal(AddUserModal(interaction.channel))


class CloseConfirmView(discord.ui.View):
    def __init__(self, channel: discord.TextChannel, creator):
        super().__init__(timeout=300)
        self.channel = channel
        self.creator = creator

    async def _is_creator(self, interaction: discord.Interaction) -> bool:
        async with _tickets_lock:
            ticket = tickets_data.get(str(self.channel.id))
        if ticket and interaction.user.id != ticket["user_id"]:
            await interaction.response.send_message("❌ Only the ticket creator can respond.", ephemeral=True)
            return False
        return True

    def _disable_all(self):
        for item in self.children:
            item.disabled = True

    @discord.ui.button(label="Accept", style=discord.ButtonStyle.success, emoji="✅")
    async def accept(self, interaction: discord.Interaction, _button):
        if not await self._is_creator(interaction): return
        self._disable_all()
        try: await interaction.message.edit(view=self)
        except Exception: pass
        await interaction.response.send_modal(TicketFeedbackModal(self.channel, self.creator))

    @discord.ui.button(label="Decline", style=discord.ButtonStyle.danger, emoji="❌")
    async def decline(self, interaction: discord.Interaction, _button):
        if not await self._is_creator(interaction): return
        self._disable_all()
        try: await interaction.message.edit(view=self)
        except Exception: pass
        embed = discord.Embed(title="🟢 Ticket Kept Open", description="No problem! Ticket remains open.", color=discord.Color.green())
        await interaction.response.send_message(embed=embed)

    async def on_timeout(self):
        self._disable_all()
        try:
            if self.message: await self.message.edit(view=self)
        except Exception: pass


class TicketFeedbackModal(discord.ui.Modal, title="Ticket Feedback"):
    feedback = TextInput(label="How was your support experience?", style=discord.TextStyle.paragraph, max_length=500, required=True)

    def __init__(self, channel: discord.TextChannel, creator):
        super().__init__()
        self.channel = channel
        self.creator = creator

    async def on_submit(self, interaction: discord.Interaction):
        async with _tickets_lock:
            ticket = tickets_data.get(str(self.channel.id))
            if ticket:
                ticket.update({"feedback": self.feedback.value, "status": "closed",
                               "closed_at": datetime.now(timezone.utc).isoformat()})
                await save_json(TICKETS_FILE, tickets_data)
        await record_ticket_closure(
            self.channel.id, "closed",
            interaction.user.id, str(interaction.user), self.feedback.value,
        )

        entry = idle_tickets.pop(self.channel.id, None)
        if entry: entry["task"].cancel()
        await _clear_idle_state(self.channel.id)

        await interaction.response.send_message("✅ Thanks! Ticket closes in 5 seconds.")
        transcript_path = await build_transcript_file(self.channel)

        if self.creator:
            try:
                dm_embed = discord.Embed(
                    title=f"📄 Transcript — #{self.channel.name}",
                    description=f"Your feedback: {self.feedback.value}",
                    color=discord.Color.blurple(),
                )
                await self.creator.send(embed=dm_embed, file=discord.File(transcript_path))
            except discord.Forbidden:
                pass

        if config.get("ticket_log_channel"):
            await send_ticket_log(self.channel, self.feedback.value, transcript_path)

        await asyncio.sleep(5)
        try: os.remove(transcript_path)
        except Exception: pass

        await process_training_ticket_closure(self.channel, interaction.guild)

        await self.channel.delete()


class AddUserModal(discord.ui.Modal, title="Add User to Ticket"):
    user_id = TextInput(label="User ID or Mention", required=True)

    def __init__(self, channel):
        super().__init__()
        self.channel = channel

    async def on_submit(self, interaction: discord.Interaction):
        try:
            uid = int(self.user_id.value.strip("<@!>"))
        except ValueError:
            await interaction.response.send_message("Invalid user.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        try:
            user = await interaction.guild.fetch_member(uid)
            await self.channel.set_permissions(user, read_messages=True, send_messages=True)
            await interaction.followup.send(f"Added {user.mention} to the ticket.", ephemeral=True)
        except Exception:
            await interaction.followup.send("Invalid user.", ephemeral=True)


async def create_ticket(interaction: discord.Interaction, purpose: str, additional_info: str = None) -> None:
    guild  = interaction.guild
    member = interaction.user
    limit_msg = check_ticket_open_limit(member.id)
    if limit_msg:
        await interaction.response.send_message(limit_msg, ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)

    category = guild.get_channel(config.get("ticket_category") or 0)
    if not category:
        category = await rate_limited_call(guild.create_category, "Tickets")
        config["ticket_category"] = category.id
        await asyncio.to_thread(_save_json_sync, CONFIG_FILE, config)

    overwrites = {
        guild.default_role: discord.PermissionOverwrite(read_messages=False),
        member:             discord.PermissionOverwrite(read_messages=True, send_messages=True),
        guild.me:           discord.PermissionOverwrite(read_messages=True, send_messages=True),
    }
    sid = config.get("ticket_staff_role")
    if sid:
        sr = guild.get_role(int(sid))
        if sr: overwrites[sr] = discord.PermissionOverwrite(read_messages=True, send_messages=True)

    if purpose == "Partnership Request":
        mid = config.get("marketing_department_role")
        if mid:
            mr = guild.get_role(int(mid))
            if mr:
                overwrites[mr] = discord.PermissionOverwrite(read_messages=True, send_messages=True)

    async with _ticket_create_lock:
        nums = [int(c.name.split("-")[1]) for c in guild.channels
                if c.name.startswith("ticket-") and c.name.split("-")[1].isdigit()]
        nums += [int(td["number"]) for td in tickets_data.values()
                 if td.get("number") and "stage" not in td]
        number = (max(nums) + 1) if nums else 1
        channel = await rate_limited_call(guild.create_text_channel, name=f"ticket-{number}", category=category, overwrites=overwrites)
        async with _tickets_lock:
            tickets_data[str(channel.id)] = {
                "user_id": member.id, "purpose": purpose, "number": number,
                "created_at": datetime.now(timezone.utc).isoformat(), "status": "open",
                "first_staff_reply_at": None,
            }
            await save_json(TICKETS_FILE, tickets_data)
    record_ticket_open(member.id)
    await record_ticket_creation(member.id, member.name, channel.id, channel.name, purpose, "support")

    desc = f"**Purpose:** {purpose}\n\n"
    if additional_info: desc += f"{additional_info}\n\n"
    desc += "Thank you for creating a ticket. Support team will assist you shortly."

    embed = discord.Embed(title=f"Support Ticket #{number}", description=desc,
                          color=discord.Color.blue(), timestamp=datetime.now(timezone.utc))
    embed.set_footer(text=f"Ticket created by {member.name}")
    await channel.send(member.mention, embed=embed, view=TicketControls())
    await interaction.followup.send(f"Ticket created: {channel.mention}", ephemeral=True)


async def create_application(interaction: discord.Interaction, purpose: str, additional_info: str = None) -> None:
    guild  = interaction.guild
    member = interaction.user
    limit_msg = check_ticket_open_limit(member.id)
    if limit_msg:
        await interaction.response.send_message(limit_msg, ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)

    category = await _get_waiting_room_category(guild)

    overwrites = {
        guild.default_role: discord.PermissionOverwrite(read_messages=False),
        member:             discord.PermissionOverwrite(read_messages=True, send_messages=True),
        guild.me:           discord.PermissionOverwrite(read_messages=True, send_messages=True),
    }
    training_role_keys = [
        "training_department_role",
        "flight_trainer_role",
        "atc_trainer_role",
        "ground_crew_trainer_role",
    ]
    for key in training_role_keys:
        rid = config.get(key)
        if rid:
            role = guild.get_role(int(rid))
            if role:
                overwrites[role] = discord.PermissionOverwrite(read_messages=True, send_messages=True)
    async with _ticket_create_lock:
        nums = [int(c.name.split("-")[1]) for c in guild.channels
                if c.name.startswith("training-") and c.name.split("-")[1].isdigit()]
        nums += [int(td["number"]) for td in tickets_data.values()
                 if td.get("number") and "stage" in td]
        number = (max(nums) + 1) if nums else 1
        channel = await rate_limited_call(guild.create_text_channel, name=f"training-{number}", category=category, overwrites=overwrites)
        async with _tickets_lock:
            tickets_data[str(channel.id)] = {
                "user_id": member.id,
                "purpose": purpose,
                "number": number,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "status": "open",
                "last_instructor_ping": None,
                "mode": "training",
                "stage": "waiting",
                "first_staff_reply_at": None,
            }
            await save_json(TICKETS_FILE, tickets_data)
    record_ticket_open(member.id)
    await record_ticket_creation(member.id, member.name, channel.id, channel.name, purpose, "training")

    desc = f"**Training Type:** {purpose}\n\n"
    if additional_info: desc += f"{additional_info}\n\n"
    desc += "Your training request has been received. A staff member will move you to the training area shortly."

    embed = discord.Embed(title=f"Training Request #{number}", description=desc,
                          color=discord.Color.purple(), timestamp=datetime.now(timezone.utc))
    embed.set_footer(text=f"Requested by {member.name}")

    rid_map = {
        "Flight Training":      config.get("flight_training_student_role"),
        "ATC Training":         config.get("atc_training_student_role"),
        "Ground Crew Training": config.get("ground_crew_training_student_role"),
    }
    rid = rid_map.get(purpose)
    if rid:
        sr = guild.get_role(rid)
        if sr:
            try:
                await rate_limited_call(member.add_roles, sr)
                print(f"✅ Gave {sr.name} to {member.name}")
            except Exception as e:
                print(f"❌ Student role failed: {e}")

    roles_to_ping = []
    tdid = config.get("training_department_role")
    if tdid:
        r = guild.get_role(tdid)
        if r: roles_to_ping.append(r)

    trainer_key_map = {
        "Flight Training":      "flight_trainer_role",
        "ATC Training":         "atc_trainer_role",
        "Ground Crew Training": "ground_crew_trainer_role",
    }
    tkey = trainer_key_map.get(purpose)
    if tkey:
        r = guild.get_role(config.get(tkey) or 0)
        if r: roles_to_ping.append(r)

    await channel.send(member.mention, embed=embed, view=TicketControls())

    if roles_to_ping:
        ping_text = " ".join(r.mention for r in roles_to_ping)
        ping_message = f"{ping_text} - A new training request is waiting in the **waiting room**.\nPlease review it and use `/proceed_training` to move it to the training category."
        await channel.send(ping_message)

    training_welcome_tasks[channel.id] = asyncio.create_task(
        _send_training_welcome(channel, member.id)
    )

    await interaction.followup.send(f"Training request created in waiting room: {channel.mention}", ephemeral=True)


# ============================================================================
# SLASH COMMAND — /proceed_training
# ============================================================================

@bot.tree.command(name="proceed_training", description="Move a training ticket from waiting room to its training category")
async def proceed_training(interaction: discord.Interaction):
    has_perm = _has_unrestricted_command_role(interaction.user) or any(r.id == IDLE_ROLE_ID for r in interaction.user.roles) or _is_staff(interaction)
    if not has_perm:
        await interaction.response.send_message("❌ You don't have permission to use this command.", ephemeral=True)
        return

    if not interaction.channel.name.startswith("training-"):
        await interaction.response.send_message("❌ This command can only be used inside training ticket channels.", ephemeral=True)
        return

    async with _tickets_lock:
        ticket = tickets_data.get(str(interaction.channel.id))
    if not ticket:
        await interaction.response.send_message("❌ No ticket data found for this channel.", ephemeral=True)
        return
    if ticket.get("status") != "open":
        await interaction.response.send_message("❌ This ticket is not open.", ephemeral=True)
        return

    if ticket.get("stage") != "waiting":
        await interaction.response.send_message("❌ This ticket is not in the waiting room. It has already been moved or is not a training ticket.", ephemeral=True)
        return

    purpose = ticket.get("purpose", "")
    training_cat = await _get_training_category(interaction.guild, purpose)

    try:
        await interaction.channel.edit(category=training_cat)
    except Exception as e:
        await interaction.response.send_message(f"❌ Failed to move channel: {e}", ephemeral=True)
        return

    async with _tickets_lock:
        ticket["stage"] = "training"
        ticket["last_instructor_ping"] = datetime.now(timezone.utc).isoformat()
        await save_json(TICKETS_FILE, tickets_data)

    roles_to_ping = []
    tdid = config.get("training_department_role")
    if tdid:
        r = interaction.guild.get_role(tdid)
        if r: roles_to_ping.append(r)

    trainer_key_map = {
        "Flight Training":      "flight_trainer_role",
        "ATC Training":         "atc_trainer_role",
        "Ground Crew Training": "ground_crew_trainer_role",
    }
    tkey = trainer_key_map.get(purpose)
    if tkey:
        r = interaction.guild.get_role(config.get(tkey) or 0)
        if r: roles_to_ping.append(r)

    ping_text = " ".join(r.mention for r in roles_to_ping) if roles_to_ping else ""
    embed = discord.Embed(
        title="🚀 Ticket Moved to Training",
        description=f"This ticket has been moved from the waiting room to the **{training_cat.name}** category by {interaction.user.mention}.\n\n{ping_text}",
        color=discord.Color.green(),
        timestamp=datetime.now(timezone.utc)
    )
    await interaction.channel.send(embed=embed)

    if roles_to_ping:
        old_task = training_reminder_tasks.pop(interaction.channel.id, None)
        if old_task:
            old_task.cancel()
        training_reminder_tasks[interaction.channel.id] = asyncio.create_task(
            check_training_response(interaction.channel, roles_to_ping)
        )

    await interaction.response.send_message("✅ Ticket moved to training stage. Instructors have been pinged.", ephemeral=True)


# ============================================================================
# WELCOME IMAGE (Hardened bot)
# ============================================================================

_http_session: aiohttp.ClientSession | None = None
WELCOME_BG_TTL = 3600.0
_welcome_bg_cache: dict[str, tuple[bytes, float]] = {}


def _get_http_session() -> aiohttp.ClientSession:
    """Keep one HTTP connection pool so image downloads skip a fresh handshake."""
    global _http_session
    if _http_session is None or _http_session.closed:
        timeout = aiohttp.ClientTimeout(total=10)
        connector = aiohttp.TCPConnector(limit=20, ttl_dns_cache=300)
        _http_session = aiohttp.ClientSession(timeout=timeout, connector=connector)
    return _http_session


async def close_http_session() -> None:
    global _http_session
    if _http_session is not None and not _http_session.closed:
        await _http_session.close()
    _http_session = None


async def _download_bytes(url: str) -> bytes | None:
    try:
        async with _get_http_session().get(url) as r:
            if r.status != 200:
                return None
            return await r.read()
    except Exception:
        return None


async def _get_welcome_background(url: str) -> bytes | None:
    """Keep the welcome background image in RAM for one hour."""
    now = datetime.now(timezone.utc).timestamp()
    cached = _welcome_bg_cache.get(url)
    if cached and now - cached[1] < WELCOME_BG_TTL:
        return cached[0]
    data = await _download_bytes(url)
    if data is None:
        return cached[0] if cached else None
    _welcome_bg_cache.clear()
    _welcome_bg_cache[url] = (data, now)
    return data


def _compose_welcome_image(bg_data: bytes, av_data: bytes, display_name: str, member_count: int) -> bytes:
    """Build the welcome PNG. Runs in a worker thread so the bot stays responsive."""
    bg     = Image.open(io.BytesIO(bg_data)).convert("RGBA")
    avatar = Image.open(io.BytesIO(av_data)).convert("RGBA").resize((200, 200), Image.Resampling.LANCZOS)
    mask   = Image.new("L", (200, 200), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, 200, 200), fill=255)
    out    = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
    out.paste(avatar, (0, 0))
    out.putalpha(mask)
    bw, bh = bg.size
    avatar_pos = ((bw - 200) // 2, (bh - 200) // 2)
    bg.paste(out, avatar_pos, out)

    # Draw the member name and join number under the avatar.
    try:
        text = f"{display_name}  |  #{member_count}"
        text = text.encode("ascii", "ignore").decode() or f"#{member_count}"
        try:
            font = ImageFont.load_default(size=28)
        except TypeError:          # older Pillow
            font = ImageFont.load_default()
        draw = ImageDraw.Draw(bg)
        box = draw.textbbox((0, 0), text, font=font)
        text_w, text_h = box[2] - box[0], box[3] - box[1]
        text_x = (bw - text_w) / 2
        text_y = avatar_pos[1] + 200 + 14
        if text_y + text_h < bh:
            draw.rectangle([text_x - 12, text_y - 6, text_x + text_w + 12, text_y + text_h + 6],
                           fill=(0, 0, 0, 140))
            draw.text((text_x, text_y), text, font=font, fill=(255, 255, 255, 255))
    except Exception as e:
        print(f"Welcome text error: {e}")

    buf = io.BytesIO()
    bg.save(buf, format="PNG")
    return buf.getvalue()


async def create_welcome_image(member: discord.Member, member_count: int) -> discord.File | None:
    bg_url = config.get("welcome_image_url")
    if not bg_url:
        return None
    try:
        bg_data = await _get_welcome_background(bg_url)
        if bg_data is None:
            return None
        av_url = member.avatar.url if member.avatar else member.default_avatar.url
        av_data = await _download_bytes(str(av_url))
        if av_data is None:
            return None

        png = await asyncio.to_thread(
            _compose_welcome_image, bg_data, av_data, member.display_name, member_count
        )
        return discord.File(io.BytesIO(png), filename="welcome.png")
    except Exception as e:
        print(f"Welcome image error: {e}")
        return None


# ============================================================================
# LEVEL SYSTEM (Hardened bot)
# ============================================================================

async def handle_level_up(member: discord.Member, guild: discord.Guild, old_level: int, new_level: int) -> None:
    rewards    = config.get("level_rewards", {})
    role_given = None

    if str(new_level) in rewards:
        role = discord.utils.get(guild.roles, name=rewards[str(new_level)])
        if role:
            if config.get("only_keep_highest_role"):
                for lvl, name in rewards.items():
                    if int(lvl) < new_level:
                        old = discord.utils.get(guild.roles, name=name)
                        if old and old in member.roles:
                            await rate_limited_call(member.remove_roles, old)
            await rate_limited_call(member.add_roles, role)
            role_given = role

    if config.get("level_up_channel"):
        if config["level_up_mode"] == "all" or role_given:
            ch = guild.get_channel(config["level_up_channel"])
            if ch:
                embed = discord.Embed(
                    title="🎉 Level Up!",
                    description=f"{member.mention} reached **Level {new_level}**",
                    color=discord.Color.gold(),
                )
                if role_given:
                    embed.add_field(name="Reward", value=role_given.mention, inline=False)
                await ch.send(embed=embed)

    async with _levels_lock:
        await save_json(LEVELS_FILE, levels_data)


async def restore_idle_timers():
    if not idle_state:
        return

    print(f"🔄 Restoring {len(idle_state)} idle timer(s) from disk...")
    now = datetime.now(timezone.utc).timestamp()
    restored = 0

    for ch_id_str, data in list(idle_state.items()):
        ch_id = int(ch_id_str)

        if not all(k in data for k in ("guild_id", "marked_at", "staff_id", "staff_mention", "creator_id")):
            print(f"⚠️ Skipping incomplete idle entry {ch_id_str}")
            async with _idle_state_lock:
                idle_state.pop(ch_id_str, None)
            continue

        guild = bot.get_guild(data["guild_id"])
        if not guild:
            async with _idle_state_lock:
                idle_state.pop(ch_id_str, None)
            continue

        channel = guild.get_channel(ch_id)
        if not channel:
            async with _idle_state_lock:
                idle_state.pop(ch_id_str, None)
            continue

        async with _tickets_lock:
            ticket = tickets_data.get(str(ch_id))
        if not ticket or ticket.get("status") != "open":
            async with _idle_state_lock:
                idle_state.pop(ch_id_str, None)
            continue

        if ch_id in idle_tickets:
            continue

        elapsed = now - data["marked_at"]
        duration_hours = data.get("duration_hours")
        if not isinstance(duration_hours, int) or not 1 <= duration_hours <= 720:
            duration_hours = 24
        remaining = max(0, duration_hours * 3600 - elapsed)
        duration_text = _idle_duration_text(duration_hours)

        if remaining <= 0:
            print(f"⏰ Idle timer expired for #{channel.name} — closing now")
            staff_member = guild.get_member(data["staff_id"])
            creator = guild.get_member(data["creator_id"])

            embed = discord.Embed(
                title="🔒 Training Ticket Auto-Closed (Idle)",
                description=(
                    f"{creator.mention if creator else 'The ticket creator'} did not reply within {duration_text}.\n"
                    "This ticket has been automatically closed.\n\n"
                    "*(Timer expired while bot was offline)*"
                ),
                color=discord.Color.red(), timestamp=datetime.now(timezone.utc),
            )
            embed.set_footer(text=f"Originally marked idle by {data['staff_mention']}")
            try:
                await channel.send(embed=embed)
            except discord.HTTPException:
                pass

            transcript_path = await build_transcript_file(channel)
            async with _tickets_lock:
                ticket["feedback"]  = f"Auto-closed: idle — timer expired after {duration_text} during downtime (marked by {data['staff_mention']})"
                ticket["status"]    = "auto_closed_idle"
                ticket["closed_at"] = datetime.now(timezone.utc).isoformat()
                await save_json(TICKETS_FILE, tickets_data)
            await record_ticket_closure(ch_id, "auto_closed_idle")

            t = training_reminder_tasks.pop(ch_id, None)
            if t: t.cancel()

            if creator:
                try:
                    await creator.send(
                        f"📄 Your training ticket `#{channel.name}` was automatically closed after "
                        f"{duration_text} of no reply.\nPlease open a new ticket if you still need training.",
                        file=discord.File(transcript_path),
                    )
                except discord.Forbidden:
                    pass

            if config.get("ticket_log_channel"):
                await send_ticket_log(channel, f"Auto-closed (idle) — expired during downtime, marked by {data['staff_mention']}", transcript_path)

            try: os.remove(transcript_path)
            except Exception: pass

            await process_training_ticket_closure(channel, guild)

            await asyncio.sleep(5)
            try: await channel.delete()
            except Exception as e: print(f"⚠️ Failed to delete idle-closed channel {channel.name}: {e}")

            async with _idle_state_lock:
                idle_state.pop(ch_id_str, None)
        else:
            try:    creator = await guild.fetch_member(data["creator_id"])
            except: creator = None

            staff_member = guild.get_member(data["staff_id"])
            if not staff_member:
                class FakeStaff:
                    def __init__(self, name, mention):
                        self.name = name
                        self.mention = mention
                staff_member = FakeStaff(data["staff_mention"], data["staff_mention"])

            # Wait only the time that is left; idle_auto_close must not sleep again.
            task = asyncio.create_task(idle_auto_close(
                channel, staff_member, creator, remaining, duration_hours
            ))
            idle_tickets[ch_id] = {
                "task":          task,
                "staff_id":      data["staff_id"],
                "staff_mention": data["staff_mention"],
                "duration_hours": duration_hours,
            }
            print(f"  ✅ Restored idle timer for #{channel.name} — {remaining/3600:.1f}h remaining")
            restored += 1

    async with _idle_state_lock:
        await save_json(IDLE_STATE_FILE, idle_state)
    print(f"✅ Restored {restored} idle timer(s) successfully")


# ============================================================================
# Trainer Promotion System
# ============================================================================

async def process_training_ticket_closure(channel: discord.TextChannel, guild: discord.Guild) -> None:
    if not channel.name.startswith("training-"):
        return

    ch_id_str = str(channel.id)

    async with _training_logs_lock:
        logs = training_logs_data.get(ch_id_str, [])

    if not logs:
        return

    trainer_ids = {log["trainer_id"] for log in logs if "trainer_id" in log}
    if not trainer_ids:
        return

    for trainer_id in trainer_ids:
        await increment_trainer_completed_ticket(trainer_id, channel.id, guild)


async def increment_trainer_completed_ticket(trainer_id: int, ticket_id: int, guild: discord.Guild) -> None:
    async with _trainer_stats_lock:
        tid = str(trainer_id)
        if tid not in trainer_stats_data:
            trainer_stats_data[tid] = {"completed_tickets": 0}
        trainer_stats_data[tid]["completed_tickets"] += 1
        await save_json(TRAINER_STATS_FILE, trainer_stats_data)

    await check_trainer_promotion(trainer_id, guild)


async def check_trainer_promotion(trainer_id: int, guild: discord.Guild) -> None:
    tid = str(trainer_id)
    count = trainer_stats_data.get(tid, {}).get("completed_tickets", 0)

    member = guild.get_member(trainer_id)
    if not member:
        return

    thresholds = [
        (10, "standard_instructor_role"),
        (20, "senior_instructor_role"),
        (30, "elite_senior_instructor_role"),
    ]

    new_role_id = None
    for threshold, role_key in reversed(thresholds):
        if count >= threshold:
            new_role_id = config.get(role_key)
            break

    if not new_role_id:
        return

    new_role = guild.get_role(new_role_id)
    if not new_role:
        print(f"⚠️ Configured role {new_role_id} not found for trainer {trainer_id}")
        return

    if new_role in member.roles:
        return

    for threshold, role_key in thresholds:
        role_id = config.get(role_key)
        if role_id and role_id != new_role_id:
            old_role = guild.get_role(role_id)
            if old_role and old_role in member.roles:
                try:
                    await member.remove_roles(old_role, reason="Trainer promotion – replacing with higher role")
                except Exception as e:
                    print(f"⚠️ Failed to remove role {old_role.name} from {member.name}: {e}")

    try:
        await member.add_roles(new_role, reason=f"Trainer promotion – reached {count} completed training tickets")
        print(f"🎉 Promoted {member.name} to {new_role.name} (completed {count} tickets)")
    except Exception as e:
        print(f"❌ Failed to add role {new_role.name} to {member.name}: {e}")


INSTRUCTOR_ROLE_KEYS = [
    "elite_senior_instructor_role",
    "senior_instructor_role",
    "standard_instructor_role",
    "junior_instructor_role",
]

async def process_trainer_log_promotion(trainer: discord.Member, guild: discord.Guild) -> None:
    async with _trainer_logs_count_lock:
        tid = str(trainer.id)
        entry = trainer_logs_count.get(tid, {"count": 0, "current_role": None})
        entry["count"] += 1
        count = entry["count"]

        if count >= 30:
            new_role_key = "elite_senior_instructor_role"
        elif count >= 20:
            new_role_key = "senior_instructor_role"
        elif count >= 10:
            new_role_key = "standard_instructor_role"
        else:
            new_role_key = "junior_instructor_role"

        new_role_id = config.get(new_role_key)
        if not new_role_id:
            trainer_logs_count[tid] = entry
            await save_json(TRAINER_LOGS_COUNT_FILE, trainer_logs_count)
            return

        new_role = guild.get_role(new_role_id)
        if not new_role:
            trainer_logs_count[tid] = entry
            await save_json(TRAINER_LOGS_COUNT_FILE, trainer_logs_count)
            return

        if new_role in trainer.roles:
            entry["current_role"] = new_role_id
            trainer_logs_count[tid] = entry
            await save_json(TRAINER_LOGS_COUNT_FILE, trainer_logs_count)
            return

        remove_roles = []
        for key in INSTRUCTOR_ROLE_KEYS:
            if key == new_role_key:
                continue
            role_id = config.get(key)
            if role_id:
                role = guild.get_role(role_id)
                if role and role in trainer.roles:
                    remove_roles.append(role)

        if remove_roles:
            try:
                await trainer.remove_roles(*remove_roles, reason="Trainer promotion – removed lower roles")
            except Exception as e:
                print(f"⚠️ Failed to remove lower roles from {trainer.name}: {e}")

        try:
            await trainer.add_roles(new_role, reason=f"Trainer promotion – {count} training sessions logged")
            print(f"🎉 Promoted {trainer.name} to {new_role.name} (log count: {count})")
        except Exception as e:
            print(f"❌ Failed to add {new_role.name} to {trainer.name}: {e}")

        entry["current_role"] = new_role_id
        trainer_logs_count[tid] = entry
        await save_json(TRAINER_LOGS_COUNT_FILE, trainer_logs_count)


# ============================================================================
# BOT EVENTS
# ============================================================================

@bot.event
async def on_ready():
    global BLOCKED_SINGLE, BLOCKED_PHRASES
    BLOCKED_SINGLE, BLOCKED_PHRASES = await asyncio.to_thread(load_profanity_data)
    global persistent_views_added
    print(f"✅ Bot ready: {bot.user}")
    for guild in bot.guilds:
        await init_server_archive(guild)
        current_invites = await _fetch_invite_uses(guild)
        _invite_uses_cache.clear()
        _invite_uses_cache.update(current_invites)
    # start() raises RuntimeError when a loop is already running (reconnect).
    for loop_task in (auto_archive_server, _cleanup_task, periodic_inactive_check,
                      flight_cache_cleanup, _flush_task, tor_end_check):
        if not loop_task.is_running():
            loop_task.start()
    if not persistent_views_added:
        bot.add_view(TicketDropdown())
        bot.add_view(ApplicationDropdown())
        bot.add_view(TicketControls())
        bot.add_view(MarketplaceView())
        persistent_views_added = True
    try:
        synced = await bot.tree.sync()
        print(f"⚡ Synced {len(synced)} command(s)")
    except Exception as e:
        print(f"❌ Sync failed: {e}")

    await restore_idle_timers()

    try:
        target_channel = bot.get_channel(AUTO_CHECK_CHANNEL_ID)
        if target_channel and isinstance(target_channel, discord.TextChannel):
            print(f"🔄 Running initial inactive ticket check in {target_channel.name}...")
            await send_inactive_tickets_report(target_channel, is_auto=True)
        else:
            print(f"⚠️ Could not find channel {AUTO_CHECK_CHANNEL_ID} for initial check")
    except Exception as e:
        print(f"⚠️ Failed to run initial check: {e}")

    try:
        total_flights = await bot.db.get_all_flight_count()
        print(f"📊 Flight database loaded — total flights: {total_flights}")
    except Exception as e:
        print(f"⚠️ Flight DB init error: {e}")


@bot.event
async def on_member_join(member: discord.Member):
    _invalidate_user_name_cache(member.id)
    if is_user_blocked(member.id):
        try:
            await rate_limited_call(
                member.timeout, timedelta(seconds=TICKET_BLOCK_TIMEOUT),
                reason="Blocked member rejoined",
            )
        except Exception:
            pass
    invite_code = await _detect_join_invite(member.guild, member)
    await record_member_join(member, invite_code, _join_risk_flags(member))
    print(f"🆕 {member.name} joined")
    member_count = len(member.guild.members)

    auto_role_id = config.get("auto_role")
    if auto_role_id:
        ar = member.guild.get_role(auto_role_id)
        if ar:
            try:    await rate_limited_call(member.add_roles, ar)
            except: pass

    wc_id = config.get("welcome_channel")
    if wc_id:
        wc = bot.get_channel(wc_id)
        if wc:
            try:
                embed = discord.Embed(
                    title="Welcome!",
                    description=f"{member.mention} you are our **{member_count}th** member!",
                    color=discord.Color.green(),
                )
                embed.set_thumbnail(url=member.avatar.url if member.avatar else member.default_avatar.url)
                await wc.send(embed=embed)
            except Exception as e:
                print(f"Welcome embed error: {e}")

    swc_id = config.get("simple_welcome_channel")
    if swc_id:
        swc = bot.get_channel(swc_id)
        if swc:
            text = f"Welcome {member.mention} you are our **{member_count}th** member"
            try:
                if config.get("welcome_image_url"):
                    img = await create_welcome_image(member, member_count)
                    await swc.send(content=text, file=img) if img else await swc.send(text)
                else:
                    await swc.send(text)
            except Exception as e:
                print(f"Simple welcome error: {e}")


@bot.event
async def on_message(message: discord.Message):
    await log_message_full(message)
    await log_to_server_archive(message)
    await _mark_first_staff_reply(message)

    if message.author.bot:
        return
    if message.guild is None:
        return
    if await _handle_tor_finish_message(message):
        return

    if message.channel.id in PROFANITY_CHANNELS:
        normalized = normalize_text(message.content)
        tokens = normalized.split()
        found_word = None

        for token in tokens:
            if token in BLOCKED_SINGLE:
                found_word = token
                break

        if not found_word:
            for phrase in BLOCKED_PHRASES:
                if phrase in normalized:
                    found_word = phrase
                    break

        if found_word:
            await log_swear_event(
                message.author.id,
                str(message.author),
                message.channel.id,
                message.channel.name,
                found_word
            )
            try:
                await message.delete()
                await message.channel.send(
                    f"{message.author.mention} Your message was deleted because it contained inappropriate language.",
                    delete_after=10
                )
                mod_log = bot.get_channel(config.get("mod_log_channel"))
                if mod_log:
                    embed = discord.Embed(
                        title="Profanity Filter",
                        description=f"{message.author.mention} ({message.author.id}) had a message deleted in {message.channel.mention}.",
                        color=discord.Color.red(),
                        timestamp=datetime.now(timezone.utc)
                    )
                    embed.add_field(name="Content", value=message.content[:500], inline=False)
                    await mod_log.send(embed=embed)
            except discord.HTTPException as e:
                print(f"Profanity filter error: {e}")
            return

    channel_name = getattr(message.channel, "name", "") or ""
    if channel_name.startswith("training-"):
        # Keep last human activity in RAM so the inactive check needs no history read.
        created = getattr(message, "created_at", None)
        ts = created.timestamp() if created else datetime.now(timezone.utc).timestamp()
        if message.channel.id not in _ticket_activity and len(_ticket_activity) >= 5000:
            _ticket_activity.pop(next(iter(_ticket_activity)), None)
        _ticket_activity[message.channel.id] = (ts, message.author.id)

        instructor_role_ids = [
            v for k in ("training_department_role", "flight_trainer_role",
                         "atc_trainer_role", "ground_crew_trainer_role")
            if (v := config.get(k))
        ]
        has_instructor = any(any(r.id == rid for r in message.author.roles) for rid in instructor_role_ids)
        if has_instructor:
            async with _tickets_lock:
                ticket = tickets_data.get(str(message.channel.id))
                if ticket and ticket.get("status") == "open" and ticket.get("stage") == "training":
                    ticket["last_instructor_ping"] = datetime.now(timezone.utc).isoformat()
                    _mark_tickets_dirty()
            if ticket and ticket.get("status") == "open" and ticket.get("stage") == "training":
                t = training_reminder_tasks.pop(message.channel.id, None)
                if t: t.cancel()

        if message.channel.id in idle_tickets:
            async with _tickets_lock:
                ticket = tickets_data.get(str(message.channel.id))
            # Any creator reply stops the idle timer, whatever the ticket stage is.
            if ticket and message.author.id == ticket.get("user_id"):
                entry = idle_tickets.pop(message.channel.id, None)
                async with _idle_state_lock:
                    idle_state.pop(str(message.channel.id), None)
                    _spawn_task(save_json(IDLE_STATE_FILE, idle_state))
                if entry:
                    entry["task"].cancel()
                    embed = discord.Embed(
                        title="✅ Creator Has Replied",
                        description=(
                            f"{message.author.mention} replied within "
                            f"{_idle_duration_text(entry.get('duration_hours', 24))}. "
                            "This ticket will **not** be automatically closed.\n\n"
                            f"{entry['staff_mention']}, the ticket creator has responded."
                        ),
                        color=discord.Color.green(), timestamp=datetime.now(timezone.utc),
                    )
                    await message.channel.send(embed=embed)

    allowed = config.get("xp_allowed_channels", [])
    if allowed and message.channel.id not in allowed:
        await bot.process_commands(message)
        return
    if message.channel.id in config.get("blacklisted_channels", []):
        await bot.process_commands(message)
        return
    if any(r.id in config.get("blacklisted_roles", []) for r in message.author.roles):
        await bot.process_commands(message)
        return

    on_cooldown = False
    async with _levels_lock:
        user = get_user_data(message.author.id)
        now = datetime.now(timezone.utc).timestamp() * 1000
        if now - user["last_message"] < config["xp_cooldown_ms"]:
            on_cooldown = True
        else:
            base = random.randint(config["xp_per_message_min"], config["xp_per_message_max"])
            multiplier = 1
            for kw, mult in config.get("xp_multiplier_channels", {}).items():
                if kw.lower() in message.channel.name.lower():
                    multiplier = mult
                    break
            for role in message.author.roles:
                if role.name in config.get("xp_multiplier_roles", {}):
                    multiplier *= config["xp_multiplier_roles"][role.name]

            old_level = user["level"]
            user["xp"] += int(base * multiplier)
            user["last_message"] = now
            user["level"] = get_level_from_xp(user["xp"])
            invalidate_rank_cache()
            _mark_levels_dirty()

    if not on_cooldown and user["level"] > old_level:
        await handle_level_up(message.author, message.guild, old_level, user["level"])

    await bot.process_commands(message)


@bot.event
async def on_member_update(before: discord.Member, after: discord.Member):
    if before.name != after.name:
        _invalidate_user_name_cache(after.id)
    before_role_ids = {r.id for r in getattr(before, "roles", [])}
    after_role_ids  = {r.id for r in getattr(after, "roles", [])}
    if before_role_ids != after_role_ids:
        added   = [r.name for r in getattr(after, "roles", []) if r.id not in before_role_ids]
        removed = [r.name for r in getattr(before, "roles", []) if r.id not in after_role_ids]
        actor = await _find_role_change_actor(getattr(after, "guild", None), after)
        await record_role_changes(after, added, removed, actor)
    if not before.premium_since and after.premium_since:
        br_id = config.get("boost_role")
        if br_id:
            br = after.guild.get_role(br_id)
            if br:
                try:    await rate_limited_call(after.add_roles, br)
                except: pass
        bc_id = config.get("boost_channel")
        if bc_id:
            bc = after.guild.get_channel(bc_id)
            if bc:
                await bc.send(f"🎉 {after.mention} has boosted the server! Thank you! 💜")


@bot.event
async def on_user_update(before: discord.User, after: discord.User):
    if before.name != after.name:
        _invalidate_user_name_cache(after.id)


@bot.event
async def on_member_remove(member: discord.Member):
    kicked = await _was_member_kicked(getattr(member, "guild", None), member)
    await record_member_leave(member, kicked)
    async with _tickets_lock:
        open_channels = [
            (member.guild.get_channel(int(cid)), td)
            for cid, td in list(tickets_data.items())
            if td.get("user_id") == member.id and td.get("status") == "open"
            and member.guild.get_channel(int(cid))
        ]
    if not open_channels:
        return
    print(f"⚠️ {member.name} left with {len(open_channels)} open ticket(s)")
    for channel, _ in open_channels:
        embed = discord.Embed(
            title="⚠️ User Left Server",
            description=f"**{member.name}** left. Ticket auto-closes in 30 minutes.",
            color=discord.Color.orange(),
        )
        await channel.send(embed=embed)
        _spawn_task(auto_close_ticket_after_delay(channel, member, 1800))


async def auto_close_ticket_after_delay(channel: discord.TextChannel, member: discord.Member, delay: int) -> None:
    await asyncio.sleep(delay)
    async with _tickets_lock:
        ticket = tickets_data.get(str(channel.id))
    if not ticket or ticket.get("status") != "open":
        return
    try:
        await channel.guild.fetch_member(member.id)
        await channel.send("✅ User rejoined. Ticket stays open.")
        return
    except Exception:
        pass

    embed = discord.Embed(title="🔒 Auto-Closing Ticket",
                          description=f"{member.name} left. Closing automatically.",
                          color=discord.Color.red())
    await channel.send(embed=embed)

    entry = idle_tickets.pop(channel.id, None)
    if entry: entry["task"].cancel()
    await _clear_idle_state(channel.id)

    transcript_path = await build_transcript_file(channel)
    async with _tickets_lock:
        ticket.update({"feedback": "User left the server", "status": "auto_closed",
                       "closed_at": datetime.now(timezone.utc).isoformat()})
        await save_json(TICKETS_FILE, tickets_data)
    await record_ticket_closure(channel.id, "auto_closed")

    if config.get("ticket_log_channel"):
        await send_ticket_log(channel, "User left - auto-closed", transcript_path)
    try: os.remove(transcript_path)
    except Exception: pass

    await process_training_ticket_closure(channel, channel.guild)

    await asyncio.sleep(5)
    try: await channel.delete()
    except Exception as e: print(f"Delete failed: {e}")


# ============================================================================
# SLASH COMMANDS — Setup
# ============================================================================

@bot.tree.command(name="setup_tickets", description="Post the ticket panel in this channel (staff only)")
async def setup_tickets(interaction: discord.Interaction):
    if not _is_staff(interaction):
        await interaction.response.send_message("❌ No permission.", ephemeral=True); return
    embed = discord.Embed(title="Support Ticket System", description="Click below to create a ticket.", color=discord.Color.blue())
    await interaction.channel.send(embed=embed, view=TicketDropdown())
    await interaction.response.send_message("✅ Ticket panel posted.", ephemeral=True)


@bot.tree.command(name="setup_application", description="Post the training panel in this channel (staff only)")
async def setup_application(interaction: discord.Interaction):
    if not _is_staff(interaction):
        await interaction.response.send_message("❌ No permission.", ephemeral=True); return
    embed = discord.Embed(title="Book Training",
                          description="**Flight Training**\n**ATC Training**\n**Ground Crew Training**\n\nYour request will be placed in a **Waiting Room** until a staff member moves it to the appropriate training category.",
                          color=discord.Color.purple())
    await interaction.channel.send(embed=embed, view=ApplicationDropdown())
    await interaction.response.send_message("✅ Training panel posted.", ephemeral=True)


SERVER_ARCHIVE_DIR = "server_archive"
os.makedirs(SERVER_ARCHIVE_DIR, exist_ok=True)

ARCHIVE_SEND_CHANNEL_ID = 1486396905394278510
_archive_pending: dict[str, list[str]] = {}
_archive_lock = asyncio.Lock()


async def flush_archive_logs() -> None:
    """Write buffered server archive lines to their files in one batch."""
    if not _archive_pending:
        return
    async with _archive_lock:
        if not _archive_pending:
            return
        pending = {path: list(lines) for path, lines in _archive_pending.items()}
        _archive_pending.clear()

    def _write():
        failed = {}
        for path, lines in pending.items():
            try:
                os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
                with open(path, "a", encoding="utf-8") as f:
                    f.writelines(lines)
            except OSError as e:
                failed[path] = lines
                print(f"⚠️ Archive write failed for {path}: {e}")
        return failed

    failed = await asyncio.to_thread(_write)
    if failed:
        async with _archive_lock:
            for path, lines in failed.items():
                # Put the failed lines before newer buffered lines to keep order.
                _archive_pending[path] = lines + _archive_pending.get(path, [])


def _sanitize_name(name: str) -> str:
    """Sanitize file/folder names to be OS-safe."""
    return re.sub(r'[<>:"/\\|?*]', '_', name).strip()

async def init_server_archive(guild: discord.Guild):
    """Creates the text-only skeleton of the server."""
    def _create():
        os.makedirs(SERVER_ARCHIVE_DIR, exist_ok=True)
        
        # Loop through categories
        for category in guild.categories:
            cat_name = _sanitize_name(category.name)
            cat_path = os.path.join(SERVER_ARCHIVE_DIR, cat_name)
            os.makedirs(cat_path, exist_ok=True)
            
            # Loop through channels in category
            for channel in category.channels:
                if isinstance(channel, discord.TextChannel):
                    ch_name = _sanitize_name(channel.name)
                    file_path = os.path.join(cat_path, f"{ch_name}.txt")
                    if not os.path.exists(file_path):
                        open(file_path, 'a', encoding='utf-8').close()
                        
        # Loop through channels with no category
        no_cat_path = os.path.join(SERVER_ARCHIVE_DIR, "no_category")
        os.makedirs(no_cat_path, exist_ok=True)
        for channel in guild.channels:
            if isinstance(channel, discord.TextChannel) and channel.category is None:
                ch_name = _sanitize_name(channel.name)
                file_path = os.path.join(no_cat_path, f"{ch_name}.txt")
                if not os.path.exists(file_path):
                    open(file_path, 'a', encoding='utf-8').close()
                    
    await asyncio.to_thread(_create)
    print("📁 Server archive skeleton initialized.")

async def log_to_server_archive(message: discord.Message):
    """Logs every message to the corresponding channel file in the archive."""
    if not message.guild or message.author.bot:
        return

    channel = message.channel
    cat_name = _sanitize_name(channel.category.name) if getattr(channel, 'category', None) else "no_category"
    cat_path = os.path.join(SERVER_ARCHIVE_DIR, cat_name)
    
    # Handle threads vs normal text channels
    if isinstance(channel, discord.Thread):
        parent_name = _sanitize_name(channel.parent.name) if channel.parent else "unknown"
        file_name = f"{parent_name}_{_sanitize_name(channel.name)}.txt"
    else:
        file_name = f"{_sanitize_name(channel.name)}.txt"

    file_path = os.path.join(cat_path, file_name)
    timestamp = message.created_at.strftime("%Y-%m-%d %H:%M:%S")
    
    # Format the message
    content = message.content.replace("\n", " ") # Keep it on one line
    if message.attachments:
        content += " [Attachments: " + ", ".join(a.url for a in message.attachments) + "]"
    if message.embeds:
        content += " [Embed]"
        
    line = f"[{timestamp}] {message.author.name} ({message.author.id}): {content}\n"

    # Keep lines in RAM. flush_archive_logs() writes them in one batch.
    async with _archive_lock:
        _archive_pending.setdefault(file_path, []).append(line)

@tasks.loop(hours=17 * 24)
async def auto_archive_server():
    if _shutdown_flag:
        return
        
    print("📦 Starting automatic server archive (17-day cycle)...")
    await flush_archive_logs()
    
    # 1. Create zip
    zip_base = f"server_archive_backup_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
    def _zip():
        return shutil.make_archive(zip_base, 'zip', SERVER_ARCHIVE_DIR)
        
    try:
        zip_path = await asyncio.to_thread(_zip)
        
        # 2. Send to channel silently
        target_channel = bot.get_channel(ARCHIVE_SEND_CHANNEL_ID)
        if target_channel:
            await target_channel.send(file=discord.File(zip_path))
            print(f"✅ Archive sent successfully: {zip_path}")
        else:
            print(f"❌ Could not find archive channel {ARCHIVE_SEND_CHANNEL_ID}")
            
        # 3. Cleanup (delete zip and truncate txt files so we start fresh)
        def _cleanup():
            try: os.remove(zip_path)
            except: pass
            
            # Delete all .txt files but keep the folder structure
            for root, dirs, files in os.walk(SERVER_ARCHIVE_DIR):
                for file in files:
                    if file.endswith(".txt"):
                        os.remove(os.path.join(root, file))
                        
        await asyncio.to_thread(_cleanup)
        print("🧹 Archive cleaned up, ready for next 17-day cycle.")
        
    except Exception as e:
        print(f"❌ Auto-archive failed: {e}")

@auto_archive_server.before_loop
async def before_auto_archive():
    await bot.wait_until_ready()
    

 
   
# NOTE: format_price() and log_shop_transaction() are defined further down this
# file. That is safe because Python looks these names up when the command runs.
@bot.tree.command(name="addpoints", description="Add XP to a user (Admin only)")
@app_commands.describe(member="Target user", amount="Amount of XP to add (negative to subtract)")
async def addpoints(interaction: discord.Interaction, member: discord.Member, amount: int):
    if not _has_unrestricted_command_role(interaction.user) and not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("Admin only.", ephemeral=True)
        return

    async with _levels_lock:
        user_data = get_user_data(member.id)
        before = user_data["xp"]
        if amount < 0 and before + amount < 0:
            await interaction.response.send_message(
                "Resulting XP would be negative.", ephemeral=True
            )
            return
        user_data["xp"] += amount
        user_data["level"] = get_level_from_xp(user_data["xp"])
        after = user_data["xp"]
        invalidate_rank_cache()
        await save_json(LEVELS_FILE, levels_data)

    txn_id = f"adj_{int(datetime.now(timezone.utc).timestamp() * 1000)}"
    
    await log_shop_transaction(member, {
        "transaction_id":     txn_id,
        "timestamp":          datetime.now(timezone.utc).isoformat(),
        "user_id":            member.id,
        "username":           str(member),
        "display_name":       member.display_name,
        "discriminator":      member.discriminator,
        "avatar_url":         str(member.avatar.url) if member.avatar else None,
        "account_created_at": member.created_at.isoformat() if member.created_at else None,
        "guild_id":           interaction.guild.id,
        "guild_name":         interaction.guild.name,
        "action":             "adjustment",
        "currency":           "xp",
        "item_id":            "admin_adjustment",
        "item_name":          "Admin Adjustment",
        "price":              amount,
        "balance_before":     before,
        "balance_after":      after,
    })

    await interaction.response.send_message(
        f"Updated {member.mention}. New XP balance: **{format_price(after)} xp**.",
        ephemeral=True,
    )

# ============================================================================
# MARKETPLACE / SHOP SYSTEM
# ============================================================================

SHOP_DATA_FILE      = f"{DATA_DIR}/shop_data.json"
SHOP_ITEMS_FILE     = f"{DATA_DIR}/shop_items.json"
SHOP_LOG_CHANNEL_ID = 1470026792516452456
MAX_SHOP_TRANSACTIONS = 5000

DEFAULT_SHOP_ITEMS = {
    "ryanair": {
        "display_name": "Ryanair",
        "description": "Ryanair in-flight services",
        "items": {
            "one_time_boarding": {"name": "One Time Early Boarding/Check-in", "price": 1000},
            "forever_boarding":  {"name": "Forever Boarding/Check-in",         "price": 25000},
            "lounge_one_time":   {"name": "Lounge One Time",                   "price": 1000},
            "ife_one_time":      {"name": "IFE One Time",                      "price": 2000},
            "ife_forever":       {"name": "IFE Forever",                       "price": 50000},
            "charter_flight":    {"name": "Charter Flight",                    "price": 100000},
            "lounger_forever":   {"name": "Lounger Forever",                   "price": 160000},
        }
    }
}

shop_data = _load_json_sync(SHOP_DATA_FILE, {"users": {}, "transactions": []})
shop_items_data = _load_json_sync(SHOP_ITEMS_FILE, DEFAULT_SHOP_ITEMS)


def format_price(price: int) -> str:
    return f"{price:,}"


def get_shop_user(user_id: int) -> dict:
    uid = str(user_id)
    if uid not in shop_data["users"]:
        shop_data["users"][uid] = {"user_id": user_id, "purchases": []}
    shop_data["users"][uid].pop("balance", None)
    return shop_data["users"][uid]


async def get_xp_rank(user_id: int) -> int | None:
    await get_ranked_users()
    return _rank_cache["ranks"].get(str(user_id))


async def _archive_old_transactions(old_txns: list) -> None:
    """Archives old transactions to prevent the shop_data.json from lagging."""
    if not old_txns:
        return
    archive_name = f"shop_txns_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.json"
    archive_path = os.path.join(LOG_ARCHIVE_DIR, archive_name)
    await asyncio.to_thread(_save_json_sync, archive_path, {"transactions": old_txns})
    print(f"📦 Archived {len(old_txns)} old shop transactions to {archive_name}")


async def log_shop_transaction(user: discord.Member, transaction: dict) -> None:
    ch = bot.get_channel(SHOP_LOG_CHANNEL_ID)
    if not ch:
        return
    embed = discord.Embed(
        title="Transaction Log",
        color=discord.Color.dark_gray(),
        timestamp=datetime.now(timezone.utc),
    )
    embed.add_field(name="Transaction ID", value=f"`{transaction['transaction_id']}`", inline=False)
    embed.add_field(name="User",           value=f"{transaction['username']} (`{transaction['user_id']}`)", inline=True)
    embed.add_field(name="Display Name",   value=transaction["display_name"], inline=True)
    embed.add_field(name="Action",         value=transaction["action"],       inline=True)
    embed.add_field(name="Airline",        value=transaction.get("airline_name", "N/A"), inline=True)
    embed.add_field(name="Item",           value=transaction["item_name"],    inline=True)
    embed.add_field(name="Price",          value=f"{format_price(transaction['price'])} xp", inline=True)
    embed.add_field(name="Balance Before", value=f"{format_price(transaction['balance_before'])} xp", inline=True)
    embed.add_field(name="Balance After",  value=f"{format_price(transaction['balance_after'])} xp",  inline=True)
    embed.add_field(name="Guild",          value=f"{transaction['guild_name']} (`{transaction['guild_id']}`)", inline=False)
    embed.set_footer(text="Logged for analytics and record-keeping.")
    try:
        await ch.send(embed=embed)
    except discord.HTTPException as e:
        print(f"⚠️ Failed to log transaction: {e}")


async def log_shop_admin_action(interaction: discord.Interaction, action: str, details: str) -> None:
    ch = bot.get_channel(SHOP_LOG_CHANNEL_ID)
    if not ch:
        print(f"Admin action by {interaction.user}: {action} - {details}")
        return
    embed = discord.Embed(title="Marketplace Admin Action", color=discord.Color.red(), timestamp=datetime.now(timezone.utc))
    embed.add_field(name="Admin", value=f"{interaction.user.mention} (`{interaction.user.id}`)", inline=False)
    embed.add_field(name="Action", value=action, inline=False)
    embed.add_field(name="Details", value=details[:1024], inline=False)
    embed.set_footer(text="Logged for analytics and record-keeping.")
    try:
        await ch.send(embed=embed)
    except discord.HTTPException as e:
        print(f"Failed to log admin action: {e}")


async def process_purchase(user: discord.Member, airline_id: str, item_id: str) -> tuple[bool, str]:
    airline = shop_items_data.get(airline_id)
    if not airline:
        return False, "Invalid airline."
    
    item = airline.get("items", {}).get(item_id)
    if not item:
        return False, "Invalid item."

    async with _levels_lock:
        user_data = get_user_data(user.id)
        balance_before = user_data["xp"]

        if balance_before < item["price"]:
            return False, (
                f"Insufficient XP. You need **{format_price(item['price'])} xp** "
                f"but you have **{format_price(balance_before)} xp**."
            )

        user_data["xp"] -= item["price"]
        user_data["level"] = get_level_from_xp(user_data["xp"])
        balance_after = user_data["xp"]
        invalidate_rank_cache()

        shop_user = get_shop_user(user.id)
        txn_id = f"txn_{int(datetime.now(timezone.utc).timestamp() * 1000)}_{user.id}"
        
        shop_user["purchases"].append({
            "transaction_id": txn_id,
            "airline_id": airline_id,
            "item_id":   item_id,
            "item_name": item["name"],
            "price":     item["price"],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })

        transaction = {
            "transaction_id":     txn_id,
            "timestamp":          datetime.now(timezone.utc).isoformat(),
            "user_id":            user.id,
            "username":           str(user),
            "display_name":       user.display_name,
            "discriminator":      user.discriminator,
            "avatar_url":         str(user.avatar.url) if user.avatar else None,
            "account_created_at": user.created_at.isoformat() if user.created_at else None,
            "guild_id":           user.guild.id,
            "guild_name":         user.guild.name,
            "action":             "purchase",
            "currency":           "xp",
            "airline_name":       airline.get("display_name", airline_id),
            "item_id":            item_id,
            "item_name":          item["name"],
            "price":              item["price"],
            "balance_before":     balance_before,
            "balance_after":      balance_after,
        }
        
        # --- PERFORMANCE UPGRADE: Cap transactions and archive old ones ---
        shop_data["transactions"].append(transaction)
        if len(shop_data["transactions"]) > MAX_SHOP_TRANSACTIONS:
            excess = len(shop_data["transactions"]) - MAX_SHOP_TRANSACTIONS
            old_entries = shop_data["transactions"][:excess]
            shop_data["transactions"] = shop_data["transactions"][excess:]
            _spawn_task(_archive_old_transactions(old_entries))

        await save_json(LEVELS_FILE, levels_data)
        await save_json(SHOP_DATA_FILE, shop_data)

    await log_shop_transaction(user, transaction)
    return True, (
        f"Purchased **{item['name']}** from **{airline.get('display_name', airline_id)}** for **{format_price(item['price'])} xp**.\n"
        f"Remaining XP: **{format_price(balance_after)} xp**"
    )


# ─── Marketplace entry view ────────────────────────────────────────────────

_marketplace_panels: list = []


class MarketplaceView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        
        options = []
        for aid, data in shop_items_data.items():
            options.append(
                discord.SelectOption(
                    label=data.get("display_name", aid)[:100],
                    value=aid,
                    description=data.get("description", "View items")[:100]
                )
            )
            
        if not options:
             options.append(discord.SelectOption(label="No airlines available", value="none"))
             
        if len(options) > 25:
            options = options[:25]

        select = discord.ui.Select(
            placeholder="Make a selection",
            options=options,
            min_values=1,
            max_values=1,
            custom_id="marketplace_category_select",
        )
        select.callback = self.select_callback
        self.add_item(select)

        button = discord.ui.Button(
            label="Marketplace Terms Of Service",
            style=discord.ButtonStyle.link,
            url="https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=RDdQw4w9WgXcQ&start_radio=1",
        )
        self.add_item(button)

    @staticmethod
    async def refresh_panels() -> None:
        for message in list(_marketplace_panels):
            try:
                await message.edit(view=MarketplaceView())
            except Exception:
                try:
                    _marketplace_panels.remove(message)
                except ValueError:
                    pass

    async def select_callback(self, interaction: discord.Interaction):
        airline_id = interaction.data["values"][0]
        if airline_id == "none":
            await interaction.response.send_message("No airlines available.", ephemeral=True)
            return
            
        if airline_id not in shop_items_data:
            await interaction.response.send_message("This airline is no longer available. Please use `/marketplace` again.", ephemeral=True)
            return

        airline = shop_items_data[airline_id]
        lines = [
            f"**{item['name']}** : {format_price(item['price'])} xp"
            for item in airline.get("items", {}).values()
        ]
        if not lines:
            lines = ["No items available at this time."]
            
        embed = discord.Embed(
            title=str(airline.get("display_name", airline_id))[:256],
            description="\n\n".join(lines)[:4096],
            color=0xFACC15,
        )
        embed.set_footer(text="All purchases are final. Select an item below to proceed.")
        await interaction.response.send_message(
            embed=embed, view=AirlineShopView(airline_id), ephemeral=True
        )


class AirlineShopView(discord.ui.View):
    def __init__(self, airline_id: str):
        super().__init__(timeout=300)
        self.airline_id = airline_id
        airline = shop_items_data.get(airline_id)
        
        if not airline:
            options = [discord.SelectOption(label="None", value="none")]
        else:
            items = airline.get("items", {})
            options = [
                discord.SelectOption(
                    label=item["name"][:100],
                    value=item_id,
                    description=f"{format_price(item['price'])} xp",
                )
                for item_id, item in items.items()
            ]
            if not options:
                options = [discord.SelectOption(label="No items available", value="none", description="Check back later")]
                
        if len(options) > 25:
            options = options[:25]

        select = discord.ui.Select(
            placeholder="Select an item to purchase",
            options=options,
            min_values=1,
            max_values=1,
        )
        select.callback = self.select_callback
        self.add_item(select)

    async def select_callback(self, interaction: discord.Interaction):
        item_id = interaction.data["values"][0]
        if item_id == "none":
            await interaction.response.send_message("No items available.", ephemeral=True)
            return
            
        airline = shop_items_data.get(self.airline_id)
        if not airline or item_id not in airline.get("items", {}):
            await interaction.response.send_message("This item is no longer available.", ephemeral=True)
            return
            
        item = airline["items"][item_id]
        view = AirlineItemView(self.airline_id, item_id)
        
        embed = discord.Embed(
            title="Confirm Purchase",
            description=f"**{item['name']}**\n\nPrice: **{format_price(item['price'])} xp**",
            color=0xFACC15,
        )
        embed.set_footer(text="All purchases are final.")
        
        await interaction.response.edit_message(embed=embed, view=view)


class AirlineItemView(discord.ui.View):
    def __init__(self, airline_id: str, item_id: str):
        super().__init__(timeout=300)
        self.airline_id = airline_id
        self.item_id = item_id

    @discord.ui.button(label="Purchase", style=discord.ButtonStyle.primary)
    async def buy_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        success, message = await process_purchase(interaction.user, self.airline_id, self.item_id)

        color = discord.Color.green() if success else discord.Color.red()
        title = "Purchase Complete" if success else "Purchase Failed"
        embed = discord.Embed(title=title, description=message, color=color)
        
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @discord.ui.button(label="Back", style=discord.ButtonStyle.secondary)
    async def back_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        airline = shop_items_data.get(self.airline_id)
        if not airline:
            await interaction.response.send_message("This airline is no longer available.", ephemeral=True)
            return
            
        view = AirlineShopView(self.airline_id)
        
        lines = [
            f"**{item['name']}** : {format_price(item['price'])} xp"
            for item in airline.get("items", {}).values()
        ]
        if not lines:
            lines = ["No items available."]
            
        embed = discord.Embed(
            title=str(airline.get("display_name", self.airline_id))[:256],
            description="\n\n".join(lines)[:4096],
            color=0xFACC15,
        )
        embed.set_footer(text="All purchases are final. Select an item below to proceed.")
        
        await interaction.response.edit_message(embed=embed, view=view)


# ─── Admin Panel ──────────────────────────────────────────────────────────

class AddAirlineModal(discord.ui.Modal, title="Add Airline"):
    aid = TextInput(label="Airline ID (e.g., emirates)", placeholder="Lowercase, no spaces", required=True)
    dname = TextInput(label="Display Name (e.g., Emirates)", required=True, max_length=100)
    desc = TextInput(label="Description", required=True)

    async def on_submit(self, interaction: discord.Interaction):
        aid = self.aid.value.lower().strip().replace(" ", "_")
        if not aid:
            await interaction.response.send_message("Airline ID cannot be empty.", ephemeral=True)
            return
        if aid in shop_items_data:
            await interaction.response.send_message("Airline ID already exists.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        shop_items_data[aid] = {"display_name": self.dname.value, "description": self.desc.value, "items": {}}
        await save_json(SHOP_ITEMS_FILE, shop_items_data)
        await MarketplaceView.refresh_panels()
        await log_shop_admin_action(interaction, "Add Airline", f"Added airline `{self.dname.value}` (`{aid}`)")
        await interaction.followup.send(f"Airline `{self.dname.value}` added.", ephemeral=True)


class EditAirlineModal(discord.ui.Modal, title="Edit Airline"):
    aid = TextInput(label="Airline ID", required=True)
    dname = TextInput(label="New Display Name (leave blank to keep)", required=False, max_length=100)
    desc = TextInput(label="New Description (leave blank to keep)", required=False)

    async def on_submit(self, interaction: discord.Interaction):
        aid = self.aid.value.lower().strip().replace(" ", "_")
        if aid not in shop_items_data:
            await interaction.response.send_message("Airline not found.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        airline = shop_items_data[aid]
        if self.dname.value.strip():
            airline["display_name"] = self.dname.value.strip()
        if self.desc.value.strip():
            airline["description"] = self.desc.value.strip()
            
        await save_json(SHOP_ITEMS_FILE, shop_items_data)
        await MarketplaceView.refresh_panels()
        await log_shop_admin_action(interaction, "Edit Airline", f"Edited airline `{aid}`. Display Name: `{airline['display_name']}`, Description: `{airline['description']}`")
        await interaction.followup.send(f"Airline `{aid}` updated.", ephemeral=True)


class RemoveAirlineModal(discord.ui.Modal, title="Remove Airline"):
    aid = TextInput(label="Airline ID", required=True)

    async def on_submit(self, interaction: discord.Interaction):
        aid = self.aid.value.lower().strip().replace(" ", "_")
        if aid not in shop_items_data:
            await interaction.response.send_message("Airline not found.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        dname = shop_items_data[aid].get("display_name", aid)
        del shop_items_data[aid]
        await save_json(SHOP_ITEMS_FILE, shop_items_data)
        await MarketplaceView.refresh_panels()
        await log_shop_admin_action(interaction, "Remove Airline", f"Removed entire airline `{dname}` (`{aid}`)")
        await interaction.followup.send(f"Airline `{dname}` removed.", ephemeral=True)


class AddItemModal(discord.ui.Modal, title="Add Item to Airline"):
    aid = TextInput(label="Airline ID", placeholder="e.g., ryanair", required=True)
    iid = TextInput(label="Item ID", placeholder="e.g., first_class", required=True)
    name = TextInput(label="Item Name", required=True, max_length=100)
    price = TextInput(label="Price (XP)", placeholder="e.g., 5000", required=True)

    async def on_submit(self, interaction: discord.Interaction):
        aid = self.aid.value.lower().strip().replace(" ", "_")
        iid = self.iid.value.lower().strip().replace(" ", "_")
        if aid not in shop_items_data:
            await interaction.response.send_message("Airline ID not found.", ephemeral=True)
            return
        if not iid:
            await interaction.response.send_message("Item ID cannot be empty.", ephemeral=True)
            return
        try:
            price = int(self.price.value)
            if price < 0: raise ValueError
        except ValueError:
            await interaction.response.send_message("Price must be a non-negative integer.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        shop_items_data[aid]["items"][iid] = {"name": self.name.value, "price": price}
        await save_json(SHOP_ITEMS_FILE, shop_items_data)
        await log_shop_admin_action(interaction, "Add Item", f"Added item `{self.name.value}` to `{aid}` for {price} XP")
        await interaction.followup.send(f"Item `{self.name.value}` added to `{aid}`.", ephemeral=True)


class EditItemModal(discord.ui.Modal, title="Edit Item"):
    aid = TextInput(label="Airline ID", required=True)
    iid = TextInput(label="Item ID", required=True)
    name = TextInput(label="New Item Name (leave blank to keep current)", required=False, max_length=100)
    price = TextInput(label="New Price (leave blank to keep current)", required=False)

    async def on_submit(self, interaction: discord.Interaction):
        aid = self.aid.value.lower().strip().replace(" ", "_")
        iid = self.iid.value.lower().strip().replace(" ", "_")
        if aid not in shop_items_data or iid not in shop_items_data[aid]["items"]:
            await interaction.response.send_message("Airline or item not found.", ephemeral=True)
            return
        
        item = shop_items_data[aid]["items"][iid]
        old_name, old_price = item["name"], item["price"]
        new_name = self.name.value.strip() or old_name
        new_price = old_price
        if self.price.value.strip():
            try:
                p = int(self.price.value)
                if p < 0: raise ValueError
                new_price = p
            except ValueError:
                await interaction.response.send_message("Invalid price. Must be a non-negative integer.", ephemeral=True)
                return
        await interaction.response.defer(ephemeral=True)
        item["name"] = new_name
        item["price"] = new_price
        await save_json(SHOP_ITEMS_FILE, shop_items_data)
        await log_shop_admin_action(interaction, "Edit Item", f"Edited item `{iid}` in `{aid}`. Name: `{old_name}` -> `{item['name']}`, Price: `{old_price}` -> `{item['price']}`")
        await interaction.followup.send(f"Item `{iid}` in `{aid}` updated.", ephemeral=True)


class RemoveItemModal(discord.ui.Modal, title="Remove Item"):
    aid = TextInput(label="Airline ID", required=True)
    iid = TextInput(label="Item ID", required=True)

    async def on_submit(self, interaction: discord.Interaction):
        aid = self.aid.value.lower().strip().replace(" ", "_")
        iid = self.iid.value.lower().strip().replace(" ", "_")
        if aid not in shop_items_data or iid not in shop_items_data[aid]["items"]:
            await interaction.response.send_message("Airline or item not found.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        item_name = shop_items_data[aid]["items"][iid]["name"]
        del shop_items_data[aid]["items"][iid]
        await save_json(SHOP_ITEMS_FILE, shop_items_data)
        await log_shop_admin_action(interaction, "Remove Item", f"Removed item `{item_name}` (`{iid}`) from `{aid}`")
        await interaction.followup.send(f"Item `{iid}` removed from `{aid}`.", ephemeral=True)


class AdminPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=300)

    @discord.ui.button(label="Add Airline", style=discord.ButtonStyle.success)
    async def add_airline(self, interaction, button):
        await interaction.response.send_modal(AddAirlineModal())

    @discord.ui.button(label="Edit Airline", style=discord.ButtonStyle.primary)
    async def edit_airline(self, interaction, button):
        await interaction.response.send_modal(EditAirlineModal())

    @discord.ui.button(label="Remove Airline", style=discord.ButtonStyle.danger)
    async def remove_airline(self, interaction, button):
        await interaction.response.send_modal(RemoveAirlineModal())

    @discord.ui.button(label="Add Item", style=discord.ButtonStyle.success)
    async def add_item(self, interaction, button):
        await interaction.response.send_modal(AddItemModal())

    @discord.ui.button(label="Edit Item", style=discord.ButtonStyle.primary)
    async def edit_item(self, interaction, button):
        await interaction.response.send_modal(EditItemModal())

    @discord.ui.button(label="Remove Item", style=discord.ButtonStyle.danger)
    async def remove_item(self, interaction, button):
        await interaction.response.send_modal(RemoveItemModal())

    @discord.ui.button(label="View Config", style=discord.ButtonStyle.secondary)
    async def view_config(self, interaction, button):
        config_str = json.dumps(shop_items_data, indent=2)
        if len(config_str) > 1900:
            config_str = config_str[:1900] + "\n... (truncated)"
        await interaction.response.send_message(f"Current Marketplace Configuration:\n```json\n{config_str}\n```", ephemeral=True)


def _is_marketplace_admin(interaction: discord.Interaction) -> bool:
    if _has_unrestricted_command_role(interaction.user) or interaction.user.guild_permissions.administrator:
        return True
    admin_role_id = config.get("marketplace_admin_role_id")
    return admin_role_id and any(r.id == int(admin_role_id) for r in interaction.user.roles)


@bot.tree.command(name="admin_marketplace_panel", description="Manage the marketplace configuration.")
async def admin_marketplace_panel(interaction: discord.Interaction):
    if not _is_marketplace_admin(interaction):
        await interaction.response.send_message("You don't have permission to use this command.", ephemeral=True)
        return
    embed = discord.Embed(title="Marketplace Admin Panel", description="Use the buttons below to modify the shop.", color=discord.Color.dark_theme())
    await interaction.response.send_message(embed=embed, view=AdminPanelView(), ephemeral=True)


# ─── /marketplace command ─────────────────────────────────────────────────

@bot.tree.command(name="marketplace", description="View the 24FS Marketplace")
async def marketplace(interaction: discord.Interaction):
    is_admin = _has_unrestricted_command_role(interaction.user) or interaction.user.guild_permissions.administrator
    shop_role_id = config.get("marketplace_role_id")
    has_shop_role = _has_unrestricted_command_role(interaction.user) or (
        shop_role_id and any(r.id == int(shop_role_id) for r in interaction.user.roles)
    )

    if not (is_admin or has_shop_role):
        await interaction.response.send_message(
            "You don't have permission to use this command.", ephemeral=True
        )
        return

    embed = discord.Embed(
        title="24FS Marketplace",
        description=(
            "Here you can support our community through donations, purchase server "
            "memberships, buy paid advertisements, and access exclusive services. "
            "Explore everything the marketplace has to offer and help us continue growing!"
        ),
        color=0xFACC15,
    )
    embed.set_image(
        url="https://media.discordapp.net/attachments/1545521113805623326/"
            "1553362405831082025/image.png?ex=6acc16b9&is=6acac539&hm="
            "03aa4a6e1c008986e507718660cb5067ef97e0c0f7e7346627ef6a5ead2235ba"
            "=&=&format=webp&quality=lossless"
    )
    embed.set_footer(text="All Purchases are final & no refunds will be issued.")
    await interaction.response.send_message(embed=embed, view=MarketplaceView())
    try:
        _marketplace_panels.append(await interaction.original_response())
        del _marketplace_panels[:-5]
    except Exception:
        pass


class ProfileView(discord.ui.View):
    def __init__(self, target: discord.Member, xp: int, rank: int | None, purchases: list, tickets_opened: int):
        super().__init__(timeout=120)
        self.target = target
        self.xp = xp
        self.rank = rank
        self.purchases = purchases
        self.tickets_opened = tickets_opened
        self.page = 0
        self.items_per_page = 5
        
        self.total_pages = max(1, (len(self.purchases) + self.items_per_page - 1) // self.items_per_page)
        
        # Calculate total spent on marketplace
        self.total_spent = sum(p.get('price', 0) for p in self.purchases)
        
        # Pre-map airline names for performance
        self.airline_map = {aid: data.get("display_name", aid) for aid, data in shop_items_data.items()}
        
        self.update_buttons()

    def update_buttons(self):
        self.clear_items()
        if self.total_pages > 1:
            prev_btn = discord.ui.Button(
                label="◀ Backward", 
                style=discord.ButtonStyle.secondary, 
                disabled=(self.page == 0)
            )
            prev_btn.callback = self.prev_page
            self.add_item(prev_btn)

            next_btn = discord.ui.Button(
                label="Forward ▶", 
                style=discord.ButtonStyle.secondary, 
                disabled=(self.page >= self.total_pages - 1)
            )
            next_btn.callback = self.next_page
            self.add_item(next_btn)

    def get_embed(self) -> discord.Embed:
        embed = discord.Embed(title=f"Profile — {self.target.display_name}", color=0x2F3136)

        start_idx = self.page * self.items_per_page
        end_idx = start_idx + self.items_per_page
        current_purchases = self.purchases[start_idx:end_idx]

        if current_purchases:
            items_text = ""
            for p in current_purchases:
                airline_name = "Unknown"
                
                # 1. Try getting airline by airline_id (for new purchases)
                airline_id = p.get('airline_id')
                if airline_id and airline_id in self.airline_map:
                    airline_name = self.airline_map[airline_id]
                else:
                    # 2. Fallback for old purchases: search by item_id
                    item_id = p.get('item_id')
                    if item_id:
                        for aid, data in shop_items_data.items():
                            if item_id in data.get("items", {}):
                                airline_name = data.get("display_name", aid)
                                break
                    else:
                        # 3. Final fallback: search by item_name
                        item_name = p.get('item_name')
                        for aid, data in shop_items_data.items():
                            for iid, item in data.get("items", {}).items():
                                if item["name"] == item_name:
                                    airline_name = data.get("display_name", aid)
                                    break

                items_text += f"**Airline:** {airline_name}\n"
                items_text += f"**Item:** {p['item_name']} ({format_price(p['price'])} xp)\n"
                items_text += f"*ID: `{p.get('transaction_id', 'N/A')}`*\n\n"
            embed.add_field(name="Items Bought", value=items_text.strip()[:1024], inline=False)
        else:
            embed.add_field(name="Items Bought", value="None", inline=False)

        # Member Since
        if self.target.joined_at:
            joined_str = self.target.joined_at.strftime("%Y-%m-%d")
        else:
            joined_str = "Unknown"

        embed.add_field(name="Bank Balance",     value=f"{format_price(self.xp)} xp", inline=True)
        embed.add_field(name="Leaderboard Rank", value=f"#{self.rank}" if self.rank else "Unranked", inline=True)
        embed.add_field(name="Member Since",     value=joined_str, inline=True)
        
        embed.add_field(name="XP Spent on Marketplace", value=f"{format_price(self.total_spent)} xp", inline=True)
        embed.add_field(name="Training Tickets Opened", value=str(self.tickets_opened), inline=True)
        
        if self.total_pages > 1:
            embed.set_footer(text=f"Page {self.page + 1} of {self.total_pages}")
            
        return embed

    async def prev_page(self, interaction: discord.Interaction):
        self.page -= 1
        self.update_buttons()
        await interaction.response.edit_message(embed=self.get_embed(), view=self)

    async def next_page(self, interaction: discord.Interaction):
        self.page += 1
        self.update_buttons()
        await interaction.response.edit_message(embed=self.get_embed(), view=self)
  

    
# ─── /profile command ─────────────────────────────────────────────────────

@bot.tree.command(name="profile", description="View your profile")
async def profile(interaction: discord.Interaction):
    async with _levels_lock:
        user_data = get_user_data(interaction.user.id)
        xp = user_data["xp"]
        purchases = list(get_shop_user(interaction.user.id)["purchases"])
    
    rank = await get_xp_rank(interaction.user.id)

    # Ticket counts come from the copy kept in RAM.
    tickets_opened = user_tickets_data.get(str(interaction.user.id), {}).get("counts", {}).get("total", 0)

    view = ProfileView(interaction.user, xp, rank, purchases, tickets_opened)
    embed = view.get_embed()
    embed.insert_field_at(0, name="Server Name", value=interaction.guild.name, inline=False)
    await interaction.response.send_message(embed=embed, view=view, ephemeral=True)


# ─── /viewprofile command ─────────────────────────────────────────────────

@bot.tree.command(name="viewprofile", description="View a user's profile (Marketplace Admin only)")
@app_commands.describe(member="The user whose profile you want to inspect")
async def viewprofile(interaction: discord.Interaction, member: discord.Member):
    if not _is_marketplace_admin(interaction):
        await interaction.response.send_message(
            "You don't have permission to use this command.", ephemeral=True
        )
        return

    async with _levels_lock:
        user_data = get_user_data(member.id)
        xp = user_data["xp"]
        purchases = list(get_shop_user(member.id)["purchases"])
    
    rank = await get_xp_rank(member.id)

    # Ticket counts come from the copy kept in RAM.
    tickets_opened = user_tickets_data.get(str(member.id), {}).get("counts", {}).get("total", 0)

    view = ProfileView(member, xp, rank, purchases, tickets_opened)
    embed = view.get_embed()
    embed.insert_field_at(0, name="Server Name", value=interaction.guild.name, inline=False)
    embed.set_footer(text=f"Inspected by {interaction.user.display_name}" + (f" | Page {view.page + 1}/{view.total_pages}" if view.total_pages > 1 else ""))
    
    await interaction.response.send_message(embed=embed, view=view, ephemeral=True)



# ============================================================================
# SLASH COMMANDS — Config
# ============================================================================

@bot.tree.command(name="ticket_config", description="Configure the ticket system (Admin only)")
@app_commands.describe(log_channel="Channel for logs", staff_role="Role that can close tickets")
async def ticket_config(interaction: discord.Interaction,
                        log_channel: discord.TextChannel | None = None,
                        staff_role: discord.Role | None = None):
    if not _has_unrestricted_command_role(interaction.user) and not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("❌ Admin only.", ephemeral=True); return
    changed = []
    if log_channel: config["ticket_log_channel"] = log_channel.id; changed.append(f"Log channel → {log_channel.mention}")
    if staff_role:  config["ticket_staff_role"]  = staff_role.id;  changed.append(f"Staff role → {staff_role.mention}")
    if changed:
        await asyncio.to_thread(_save_json_sync, CONFIG_FILE, config)
        await log_config_change(interaction.user, "ticket_config", changed, interaction.guild)
        embed = discord.Embed(title="✅ Ticket Config Updated", description="\n".join(changed), color=discord.Color.green())
    else:
        lc = interaction.guild.get_channel(config.get("ticket_log_channel") or 0)
        sr = interaction.guild.get_role(config.get("ticket_staff_role") or 0)
        embed = discord.Embed(title="Current Ticket Config", color=discord.Color.blurple())
        embed.add_field(name="Log Channel", value=lc.mention if lc else "Not set", inline=False)
        embed.add_field(name="Staff Role",  value=sr.mention if sr else "Not set", inline=False)
    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name="modconfig", description="Configure moderation and shop settings (Admin only)")
async def modconfig(interaction: discord.Interaction,
                    mod_log_channel: discord.TextChannel | None = None,
                    mod_role: discord.Role | None = None,
                    shop_role: discord.Role | None = None,
                    shop_admin_role: discord.Role | None = None):
    if not _has_unrestricted_command_role(interaction.user) and not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("❌ Admin only.", ephemeral=True); return
    
    changed = []
    if mod_log_channel: 
        config["mod_log_channel"] = mod_log_channel.id
        changed.append(f"Mod log → {mod_log_channel.mention}")
    if mod_role:        
        config["mod_role"] = mod_role.id
        changed.append(f"Mod role → {mod_role.mention}")
    if shop_role:
        config["marketplace_role_id"] = shop_role.id
        changed.append(f"Shop Access Role → {shop_role.mention}")
    if shop_admin_role:
        config["marketplace_admin_role_id"] = shop_admin_role.id
        changed.append(f"Shop Admin Role → {shop_admin_role.mention}")

    if changed:
        await asyncio.to_thread(_save_json_sync, CONFIG_FILE, config)
        await log_config_change(interaction.user, "modconfig", changed, interaction.guild)
        embed = discord.Embed(title="✅ Config Updated", description="\n".join(changed), color=discord.Color.green())
    else:
        lc = interaction.guild.get_channel(config.get("mod_log_channel") or 0)
        mr = interaction.guild.get_role(config.get("mod_role") or 0)
        sr = interaction.guild.get_role(config.get("marketplace_role_id") or 0)
        sar = interaction.guild.get_role(config.get("marketplace_admin_role_id") or 0)
        
        embed = discord.Embed(title="Current Config", color=discord.Color.blurple())
        embed.add_field(name="Mod Log Channel", value=lc.mention if lc else "Not set", inline=False)
        embed.add_field(name="Mod Role", value=mr.mention if mr else "Admins only", inline=False)
        embed.add_field(name="Marketplace Access Role", value=sr.mention if sr else "Not set", inline=False)
        embed.add_field(name="Marketplace Admin Role", value=sar.mention if sar else "Not set", inline=False)
        
    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name="welcomeconfig", description="Configure simple welcome (Admin only)")
async def welcomeconfig(interaction: discord.Interaction,
                        channel: discord.TextChannel | None = None,
                        image_url: str | None = None):
    if not _has_unrestricted_command_role(interaction.user) and not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("❌ Admin only.", ephemeral=True); return
    changed = []
    if channel:   config["simple_welcome_channel"] = channel.id;   changed.append(f"Channel → {channel.mention}")
    if image_url: config["welcome_image_url"]       = image_url;   changed.append("Image URL updated")
    if changed:
        await asyncio.to_thread(_save_json_sync, CONFIG_FILE, config)
        await log_config_change(interaction.user, "welcomeconfig", changed, interaction.guild)
        embed = discord.Embed(title="✅ Welcome Config Updated", description="\n".join(changed), color=discord.Color.green())
    else:
        wc  = interaction.guild.get_channel(config.get("simple_welcome_channel") or 0)
        url = config.get("welcome_image_url")
        embed = discord.Embed(title="Current Welcome Config", color=discord.Color.blurple())
        embed.add_field(name="Channel",   value=wc.mention if wc else "Not set", inline=False)
        embed.add_field(name="Image URL", value=url or "Not set", inline=False)
        if url: embed.set_image(url=url)
    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name="trainingconfig", description="Configure training roles/categories (Admin only)")
async def trainingconfig(
    interaction: discord.Interaction,
    training_department:  discord.Role | None = None,
    flight_trainer:       discord.Role | None = None,
    atc_trainer:          discord.Role | None = None,
    ground_crew_trainer:  discord.Role | None = None,
    flight_student:       discord.Role | None = None,
    atc_student:          discord.Role | None = None,
    ground_crew_student:  discord.Role | None = None,
    flight_category:      discord.CategoryChannel | None = None,
    atc_category:         discord.CategoryChannel | None = None,
    ground_crew_category: discord.CategoryChannel | None = None,
    waiting_room_category: discord.CategoryChannel | None = None,
    junior_instructor_role: discord.Role | None = None,
    standard_instructor_role: discord.Role | None = None,
    senior_instructor_role: discord.Role | None = None,
    elite_senior_instructor_role: discord.Role | None = None,
    marketing_department_role: discord.Role | None = None,
):
    if not _has_unrestricted_command_role(interaction.user) and not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("❌ Admin only.", ephemeral=True); return
    changed = []
    pairs = [
        (training_department,  "training_department_role",        lambda r: f"Training Dept → {r.mention}"),
        (flight_trainer,       "flight_trainer_role",             lambda r: f"Flight Trainer → {r.mention}"),
        (atc_trainer,          "atc_trainer_role",                lambda r: f"ATC Trainer → {r.mention}"),
        (ground_crew_trainer,  "ground_crew_trainer_role",        lambda r: f"Ground Trainer → {r.mention}"),
        (flight_student,       "flight_training_student_role",    lambda r: f"Flight Student → {r.mention}"),
        (atc_student,          "atc_training_student_role",       lambda r: f"ATC Student → {r.mention}"),
        (ground_crew_student,  "ground_crew_training_student_role", lambda r: f"Ground Student → {r.mention}"),
        (junior_instructor_role,     "junior_instructor_role",     lambda r: f"Junior Instructor → {r.mention}"),
        (standard_instructor_role,   "standard_instructor_role",   lambda r: f"Standard Instructor → {r.mention}"),
        (senior_instructor_role,     "senior_instructor_role",     lambda r: f"Senior Instructor → {r.mention}"),
        (elite_senior_instructor_role, "elite_senior_instructor_role", lambda r: f"Elite Senior Instructor → {r.mention}"),
        (marketing_department_role,   "marketing_department_role",   lambda r: f"Marketing Dept → {r.mention}"),
    ]
    for val, key, label in pairs:
        if val: config[key] = val.id; changed.append(label(val))
    if flight_category:      config["flight_training_category"]      = flight_category.id;      changed.append(f"Flight Cat → {flight_category.name}")
    if atc_category:         config["atc_training_category"]         = atc_category.id;         changed.append(f"ATC Cat → {atc_category.name}")
    if ground_crew_category: config["ground_crew_training_category"] = ground_crew_category.id; changed.append(f"Ground Cat → {ground_crew_category.name}")
    if waiting_room_category:
        config["waiting_room_category"] = waiting_room_category.id
        changed.append(f"Waiting Room → {waiting_room_category.name}")

    if changed:
        await asyncio.to_thread(_save_json_sync, CONFIG_FILE, config)
        await log_config_change(interaction.user, "trainingconfig", changed, interaction.guild)
        embed = discord.Embed(title="✅ Training Config Updated", description="\n".join(changed), color=discord.Color.green())
    else:
        def r(k): rl = interaction.guild.get_role(config.get(k) or 0); return rl.mention if rl else "Not set"
        def c(k): ch = interaction.guild.get_channel(config.get(k) or 0); return ch.name if ch else "Auto-create"
        embed = discord.Embed(title="Current Training Config", color=discord.Color.blurple())
        embed.add_field(name="Training Dept",   value=r("training_department_role"))
        embed.add_field(name="Flight Trainer",  value=r("flight_trainer_role"))
        embed.add_field(name="ATC Trainer",     value=r("atc_trainer_role"))
        embed.add_field(name="Ground Trainer",  value=r("ground_crew_trainer_role"))
        embed.add_field(name="Flight Student",  value=r("flight_training_student_role"))
        embed.add_field(name="ATC Student",     value=r("atc_training_student_role"))
        embed.add_field(name="Ground Student",  value=r("ground_crew_training_student_role"))
        embed.add_field(name="Flight Category", value=c("flight_training_category"))
        embed.add_field(name="ATC Category",    value=c("atc_training_category"))
        embed.add_field(name="Ground Category", value=c("ground_crew_training_category"))
        embed.add_field(name="Waiting Room",    value=c("waiting_room_category"))
        embed.add_field(name="Junior Instructor", value=r("junior_instructor_role"), inline=True)
        embed.add_field(name="Standard Instructor", value=r("standard_instructor_role"), inline=True)
        embed.add_field(name="Senior Instructor",    value=r("senior_instructor_role"), inline=True)
        embed.add_field(name="Elite Senior Instructor", value=r("elite_senior_instructor_role"), inline=True)
        embed.add_field(name="Marketing Dept", value=r("marketing_department_role"), inline=True)

    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name="config", description="View bot config (Admin only)")
@app_commands.checks.has_permissions(administrator=True)
async def show_config(interaction: discord.Interaction):
    embed = discord.Embed(title="Bot Configuration", color=discord.Color.blue())
    embed.add_field(name="XP Range",  value=f"{config['xp_per_message_min']}–{config['xp_per_message_max']}", inline=True)
    embed.add_field(name="Cooldown",  value=f"{config['xp_cooldown_ms']} ms", inline=True)
    embed.add_field(name="Level Mode",value=config["level_up_mode"], inline=True)
    uptime = datetime.now(timezone.utc) - bot.flight_start_time
    embed.add_field(name="Uptime",    value=str(uptime).split(".")[0], inline=True)
    embed.add_field(name="Flight Cache", value=bot.db._cache.stats(), inline=False)
    await interaction.response.send_message(embed=embed, ephemeral=True)


# ============================================================================
# SLASH COMMANDS — Leveling
# ============================================================================

@bot.tree.command(name="rank", description="Check your rank")
async def rank(interaction: discord.Interaction, member: discord.Member | None = None):
    target   = member or interaction.user
    async with _levels_lock:
        data     = get_user_data(target.id)
        level    = data["level"]
        total_xp = data["xp"]
    used_xp  = total_xp_for_level(level)
    current  = total_xp - used_xp
    needed   = calculate_xp_for_level(level + 1)
    embed = discord.Embed(title=f"{target.name}'s Rank", color=discord.Color.purple())
    embed.set_thumbnail(url=target.avatar.url if target.avatar else target.default_avatar.url)
    embed.add_field(name="Level",    value=level)
    embed.add_field(name="Total XP", value=f"{total_xp:,}")
    embed.add_field(name="Progress", value=f"{current}/{needed} XP", inline=False)
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="leaderboard", description="View XP leaderboard")
async def leaderboard(interaction: discord.Interaction):
    await interaction.response.defer()
    top = (await get_ranked_users())[:10]
    embed = discord.Embed(title="Leaderboard", color=discord.Color.gold())
    for i, (uid, data) in enumerate(top, 1):
        name = await _get_user_name(uid)
        if name is None:
            continue
        embed.add_field(name=f"{i}. {name}", value=f"Level {data['level']} • {data['xp']:,} XP", inline=False)
    await interaction.followup.send(embed=embed)


@bot.tree.command(name="setlevel", description="Set a user's level (Admin only)")
@app_commands.checks.has_permissions(administrator=True)
async def setlevel(interaction: discord.Interaction, member: discord.Member, level: int):
    await interaction.response.defer(ephemeral=True)
    if not 0 <= level <= 500:
        await interaction.followup.send("❌ Level must be 0–500.", ephemeral=True); return
    async with _levels_lock:
        data = get_user_data(member.id)
        if level <= 0:
            data["xp"] = 0; data["level"] = 0
        else:
            data["xp"]    = total_xp_for_level(level)
            data["level"] = level
        invalidate_rank_cache()
        await save_json(LEVELS_FILE, levels_data)
    await interaction.followup.send(f"✅ Set {member.mention} to level {level}.", ephemeral=True)


# ============================================================================
# SLASH COMMANDS — Moderation
# ============================================================================

async def send_mod_log(guild: discord.Guild, action: str, moderator: discord.Member, target: discord.User, reason: str) -> None:
    lcid = config.get("mod_log_channel")
    if not lcid: return
    lc = guild.get_channel(lcid)
    if not lc: return
    colours = {"warn": discord.Color.orange(), "kick": discord.Color.red(),
                "ban":  discord.Color.dark_red(), "unban": discord.Color.green(),
                "timeout": discord.Color.dark_orange()}
    embed = discord.Embed(title=f"🔨 {action.upper()}", color=colours.get(action.lower(), discord.Color.blue()),
                          timestamp=datetime.now(timezone.utc))
    embed.add_field(name="User",      value=f"{target.mention} ({target.id})", inline=True)
    embed.add_field(name="Moderator", value=moderator.mention, inline=True)
    embed.add_field(name="Reason",    value=(reason or "No reason")[:1024], inline=False)
    await lc.send(embed=embed)


@bot.tree.command(name="timeout", description="Timeout a user so they cannot send messages (Moderator only)")
async def timeout_user(interaction: discord.Interaction, member: discord.Member,
                       duration_minutes: app_commands.Range[int, 1, 40320],
                       reason: str = "No reason"):
    if not _is_moderator(interaction):
        await interaction.response.send_message("❌ No permission.", ephemeral=True); return
    if member.guild_permissions.administrator or _member_is_moderator(member):
        await interaction.response.send_message("❌ Cannot timeout staff.", ephemeral=True); return
    try:
        await rate_limited_call(
            member.timeout, timedelta(minutes=duration_minutes),
            reason=f"{reason} | By: {interaction.user}",
        )
    except Exception as e:
        await interaction.response.send_message(f"❌ Error: {e}", ephemeral=True); return
    await log_mod_action(
        "timeout", interaction.user, member, reason,
        details={"duration_minutes": duration_minutes},
        guild=interaction.guild,
    )
    await send_mod_log(interaction.guild, "timeout", interaction.user, member,
                       f"{reason} ({duration_minutes} min)")
    embed = discord.Embed(
        title="✅ User Timed Out",
        description=f"{member.mention} timed out for {duration_minutes} minute(s).",
        color=discord.Color.orange(),
    )
    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name="warn", description="Warn a user (Moderator only)")
async def warn(interaction: discord.Interaction, member: discord.Member, reason: str = "No reason provided"):
    if not _is_moderator(interaction):
        await interaction.response.send_message("❌ No permission.", ephemeral=True); return
    if member.guild_permissions.administrator or _member_is_moderator(member):
        await interaction.response.send_message("❌ Cannot warn staff.", ephemeral=True); return
    uid = str(member.id)
    async with _warnings_lock:
        if uid not in warnings_data: warnings_data[uid] = []
        warnings_data[uid].append({
            "moderator_id": interaction.user.id, "moderator_name": str(interaction.user),
            "reason": reason, "timestamp": datetime.now(timezone.utc).isoformat(),
        })
        await save_json(WARNINGS_FILE, warnings_data)
        count = len(warnings_data[uid])
    try: await member.send(f"⚠️ You were warned in {interaction.guild.name}\nReason: {reason}\nTotal warnings: {count}")
    except: pass
    await send_mod_log(interaction.guild, "warn", interaction.user, member, reason)
    embed = discord.Embed(title="✅ User Warned", description=f"{member.mention} warned. Total: {count}", color=discord.Color.orange())
    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name="kick", description="Kick a user (Moderator only)")
async def kick(interaction: discord.Interaction, member: discord.Member, reason: str = "No reason"):
    if not _is_moderator(interaction):
        await interaction.response.send_message("❌ No permission.", ephemeral=True); return
    if member.guild_permissions.administrator or _member_is_moderator(member):
        await interaction.response.send_message("❌ Cannot kick staff.", ephemeral=True); return
    try: await member.send(f"👢 You were kicked from {interaction.guild.name}\nReason: {reason}")
    except: pass
    await rate_limited_call(member.kick, reason=f"{reason} | By: {interaction.user}")
    await log_mod_action("kick", interaction.user, member, reason, guild=interaction.guild)
    await send_mod_log(interaction.guild, "kick", interaction.user, member, reason)
    embed = discord.Embed(title="✅ User Kicked", description=f"{member.mention} kicked.", color=discord.Color.red())
    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name="ban", description="Ban a user (Moderator only)")
async def ban(interaction: discord.Interaction, member: discord.Member, reason: str = "No reason", delete_days: int = 0):
    if not _is_moderator(interaction):
        await interaction.response.send_message("❌ No permission.", ephemeral=True); return
    if member.guild_permissions.administrator or _member_is_moderator(member):
        await interaction.response.send_message("❌ Cannot ban staff.", ephemeral=True); return
    delete_days = max(0, min(7, delete_days))
    try: await member.send(f"🔨 You were banned from {interaction.guild.name}\nReason: {reason}")
    except: pass
    await rate_limited_call(member.ban, reason=f"{reason} | By: {interaction.user}", delete_message_days=delete_days)
    await log_mod_action("ban", interaction.user, member, reason,
                         details={"delete_message_days": delete_days}, guild=interaction.guild)
    await send_mod_log(interaction.guild, "ban", interaction.user, member, reason)
    embed = discord.Embed(title="✅ User Banned", description=f"{member.mention} banned.", color=discord.Color.dark_red())
    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name="unban", description="Unban a user (Moderator only)")
async def unban(interaction: discord.Interaction, user_id: str, reason: str = "No reason"):
    if not _is_moderator(interaction):
        await interaction.response.send_message("❌ No permission.", ephemeral=True); return
    try:
        uid = int(user_id)
        user = await _get_or_fetch_user(uid)
        if user is None:
            raise ValueError("unknown user")
        await rate_limited_call(interaction.guild.unban, user, reason=f"{reason} | By: {interaction.user}")
        await log_mod_action("unban", interaction.user, user, reason, guild=interaction.guild)
        await send_mod_log(interaction.guild, "unban", interaction.user, user, reason)
        embed = discord.Embed(title="✅ User Unbanned", description=f"{user.mention} unbanned.", color=discord.Color.green())
        await interaction.response.send_message(embed=embed, ephemeral=True)
    except ValueError:
        await interaction.response.send_message("❌ Invalid user ID. Please provide a numeric ID.", ephemeral=True)
    except Exception as e:
        await interaction.response.send_message(f"❌ Error: {e}", ephemeral=True)


@bot.tree.command(name="warnings", description="View a user's warnings (Moderator only)")
async def warnings_cmd(interaction: discord.Interaction, member: discord.Member):
    if not _is_moderator(interaction):
        await interaction.response.send_message("❌ No permission.", ephemeral=True); return
    async with _warnings_lock:
        ws = warnings_data.get(str(member.id), [])
    if not ws:
        await interaction.response.send_message(f"{member.mention} has no warnings.", ephemeral=True); return
    embed = discord.Embed(title=f"Warnings for {member.name}", description=f"Total: {len(ws)}", color=discord.Color.orange())
    for i, w in enumerate(ws[-5:], 1):
        ts = datetime.fromisoformat(w["timestamp"]).strftime("%Y-%m-%d %H:%M")
        embed.add_field(name=f"#{i}", value=f"By: {w['moderator_name']}\nReason: {w['reason']}\nDate: {ts}"[:1024], inline=False)
    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name="clearwarns", description="Clear all warnings for a user (Moderator only)")
async def clearwarns(interaction: discord.Interaction, member: discord.Member):
    if not _is_moderator(interaction):
        await interaction.response.send_message("❌ No permission.", ephemeral=True); return
    uid = str(member.id)
    async with _warnings_lock:
        if uid not in warnings_data or not warnings_data[uid]:
            await interaction.response.send_message(f"{member.mention} has no warnings.", ephemeral=True); return
        count = len(warnings_data[uid])
        warnings_data[uid] = []
        await save_json(WARNINGS_FILE, warnings_data)
    embed = discord.Embed(title="✅ Warnings Cleared", description=f"Cleared {count} for {member.mention}", color=discord.Color.green())
    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name="modhistory", description="View moderation and member history for a user (restricted role only)")
async def modhistory(interaction: discord.Interaction, member: discord.Member):
    if not _can_view_mod_history(interaction.user):
        await interaction.response.send_message("❌ No permission.", ephemeral=True); return
    uid = str(member.id)
    actions = [a for a in mod_actions_data.get("actions", []) if str(a.get("target_id")) == uid]
    history = member_history_data.get(uid, {}) if isinstance(member_history_data.get(uid), dict) else {}
    embed = discord.Embed(
        title=f"Moderation history for {member.name}",
        description=f"User: {member.mention} ({member.id})",
        color=discord.Color.blurple(),
    )
    if actions:
        lines = []
        for a in actions[-10:]:
            ts = str(a.get("timestamp", ""))[:16].replace("T", " ")
            lines.append(
                f"{ts} — **{a.get('action')}** by {a.get('moderator_name')}: {a.get('reason') or 'No reason'}"
            )
        embed.add_field(name="Actions", value="\n".join(lines)[:1024], inline=False)
    else:
        embed.add_field(name="Actions", value="None", inline=False)
    joins = history.get("joins", [])
    leaves = history.get("leaves", [])
    if joins:
        last = joins[-1]
        flags = ", ".join(last.get("risk_flags") or []) or "none"
        embed.add_field(
            name="Last join",
            value=(f"{str(last.get('at', ''))[:16].replace('T', ' ')} UTC\n"
                   f"Invite: {last.get('invite') or 'unknown'}\n"
                   f"Account age: {last.get('account_age_days')} days\n"
                   f"Risk flags: {flags}")[:1024],
            inline=False,
        )
    if joins or leaves:
        embed.add_field(name="Joins / leaves", value=f"{len(joins)} joins, {len(leaves)} leaves", inline=True)
    role_changes = history.get("role_changes", [])
    if role_changes:
        lines = []
        for rc in role_changes[-5:]:
            ts = str(rc.get("at", ""))[:16].replace("T", " ")
            parts = []
            if rc.get("added"): parts.append("+" + ", ".join(rc["added"]))
            if rc.get("removed"): parts.append("-" + ", ".join(rc["removed"]))
            by = rc.get("actor_name") or "unknown"
            lines.append(f"{ts} — {' '.join(parts)} (by {by})")
        embed.add_field(name="Role changes", value="\n".join(lines)[:1024], inline=False)
    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name="swear_stats", description="Show profanity-filter statistics (Moderator only)")
async def swear_stats(interaction: discord.Interaction):
    if not _is_moderator(interaction):
        await interaction.response.send_message("❌ No permission.", ephemeral=True); return
    async with _swear_lock:
        top = sorted(
            swear_data.values(),
            key=lambda d: d.get("total_count", 0),
            reverse=True,
        )[:10]
        total = sum(d.get("total_count", 0) for d in swear_data.values())
    if not top:
        await interaction.response.send_message("✅ No filtered messages recorded.", ephemeral=True); return
    embed = discord.Embed(
        title="🤬 Profanity Filter Stats",
        description=f"Total filtered messages: **{total}** across **{len(swear_data)}** users",
        color=discord.Color.orange(),
    )
    for entry in top:
        last = entry["events"][-1] if entry.get("events") else None
        last_word = last["word"] if last else "?"
        last_ch = f"<#{last['channel_id']}>" if last else "?"
        embed.add_field(
            name=f"{entry.get('username', entry.get('user_id'))} — {entry.get('total_count', 0)}",
            value=f"Last word: `{last_word}` in {last_ch}",
            inline=False,
        )
    await interaction.response.send_message(embed=embed, ephemeral=True)


# ============================================================================
# SLASH COMMANDS — Close tickets
# ============================================================================

async def _do_close_training(channel: discord.TextChannel, closer_name: str, closer_mention: str,
                             guild: discord.Guild, closer_id: int | None = None) -> None:
    async with _tickets_lock:
        training = tickets_data.get(str(channel.id))
    if not training:
        print(f"⚠️ Cannot close #{channel.name}: no ticket data.")
        return
    embed = discord.Embed(title="🔒 Training Closed by Staff",
                          description=f"Closed by {closer_mention}", color=discord.Color.red())
    await channel.send(embed=embed)
    transcript_path = await build_transcript_file(channel)
    async with _tickets_lock:
        training.update({"feedback": f"Closed by staff ({closer_name})",
                         "status": "staff_closed", "closed_at": datetime.now(timezone.utc).isoformat()})
        await save_json(TICKETS_FILE, tickets_data)
    await record_ticket_closure(
        channel.id, "staff_closed", closer_id, closer_name,
        f"Closed by staff ({closer_name})",
    )

    t = training_reminder_tasks.pop(channel.id, None)
    if t: t.cancel()
    entry = idle_tickets.pop(channel.id, None)
    if entry: entry["task"].cancel()
    await _clear_idle_state(channel.id)

    try:
        creator = await guild.fetch_member(training["user_id"])
        await creator.send(f"📄 Your training `#{channel.name}` was closed by staff.",
                           file=discord.File(transcript_path))
    except: pass
    if config.get("ticket_log_channel"):
        await send_ticket_log(channel, f"Closed by {closer_name}", transcript_path)
    try: os.remove(transcript_path)
    except: pass

    await process_training_ticket_closure(channel, guild)

    await asyncio.sleep(5)
    await channel.delete()


@bot.tree.command(name="closesupportticket", description="Close a support ticket by number (Staff only)")
async def closesupportticket(interaction: discord.Interaction, ticket_number: int):
    if not _is_staff(interaction):
        await interaction.response.send_message("❌ No permission.", ephemeral=True); return
    ch = discord.utils.get(interaction.guild.channels, name=f"ticket-{ticket_number}")
    if not ch:
        await interaction.response.send_message(f"❌ Ticket #{ticket_number} not found.", ephemeral=True); return
    async with _tickets_lock:
        ticket = tickets_data.get(str(ch.id))
    if not ticket:
        await interaction.response.send_message(f"❌ {ch.mention} is not a valid ticket.", ephemeral=True); return
    if not await check_ticket_close_allowed(interaction):
        return

    await interaction.response.send_message(f"🔒 Closing {ch.mention}...", ephemeral=True)
    embed = discord.Embed(title="🔒 Ticket Closed by Staff",
                          description=f"Closed by {interaction.user.mention}", color=discord.Color.red())
    await ch.send(embed=embed)
    transcript_path = await build_transcript_file(ch)
    async with _tickets_lock:
        ticket.update({"feedback": f"Closed by staff ({interaction.user.name})",
                       "status": "staff_closed", "closed_at": datetime.now(timezone.utc).isoformat()})
        await save_json(TICKETS_FILE, tickets_data)
    await record_ticket_closure(
        ch.id, "staff_closed",
        interaction.user.id, str(interaction.user), f"Closed by staff ({interaction.user.name})",
    )

    entry = idle_tickets.pop(ch.id, None)
    async with _idle_state_lock:
        idle_state.pop(str(ch.id), None)
        _spawn_task(save_json(IDLE_STATE_FILE, idle_state))
    if entry: entry["task"].cancel()
    reminder = training_reminder_tasks.pop(ch.id, None)
    if reminder: reminder.cancel()

    try:
        creator = await interaction.guild.fetch_member(ticket["user_id"])
        await creator.send(f"📄 Your ticket `#{ch.name}` was closed by staff.", file=discord.File(transcript_path))
    except: pass
    if config.get("ticket_log_channel"):
        await send_ticket_log(ch, f"Closed by {interaction.user.name}", transcript_path)
    try: os.remove(transcript_path)
    except: pass

    await process_training_ticket_closure(ch, interaction.guild)

    await asyncio.sleep(5)
    await ch.delete()


@bot.tree.command(name="closetraining", description="Close a training request by number (Staff only)")
async def closetraining(interaction: discord.Interaction, training_number: int):
    if not _is_staff(interaction):
        await interaction.response.send_message("❌ No permission.", ephemeral=True); return
    ch = discord.utils.get(interaction.guild.channels, name=f"training-{training_number}")
    if not ch:
        await interaction.response.send_message(f"❌ Training #{training_number} not found.", ephemeral=True); return
    async with _tickets_lock:
        if not tickets_data.get(str(ch.id)):
            await interaction.response.send_message(f"❌ {ch.mention} is not a valid training.", ephemeral=True); return
    if not await check_ticket_close_allowed(interaction):
        return

    await interaction.response.send_message(f"🔒 Closing {ch.mention}...", ephemeral=True)
    await _do_close_training(ch, interaction.user.name, interaction.user.mention,
                              interaction.guild, closer_id=interaction.user.id)


# ============================================================================
# SLASH COMMANDS — Idle system
# ============================================================================

@bot.tree.command(name="markidle", description="Mark a ticket idle; optionally set hours before auto-close")
async def markidle(
    interaction: discord.Interaction,
    duration_hours: app_commands.Range[int, 1, 720] | None = None,
):
    if not _has_unrestricted_command_role(interaction.user) and not any(r.id == IDLE_ROLE_ID for r in interaction.user.roles):
        await interaction.response.send_message("❌ You don't have permission to use this command.", ephemeral=True)
        return

    if not interaction.channel.name.startswith("training-"):
        await interaction.response.send_message("❌ This command can only be used inside training ticket channels.", ephemeral=True)
        return

    async with _tickets_lock:
        ticket = tickets_data.get(str(interaction.channel.id))
    if not ticket:
        await interaction.response.send_message("❌ No ticket data found for this channel.", ephemeral=True); return
    if ticket.get("status") != "open":
        await interaction.response.send_message("❌ This ticket is not open.", ephemeral=True); return

    try:    creator = await interaction.guild.fetch_member(ticket["user_id"])
    except: creator = None
    creator_mention = creator.mention if creator else f"<@{ticket['user_id']}>"
    duration_hours = 24 if duration_hours is None else duration_hours
    duration_text = _idle_duration_text(duration_hours)

    is_reset = interaction.channel.id in idle_tickets
    if is_reset:
        old = idle_tickets.pop(interaction.channel.id, None)
        if old: old["task"].cancel()

    marked_at = datetime.now(timezone.utc).timestamp()
    async with _idle_state_lock:
        idle_state[str(interaction.channel.id)] = {
            "marked_at":      marked_at,
            "staff_id":       interaction.user.id,
            "staff_mention":  interaction.user.mention,
            "channel_id":     interaction.channel.id,
            "guild_id":       interaction.guild.id,
            "creator_id":     ticket["user_id"],
            "duration_hours": duration_hours,
        }
        _spawn_task(save_json(IDLE_STATE_FILE, idle_state))

    task = asyncio.create_task(idle_auto_close(
        interaction.channel, interaction.user, creator,
        duration_hours * 3600, duration_hours,
    ))
    idle_tickets[interaction.channel.id] = {
        "task":          task,
        "staff_id":      interaction.user.id,
        "staff_mention": interaction.user.mention,
        "duration_hours": duration_hours,
    }

    title = "⏳ Ticket Marked Idle — Timer Reset" if is_reset else "⏳ Ticket Marked as Idle"
    desc  = (
        "This ticket has been marked as idle"
        f"{' **again**' if is_reset else ''} by {interaction.user.mention}.\n\n"
        f"⚠️ **If you do not reply within {duration_text}, this ticket will be automatically closed.**"
    )
    embed = discord.Embed(title=title, description=desc, color=discord.Color.orange(), timestamp=datetime.now(timezone.utc))
    embed.set_footer(text=f"Marked idle by {interaction.user.name}")
    await interaction.channel.send(content=creator_mention, embed=embed)
    await interaction.response.send_message(f"✅ Ticket marked as idle. {_idle_duration_text(duration_hours)} timer started.", ephemeral=True)


@bot.tree.command(name="unmarkidle", description="Cancel the idle timer on a training ticket")
async def unmarkidle(interaction: discord.Interaction):
    has_perm = _has_unrestricted_command_role(interaction.user) or any(r.id == IDLE_ROLE_ID for r in interaction.user.roles) or _is_staff(interaction)
    if not has_perm:
        await interaction.response.send_message("❌ No permission.", ephemeral=True); return

    if not interaction.channel.name.startswith("training-"):
        await interaction.response.send_message("❌ Training channels only.", ephemeral=True); return

    if interaction.channel.id not in idle_tickets:
        await interaction.response.send_message("❌ This ticket is not currently marked as idle.", ephemeral=True); return

    embed = discord.Embed(
        title="⚠️ Confirm: Remove Idle Status",
        description="Cancel the idle timer?\nThe ticket will stay open and **will not** auto-close.",
        color=discord.Color.orange(),
    )
    view = UnmarkIdleConfirmView(interaction.channel, interaction.user)
    await interaction.response.send_message(embed=embed, view=view)
    view.message = await interaction.original_response()


def _tor_has_role(member, role_ids: set[int]) -> bool:
    return any(role.id == TOR_OVERRIDE_ROLE_ID or role.id in role_ids for role in member.roles)


def _tor_forum() -> discord.ForumChannel | None:
    channel = bot.get_channel(TOR_FORUM_ID)
    return channel if isinstance(channel, discord.ForumChannel) else None


def _tor_normalize_tag(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().strip("*()").strip().casefold())


def _tor_duration_category(starts_at: datetime, ends_at: datetime | None) -> tuple[str, float | None]:
    if ends_at is None:
        return "Idk how much time.", None
    duration_seconds = (
        ends_at.astimezone(timezone.utc) - starts_at.astimezone(timezone.utc)
    ).total_seconds()
    duration_days = duration_seconds / 86_400
    if duration_days <= 3:
        category = "1-3 days"
    elif duration_days <= 14:
        category = "1-2 weeks"
    else:
        category = "2+ weeks"
    return category, duration_seconds


def _tor_pick_tags(forum: discord.ForumChannel, duration_category: str) -> list:
    wanted = _tor_normalize_tag(duration_category)
    matched = [tag for tag in forum.available_tags if _tor_normalize_tag(tag.name) == wanted]
    if not matched:
        raise ValueError(f"TOR forum is missing the duration tag: {duration_category}")
    return matched


def _tor_format_remaining(seconds: float) -> str:
    total_minutes = max(0, int(seconds // 60))
    days, minutes = divmod(total_minutes, 24 * 60)
    hours, minutes = divmod(minutes, 60)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes or not parts:
        parts.append(f"{minutes}m")
    return " ".join(parts)


def _tor_parse_datetime(value: str, timezone_name: str) -> datetime:
    try:
        local_time = datetime.strptime(value.strip(), "%Y-%m-%d %H:%M")
    except ValueError as error:
        raise ValueError("Use the date/time format YYYY-MM-DD HH:MM.") from error

    match = re.fullmatch(r"GMT(?:([+-])(\d{1,2})(?::?(\d{2}))?)?", timezone_name.strip(), re.IGNORECASE)
    if not match:
        raise ValueError("Use a GMT offset such as GMT+7, GMT-4, or GMT+5:30.")
    sign_text, hours_text, minutes_text = match.groups()
    sign = -1 if sign_text == "-" else 1
    hours = int(hours_text or 0)
    minutes = int(minutes_text or 0)
    offset_minutes = sign * (hours * 60 + minutes)
    if minutes > 59 or offset_minutes < -12 * 60 or offset_minutes > 14 * 60:
        raise ValueError("GMT offsets must be between GMT-12 and GMT+14.")
    if abs(offset_minutes) == 14 * 60 and minutes:
        raise ValueError("GMT+14 cannot include extra minutes.")
    return local_time.replace(tzinfo=timezone(timedelta(minutes=offset_minutes)))


def _tor_prefixed_nickname(member) -> str:
    nickname = member.nick or member.name
    if nickname.startswith(_TOR_NICK_PREFIX):
        return nickname[:32]
    return f"{_TOR_NICK_PREFIX}{nickname}"[:32]


async def _tor_restore_nickname(member, request: dict) -> None:
    current_nickname = member.nick
    if current_nickname == request.get("applied_nickname"):
        restored_nickname = request.get("original_nickname")
    elif current_nickname and current_nickname.startswith(_TOR_NICK_PREFIX):
        restored_nickname = current_nickname[len(_TOR_NICK_PREFIX):]
    else:
        return
    await member.edit(nick=restored_nickname)


async def _finish_tor_request(
    guild,
    thread,
    thread_id: int,
    finished_by: int | None,
    finish_method: str,
    finish_message=None,
) -> bool:
    async with _tor_lock:
        request = tor_requests.get(str(thread_id))
        if not request or request.get("status") != "active":
            return False
        member = guild.get_member(int(request["user_id"]))
        if member is None:
            try:
                member = await guild.fetch_member(int(request["user_id"]))
            except discord.NotFound:
                member = None
        if member:
            await _tor_restore_nickname(member, request)
        await thread.send(f"<@{request['user_id']}> your TOR has ended.")
        request["status"] = "ended"
        request["ended_at"] = datetime.now(timezone.utc).isoformat()
        request["finished_by"] = finished_by
        request["finish_method"] = finish_method
        if finish_message:
            request["finish_message_id"] = finish_message.id
            request["finish_message_content"] = finish_message.content
        await save_json(TOR_REQUESTS_FILE, tor_requests)
        return True


async def _handle_tor_finish_message(message) -> bool:
    if message.content.strip().casefold() != "tor finish":
        return False
    request = tor_requests.get(str(message.channel.id))
    if not request or request.get("status") != "active":
        return False
    if message.author.id != int(request["user_id"]) and not _tor_has_role(
        message.author, {TOR_OVERRIDE_ROLE_ID}
    ):
        return False
    if not message.guild:
        return False
    return await _finish_tor_request(
        message.guild,
        message.channel,
        message.channel.id,
        message.author.id,
        "message",
        message,
    )


class TORApplicationModal(discord.ui.Modal):
    def __init__(self, notes: str | None):
        super().__init__(title="Apply for Time-Off Request")
        self.notes_text = notes or ""
        self.roblox = TextInput(label="Roblox", required=True, max_length=100)
        self.reason = TextInput(label="Reason", style=discord.TextStyle.paragraph, required=True, max_length=1000)
        self.start_date = TextInput(
            label="Start Date",
            placeholder="YYYY-MM-DD HH:MM",
            required=True,
            max_length=30,
        )
        self.end_date = TextInput(
            label="End Date",
            placeholder="YYYY-MM-DD HH:MM; leave empty if not fixed",
            required=False,
            max_length=30,
        )
        self.timezone = TextInput(
            label="GMT Timezone",
            placeholder="e.g. GMT+7 or GMT+5:30",
            required=True,
            max_length=100,
        )
        for field in (self.roblox, self.reason, self.start_date, self.end_date, self.timezone):
            self.add_item(field)

    async def on_submit(self, interaction: discord.Interaction):
        if not interaction.guild or not _tor_has_role(interaction.user, TOR_APPLY_ROLE_IDS):
            await interaction.response.send_message("❌ You no longer have a role allowed to apply for TOR.", ephemeral=True)
            return

        try:
            starts_at = _tor_parse_datetime(self.start_date.value, self.timezone.value)
        except ValueError as error:
            await interaction.response.send_message(f"❌ {error}", ephemeral=True)
            return
        end_date_input = self.end_date.value.strip()
        unknown_end = not end_date_input or end_date_input.casefold() in {
            "unknown", "idk", "idk how much time", "idk how much time.", "not sure",
        }
        try:
            ends_at = None if unknown_end else _tor_parse_datetime(end_date_input, self.timezone.value)
        except ValueError as error:
            await interaction.response.send_message(f"❌ {error}", ephemeral=True)
            return
        if ends_at and ends_at <= starts_at:
            await interaction.response.send_message("❌ End Date must be after Start Date.", ephemeral=True)
            return
        if ends_at and ends_at.astimezone(timezone.utc) <= datetime.now(timezone.utc):
            await interaction.response.send_message("❌ End Date must be in the future.", ephemeral=True)
            return
        if len(self.notes_text) > 1024:
            await interaction.response.send_message("❌ Notes must be 1024 characters or fewer.", ephemeral=True)
            return

        forum = _tor_forum()
        if forum is None:
            await interaction.response.send_message(
                f"❌ Forum {TOR_FORUM_ID} is missing or is not a forum channel.",
                ephemeral=True,
            )
            return

        duration_category, duration_seconds = _tor_duration_category(starts_at, ends_at)
        end_timestamp = ends_at.astimezone(timezone.utc).timestamp() if ends_at else None
        embed = discord.Embed(
            title=f"TIME-OFF-REQUEST — {interaction.user.display_name}",
            color=discord.Color.orange(),
            timestamp=datetime.now(timezone.utc),
        )
        embed.add_field(name="Roblox", value=self.roblox.value, inline=True)
        embed.add_field(name="Reason", value=self.reason.value, inline=False)
        embed.add_field(name="Start Date", value=self.start_date.value, inline=True)
        embed.add_field(name="End Date", value=end_date_input or "Not specified", inline=True)
        embed.add_field(name="Timezone", value=self.timezone.value, inline=True)
        embed.add_field(name="Notes", value=self.notes_text.strip() or "None", inline=False)
        embed.add_field(name="Duration", value=duration_category, inline=True)
        embed.add_field(name="Status", value="Accepted", inline=False)
        original_nickname = interaction.user.nick
        applied_nickname = _tor_prefixed_nickname(interaction.user)
        await interaction.response.defer(ephemeral=True)

        async with _tor_lock:
            if any(
                int(request.get("user_id", 0)) == interaction.user.id
                and request.get("status") == "active"
                for request in tor_requests.values()
            ):
                await interaction.followup.send("❌ You already have an active TOR.", ephemeral=True)
                return
            try:
                applied_tags = _tor_pick_tags(forum, duration_category)
                result = await forum.create_thread(
                    name=f"TIME-OFF-REQUEST - {interaction.user.display_name}"[:100],
                    content=interaction.user.mention,
                    embed=embed,
                    applied_tags=applied_tags,
                )
            except (discord.HTTPException, ValueError) as error:
                await interaction.followup.send(f"❌ Could not create the TOR forum post: {error}", ephemeral=True)
                return

            thread = getattr(result, "thread", result)
            request = {
                "user_id": interaction.user.id,
                "guild_id": interaction.guild.id,
                "thread_id": thread.id,
                "status": "active",
                "submitted_at": datetime.now(timezone.utc).isoformat(),
                "applicant_name": interaction.user.display_name,
                "roblox": self.roblox.value.strip(),
                "reason": self.reason.value.strip(),
                "start_date_input": self.start_date.value.strip(),
                "end_date_input": end_date_input,
                "timezone": self.timezone.value.strip(),
                "notes": self.notes_text.strip(),
                "starts_at": starts_at.astimezone(timezone.utc).isoformat(),
                "ends_at": ends_at.astimezone(timezone.utc).isoformat() if ends_at else None,
                "end_timestamp": end_timestamp,
                "duration_seconds": duration_seconds,
                "duration_category": duration_category,
                "original_nickname": original_nickname,
                "applied_nickname": applied_nickname,
            }
            tor_requests[str(thread.id)] = request
            await save_json(TOR_REQUESTS_FILE, tor_requests)

        nickname_error = None
        if interaction.user.nick != applied_nickname:
            try:
                await interaction.user.edit(nick=applied_nickname, reason="Accepted time-off request")
            except discord.HTTPException as error:
                nickname_error = str(error)

        reply = f"✅ Your TOR was accepted and posted in {thread.mention}."
        if nickname_error:
            reply += f" The forum post was created, but your nickname could not be updated: {nickname_error}"
        await interaction.followup.send(reply, ephemeral=True)


@bot.tree.command(name="applytor", description="Apply for Time of Request (Staff)")
@app_commands.describe(notes="Optional notes for your request")
async def apply_tor(interaction: discord.Interaction, notes: str | None = None):
    if not interaction.guild or not _tor_has_role(interaction.user, TOR_APPLY_ROLE_IDS):
        await interaction.response.send_message("❌ You don't have a role allowed to apply for TOR.", ephemeral=True)
        return
    if any(
        int(request.get("user_id", 0)) == interaction.user.id
        and request.get("status") == "active"
        for request in tor_requests.values()
    ):
        await interaction.response.send_message("❌ You already have an active TOR.", ephemeral=True)
        return
    await interaction.response.send_modal(TORApplicationModal(notes))


@bot.tree.command(name="rejecttor", description="Reject an active TOR in this forum post")
async def reject_tor(interaction: discord.Interaction):
    if not interaction.guild or not _tor_has_role(interaction.user, TOR_REJECT_ROLE_IDS):
        await interaction.response.send_message("❌ You don't have permission to reject TORs.", ephemeral=True)
        return
    channel = interaction.channel
    parent_id = getattr(channel, "parent_id", None) or getattr(getattr(channel, "parent", None), "id", None)
    if parent_id != TOR_FORUM_ID:
        await interaction.response.send_message("❌ Use this command inside the TOR forum post.", ephemeral=True)
        return

    request = tor_requests.get(str(channel.id))
    if not request or request.get("status") != "active":
        await interaction.response.send_message("❌ No active TOR is recorded for this post.", ephemeral=True)
        return

    async with _tor_lock:
        if request.get("status") != "active":
            await interaction.response.send_message("❌ No active TOR is recorded for this post.", ephemeral=True)
            return
        member = interaction.guild.get_member(int(request["user_id"]))
        if member:
            try:
                await _tor_restore_nickname(member, request)
            except discord.HTTPException as error:
                await interaction.response.send_message(
                    f"❌ TOR rejection could not restore the nickname: {error}",
                    ephemeral=True,
                )
                return
        try:
            await channel.send(f"❌ TOR rejected by {interaction.user.mention}.")
        except discord.HTTPException as error:
            await interaction.response.send_message(f"❌ Could not post the rejection notice: {error}", ephemeral=True)
            return
        request["status"] = "rejected"
        request["rejected_by"] = interaction.user.id
        request["rejected_at"] = datetime.now(timezone.utc).isoformat()
        await save_json(TOR_REQUESTS_FILE, tor_requests)
    await interaction.response.send_message("✅ TOR rejected.", ephemeral=True)


@bot.tree.command(name="viewtor", description="View active TORs with start, end, and duration")
async def view_tor(interaction: discord.Interaction):
    if not interaction.guild or not _tor_has_role(interaction.user, {TOR_VIEW_ROLE_ID}):
        await interaction.response.send_message("❌ You don't have permission to view TORs.", ephemeral=True)
        return
    async with _tor_lock:
        active_requests = [
            request.copy()
            for request in tor_requests.values()
            if request.get("status") == "active"
        ]
    if not active_requests:
        await interaction.response.send_message("There are no active TORs.", ephemeral=True)
        return

    active_requests.sort(key=lambda request: request.get("starts_at") or "")
    embed = discord.Embed(title="Active TORs", color=discord.Color.blurple())
    for request in active_requests[:25]:
        user_id = int(request["user_id"])
        end_timestamp = request.get("end_timestamp")
        if end_timestamp is None:
            duration_left = "Unknown"
        else:
            seconds_left = max(0, end_timestamp - datetime.now(timezone.utc).timestamp())
            duration_left = _tor_format_remaining(seconds_left)
        embed.add_field(
            name=f"{request.get('applicant_name', 'Staff')} (<@{user_id}>)",
            value=(
                f"Duration: {request.get('duration_category', 'Unknown')} "
                f"({duration_left} remaining)\n"
                f"Start: {request.get('start_date_input', 'Unknown')}\n"
                f"End: {request.get('end_date_input', 'Unknown')} "
                f"{request.get('timezone', '')}"
            )[:1024],
            inline=False,
        )
    if len(active_requests) > 25:
        embed.set_footer(text=f"Showing 25 of {len(active_requests)} active TORs.")
    await interaction.response.send_message(embed=embed, ephemeral=True)


@tasks.loop(minutes=5)
async def tor_end_check():
    now = datetime.now(timezone.utc).timestamp()
    for thread_id, request in list(tor_requests.items()):
        end_timestamp = request.get("end_timestamp")
        if request.get("status") != "active" or end_timestamp is None or end_timestamp > now:
            continue
        try:
            guild = bot.get_guild(int(request["guild_id"]))
            if guild is None:
                continue
            thread = bot.get_channel(int(thread_id))
            if thread is None:
                thread = await bot.fetch_channel(int(thread_id))
            await _finish_tor_request(guild, thread, int(thread_id), None, "scheduled")
        except Exception as error:
            print(f"⚠️ Failed to finish TOR in forum post {thread_id}: {error}")


@tor_end_check.before_loop
async def before_tor_end_check():
    await bot.wait_until_ready()


# ============================================================================
# SLASH COMMANDS — Examination System
# ============================================================================

@bot.tree.command(name="ready_for_exam", description="Move this training ticket to the examination category")
async def ready_for_exam(interaction: discord.Interaction):
    has_perm = _has_unrestricted_command_role(interaction.user) or any(r.id == IDLE_ROLE_ID for r in interaction.user.roles) or _is_staff(interaction)
    if not has_perm:
        await interaction.response.send_message("❌ You don't have permission to use this command.", ephemeral=True)
        return

    if not interaction.channel.name.startswith("training-"):
        await interaction.response.send_message("❌ This command can only be used inside training ticket channels.", ephemeral=True)
        return

    async with _tickets_lock:
        ticket = tickets_data.get(str(interaction.channel.id))
    if not ticket:
        await interaction.response.send_message("❌ No ticket data found for this channel.", ephemeral=True)
        return
    if ticket.get("status") != "open":
        await interaction.response.send_message("❌ This ticket is not open.", ephemeral=True)
        return

    if ticket.get("mode") == "examination":
        await interaction.response.send_message("ℹ️ This ticket is already in examination mode.", ephemeral=True)
        return

    purpose = ticket.get("purpose", "")
    exam_cat = await _get_exam_category(interaction.guild, purpose)

    try:
        await interaction.channel.edit(category=exam_cat)
    except Exception as e:
        await interaction.response.send_message(f"❌ Failed to move channel: {e}", ephemeral=True)
        return

    async with _tickets_lock:
        ticket["mode"] = "examination"
        ticket["exam_started_at"] = datetime.now(timezone.utc).isoformat()
        await save_json(TICKETS_FILE, tickets_data)

    t = training_reminder_tasks.pop(interaction.channel.id, None)
    if t:
        t.cancel()

    embed = discord.Embed(
        title="📝 Ready for Examination",
        description=f"This ticket has been moved to the Examination category by {interaction.user.mention}.\n\nThe trainee is now awaiting examination.",
        color=discord.Color.purple(),
        timestamp=datetime.now(timezone.utc)
    )
    await interaction.channel.send(embed=embed)
    await interaction.response.send_message("✅ Ticket moved to Examination category.", ephemeral=True)


@bot.tree.command(name="back_to_training", description="Move an examination ticket back to its original training category")
async def back_to_training(interaction: discord.Interaction):
    has_perm = _has_unrestricted_command_role(interaction.user) or any(r.id == IDLE_ROLE_ID for r in interaction.user.roles) or _is_staff(interaction)
    if not has_perm:
        await interaction.response.send_message("❌ You don't have permission to use this command.", ephemeral=True)
        return

    if not interaction.channel.name.startswith("training-"):
        await interaction.response.send_message("❌ This command can only be used inside training ticket channels.", ephemeral=True)
        return

    async with _tickets_lock:
        ticket = tickets_data.get(str(interaction.channel.id))
    if not ticket:
        await interaction.response.send_message("❌ No ticket data found for this channel.", ephemeral=True)
        return
    if ticket.get("status") != "open":
        await interaction.response.send_message("❌ This ticket is not open.", ephemeral=True)
        return

    if ticket.get("mode") != "examination":
        await interaction.response.send_message("ℹ️ This ticket is not in examination mode.", ephemeral=True)
        return

    purpose = ticket.get("purpose", "")
    training_cat = await _get_training_category(interaction.guild, purpose)

    try:
        await interaction.channel.edit(category=training_cat)
    except Exception as e:
        await interaction.response.send_message(f"❌ Failed to move channel: {e}", ephemeral=True)
        return

    async with _tickets_lock:
        ticket["mode"] = "training"
        ticket.pop("exam_started_at", None)
        await save_json(TICKETS_FILE, tickets_data)

    roles_to_ping = []
    tdid = config.get("training_department_role")
    if tdid:
        r = interaction.guild.get_role(tdid)
        if r: roles_to_ping.append(r)

    trainer_key_map = {
        "Flight Training":      "flight_trainer_role",
        "ATC Training":         "atc_trainer_role",
        "Ground Crew Training": "ground_crew_trainer_role",
    }
    tkey = trainer_key_map.get(purpose)
    if tkey:
        r = interaction.guild.get_role(config.get(tkey) or 0)
        if r: roles_to_ping.append(r)

    old_task = training_reminder_tasks.pop(interaction.channel.id, None)
    if old_task:
        old_task.cancel()

    if roles_to_ping:
        training_reminder_tasks[interaction.channel.id] = asyncio.create_task(
            check_training_response(interaction.channel, roles_to_ping)
        )

    embed = discord.Embed(
        title="🔄 Back to Training",
        description=f"This ticket has been moved back to the Training category by {interaction.user.mention}.\n\nTraining will resume.",
        color=discord.Color.blue(),
        timestamp=datetime.now(timezone.utc)
    )
    await interaction.channel.send(embed=embed)
    await interaction.response.send_message("✅ Ticket moved back to Training category.", ephemeral=True)


# ============================================================================
# SLASH COMMANDS — Check Free/Inactive Training Tickets
# ============================================================================

AUTO_CHECK_CHANNEL_ID = 1507999734428729455
ALLOWED_CHECK_FREE_CHANNEL_ID = 1495348054247870595

last_check_messages = {}

async def send_inactive_tickets_report(channel: discord.TextChannel, is_auto: bool = True):
    if is_auto and channel.id != AUTO_CHECK_CHANNEL_ID:
        print(f"⚠️ Auto update skipped - wrong channel {channel.id}")
        return

    try:
        inactive_tickets = []
        now = datetime.now(timezone.utc)
        cutoff_time = now.timestamp() - (48 * 3600)

        guild = channel.guild

        # Copy only the fields we need, then release the lock before any network call.
        async with _tickets_lock:
            candidates = [
                (cid, dict(td)) for cid, td in tickets_data.items()
                if td.get("status") == "open"
                and td.get("mode") != "examination"
                and td.get("stage") != "waiting"
            ]

        for channel_id_str, ticket_data in candidates:
            if ticket_data.get("status") != "open":
                continue
            if ticket_data.get("mode") == "examination":
                continue
            if ticket_data.get("stage") == "waiting":
                continue

            channel_id = int(channel_id_str)
            ch = guild.get_channel(channel_id)
            if not ch or not ch.name.startswith("training-"):
                continue
            if channel_id in idle_tickets:
                continue

            last_message_time = None
            last_message_author = None
            try:
                cached_activity = _ticket_activity.get(channel_id)
                if cached_activity is not None:
                    last_message_time = datetime.fromtimestamp(cached_activity[0], timezone.utc)
                    last_message_author = f"<@{cached_activity[1]}>"
                else:
                    async for msg in ch.history(limit=50, oldest_first=False):
                        if msg.author.bot:
                            continue
                        last_message_time = msg.created_at
                        last_message_author = f"<@{msg.author.id}>"
                        break

                if last_message_time is None:
                    created_at = datetime.fromisoformat(ticket_data["created_at"])
                    if created_at.tzinfo is None:
                        created_at = created_at.replace(tzinfo=timezone.utc)
                    last_message_time = created_at
                    last_message_author = "No messages (created)"

                if last_message_time.tzinfo is None:
                    last_message_time = last_message_time.replace(tzinfo=timezone.utc)

                if last_message_time.timestamp() < cutoff_time:
                    purpose = ticket_data.get("purpose", "Unknown")
                    category = purpose.split()[0] if purpose else "Unknown"
                    hours_inactive = int((now - last_message_time).total_seconds() / 3600)

                    user_id = ticket_data["user_id"]
                    member = guild.get_member(user_id)
                    if member:
                        creator_info = f"<@{member.id}> (`{member.name}`)"
                    else:
                        try:
                            member = await guild.fetch_member(user_id)
                            creator_info = f"<@{member.id}> (`{member.name}`)"
                        except:
                            user = await _get_or_fetch_user(user_id)
                            if user is not None:
                                creator_info = f"<@{user.id}> (`{user.name}`)"
                            else:
                                creator_info = f"<@{user_id}> (unknown)"

                    mode = ticket_data.get("mode", "training")
                    status_display = "Examination" if mode == "examination" else "Training"

                    inactive_tickets.append({
                        "channel": ch,
                        "channel_name": ch.name,
                        "channel_id": ch.id,
                        "creator_info": creator_info,
                        "category": category,
                        "purpose": purpose,
                        "hours_inactive": hours_inactive,
                        "last_message_time": last_message_time,
                        "last_message_author": last_message_author,
                        "created_at": datetime.fromisoformat(ticket_data["created_at"]),
                        "status": status_display,
                    })
            except Exception as e:
                print(f"Error in check: {e}")
                continue

        inactive_tickets.sort(key=lambda x: x["hours_inactive"], reverse=True)

        channel_id_str = str(channel.id)
        previous_messages = last_check_messages.get(channel_id_str, [])

        if not inactive_tickets:
            embed = discord.Embed(
                title="📋 Inactive Training Tickets Check",
                description="✅ No inactive training tickets found!\n\nAll open training tickets have had activity within the last 48 hours or are marked as idle.",
                color=discord.Color.green(),
                timestamp=datetime.now(timezone.utc)
            )
            footer_text = "Auto-updates every 5 minutes" if is_auto else "Requested by manual command"
            embed.set_footer(text=footer_text)

            if previous_messages:
                try:
                    msg = await channel.fetch_message(previous_messages[0])
                    await msg.edit(embed=embed)
                    for msg_id in previous_messages[1:]:
                        try:
                            old_msg = await channel.fetch_message(msg_id)
                            await old_msg.delete()
                        except:
                            pass
                    last_check_messages[channel_id_str] = [previous_messages[0]]
                except:
                    for msg_id in previous_messages:
                        try:
                            old_msg = await channel.fetch_message(msg_id)
                            await old_msg.delete()
                        except:
                            pass
                    new_msg = await channel.send(embed=embed)
                    last_check_messages[channel_id_str] = [new_msg.id]
            else:
                new_msg = await channel.send(embed=embed)
                last_check_messages[channel_id_str] = [new_msg.id]

            print("✅ Check completed - no inactive tickets found")
            return

        summary_embed = discord.Embed(
            title="📋 Inactive Training Tickets Report",
            description=f"Found **{len(inactive_tickets)}** ticket(s) with no messages in 48 hours.\nLast updated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}",
            color=discord.Color.orange(),
            timestamp=datetime.now(timezone.utc)
        )
        footer_text = "Auto-updates every 5 minutes" if is_auto else "Requested by manual command"
        summary_embed.set_footer(text=footer_text)

        tickets_per_batch = 5
        total_batches = (len(inactive_tickets) + tickets_per_batch - 1) // tickets_per_batch

        new_message_ids = []

        if previous_messages and len(previous_messages) > 0:
            try:
                msg = await channel.fetch_message(previous_messages[0])
                await msg.edit(embed=summary_embed)
                new_message_ids.append(previous_messages[0])
            except:
                new_msg = await channel.send(embed=summary_embed)
                new_message_ids.append(new_msg.id)
        else:
            new_msg = await channel.send(embed=summary_embed)
            new_message_ids.append(new_msg.id)

        for batch_num in range(total_batches):
            start_idx = batch_num * tickets_per_batch
            end_idx = min(start_idx + tickets_per_batch, len(inactive_tickets))

            embed = discord.Embed(
                title=f"📋 Inactive Tickets (Batch {batch_num + 1}/{total_batches})",
                description=f"Showing tickets {start_idx + 1}-{end_idx} of {len(inactive_tickets)}",
                color=discord.Color.orange(),
                timestamp=datetime.now(timezone.utc)
            )

            for i, ticket in enumerate(inactive_tickets[start_idx:end_idx], start_idx + 1):
                channel_link = f"https://discord.com/channels/{guild.id}/{ticket['channel_id']}"
                last_msg_str = ticket['last_message_time'].strftime('%Y-%m-%d %H:%M UTC')

                embed.add_field(
                    name=f"{i}. #{ticket['channel_name']}",
                    value=(
                        f"┌ **Creator:** {ticket['creator_info']}\n"
                        f"├ **Category:** {ticket['category']}\n"
                        f"├ **Status:** {ticket['status']}\n"
                        f"├ **Inactive:** {ticket['hours_inactive']} hours\n"
                        f"├ **Last message:** {last_msg_str}\n"
                        f"├ **Last by:** {ticket['last_message_author']}\n"
                        f"└ **Channel:** [Click to open]({channel_link})"
                    ),
                    inline=False
                )

            embed.set_footer(text=f"Auto-updates every 5 minutes | Batch {batch_num + 1}/{total_batches}")

            batch_index = batch_num + 1
            if previous_messages and len(previous_messages) > batch_index:
                try:
                    msg = await channel.fetch_message(previous_messages[batch_index])
                    await msg.edit(embed=embed)
                    new_message_ids.append(previous_messages[batch_index])
                except:
                    new_msg = await channel.send(embed=embed)
                    new_message_ids.append(new_msg.id)
                    await asyncio.sleep(0.5)
            else:
                new_msg = await channel.send(embed=embed)
                new_message_ids.append(new_msg.id)
                await asyncio.sleep(0.5)

        if previous_messages:
            for old_msg_id in previous_messages:
                if old_msg_id not in new_message_ids:
                    try:
                        old_msg = await channel.fetch_message(old_msg_id)
                        await old_msg.delete()
                    except:
                        pass

        last_check_messages[channel_id_str] = new_message_ids
        print(f"✅ Check completed - sent/updated {len(inactive_tickets)} tickets in {total_batches} batches")
    except Exception as e:
        print(f"❌ Check failed: {e}")
        try:
            error_embed = discord.Embed(
                title="⚠️ Auto Check Error",
                description=f"Failed to run inactive ticket check: {str(e)[:500]}",
                color=discord.Color.red(),
                timestamp=datetime.now(timezone.utc)
            )
            await channel.send(embed=error_embed)
        except:
            pass


@tasks.loop(minutes=5)
async def periodic_inactive_check():
    if _shutdown_flag:
        return
    try:
        target_channel = bot.get_channel(AUTO_CHECK_CHANNEL_ID)
        if target_channel and isinstance(target_channel, discord.TextChannel):
            print(f"🔄 Running periodic inactive ticket check in {target_channel.name}...")
            await send_inactive_tickets_report(target_channel, is_auto=True)
        else:
            print(f"⚠️ Could not find channel {AUTO_CHECK_CHANNEL_ID} for periodic check")
    except Exception as e:
        print(f"⚠️ Periodic check error: {e}")


@periodic_inactive_check.before_loop
async def before_periodic_check():
    await bot.wait_until_ready()


@bot.tree.command(name="check_free_detailed", description="Detailed check for inactive training tickets - Admin only")
async def check_free_detailed(interaction: discord.Interaction):
    if (
        interaction.channel.id != ALLOWED_CHECK_FREE_CHANNEL_ID
        and not _has_unrestricted_command_role(interaction.user)
    ):
        await interaction.response.send_message(f"❌ This command can only be used in <#{ALLOWED_CHECK_FREE_CHANNEL_ID}>.", ephemeral=True)
        return

    has_permission = _has_unrestricted_command_role(interaction.user) or any(r.id == IDLE_ROLE_ID for r in interaction.user.roles) or interaction.user.guild_permissions.administrator

    if not has_permission:
        await interaction.response.send_message("❌ You don't have permission to use this command.", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=False)
    await send_inactive_tickets_report(interaction.channel, is_auto=False)


# ============================================================================
# FLIGHT LOGGING BOT SECTION
# ============================================================================

DB_FILE = "flights.db"

ALLOWED_AIRPORTS = {
    "IRFD", "IMLR", "IGAR", "IBLT", "ITRC", "IBAR", "ILAR", "IPAP", "IIAB",
    "IHEN", "IKFL", "ITEY", "IJAF", "IZOL", "ISCM", "IBRD", "IDCS", "ITKO",
    "ILKL", "IPPH", "IBTH", "ISKP", "ISAU"
}

def validate_airport(icao: str) -> bool:
    return icao.upper() in ALLOWED_AIRPORTS

FLIGHT_LOG_CHANNEL_ID = 1467318242300264665
FLIGHT_COMMANDS_CHANNEL_ID = 1469667451531956275


class LRUCache:
    __slots__ = ('cache', 'maxsize', 'hits', 'misses')
    def __init__(self, maxsize: int = 128):
        self.cache = OrderedDict()
        self.maxsize = maxsize
        self.hits = 0
        self.misses = 0
    def get(self, key: str):
        if key in self.cache:
            self.cache.move_to_end(key)
            self.hits += 1
            return self.cache[key]
        self.misses += 1
        return None
    def set(self, key: str, value) -> None:
        if key in self.cache:
            self.cache.move_to_end(key)
        self.cache[key] = value
        if len(self.cache) > self.maxsize:
            self.cache.popitem(last=False)
    def invalidate(self, key: str = None) -> None:
        if key:
            self.cache.pop(key, None)
        else:
            self.cache.clear()
    def stats(self) -> str:
        total = self.hits + self.misses
        rate = (self.hits / total * 100) if total else 0.0
        return f"{len(self.cache)}/{self.maxsize} entries, {rate:.1f}% hit rate ({total} lookups)"


class DatabaseManager:
    __slots__ = ('db_file', '_local', '_cache')
    def __init__(self, db_file: str) -> None:
        self.db_file = db_file
        self._local = threading.local()
        # More RAM is available, so keep more query results in memory.
        self._cache = LRUCache(maxsize=1024)
        self._init_database()

    def _get_conn(self):
        if not hasattr(self._local, 'conn'):
            self._local.conn = sqlite3.connect(self.db_file,
                                               timeout=0.5,
                                               isolation_level=None,
                                               check_same_thread=False)
            self._local.conn.row_factory = sqlite3.Row
            self._local.conn.execute('PRAGMA journal_mode=WAL')
            self._local.conn.execute('PRAGMA synchronous=OFF')
            self._local.conn.execute('PRAGMA cache_size=-2000')
            self._local.conn.execute('PRAGMA temp_store=MEMORY')
        return self._local.conn

    def _init_database(self) -> None:
        conn = self._get_conn()
        conn.execute('''
            CREATE TABLE IF NOT EXISTS flights (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                username TEXT NOT NULL,
                callsign TEXT NOT NULL,
                aircraft TEXT NOT NULL,
                flight_rules TEXT NOT NULL,
                departing TEXT NOT NULL,
                arriving TEXT NOT NULL,
                route TEXT NOT NULL,
                flight_level TEXT NOT NULL,
                ts INTEGER NOT NULL
            )
        ''')
        try:
            conn.execute('CREATE INDEX IF NOT EXISTS idx_user_ts ON flights(user_id, ts DESC)')
            conn.execute('CREATE INDEX IF NOT EXISTS idx_username ON flights(username)')
        except sqlite3.OperationalError as e:
            print(f"Note: Flight DB index creation skipped - {e}")

    async def add_flight(self, user_id: str, username: str, flight_data: Dict) -> None:
        def sync_add():
            conn = self._get_conn()
            conn.execute('''
                INSERT INTO flights (
                    user_id, username, callsign, aircraft, flight_rules,
                    departing, arriving, route, flight_level, ts
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                user_id, username,
                flight_data['callsign'][:20],
                flight_data['aircraft'][:30],
                flight_data['flight_rules'][:3],
                flight_data['departing'][:10],
                flight_data['arriving'][:10],
                flight_data['route'][:200],
                flight_data['flight_level'][:10],
                int(datetime.now(timezone.utc).timestamp())
            ))
            for key in list(self._cache.cache):
                if key == 'total_count' or key.startswith(('flights_', 'count_', 'leaderboard_')):
                    self._cache.invalidate(key)
        await asyncio.to_thread(sync_add)

    async def get_user_flights(self, user_id: str, limit: int = 10) -> List[Dict]:
        cache_key = f'flights_{user_id}_{limit}'
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        def sync_get():
            conn = self._get_conn()
            cursor = conn.execute('''
                SELECT callsign, aircraft, departing, arriving, flight_level, ts
                FROM flights
                WHERE user_id = ?
                ORDER BY ts DESC
                LIMIT ?
            ''', (user_id, limit))
            return [{'callsign': r[0], 'aircraft': r[1], 'departing': r[2],
                     'arriving': r[3], 'flight_level': r[4], 'ts': r[5]}
                    for r in cursor.fetchall()]

        flights = await asyncio.to_thread(sync_get)
        self._cache.set(cache_key, flights)
        return flights

    async def get_user_flight_count(self, user_id: str) -> int:
        cache_key = f'count_{user_id}'
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached
        def sync_count():
            conn = self._get_conn()
            cursor = conn.execute('SELECT COUNT(*) FROM flights WHERE user_id = ?', (user_id,))
            return cursor.fetchone()[0]
        count = await asyncio.to_thread(sync_count)
        self._cache.set(cache_key, count)
        return count

    async def get_leaderboard(self, top_n: int = 10) -> List[Tuple[str, int]]:
        cache_key = f'leaderboard_{top_n}'
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached
        def sync_leader():
            conn = self._get_conn()
            cursor = conn.execute('''
                SELECT username, COUNT(*) as cnt
                FROM flights
                GROUP BY username, user_id
                ORDER BY cnt DESC
                LIMIT ?
            ''', (top_n,))
            return [(row[0], row[1]) for row in cursor.fetchall()]
        results = await asyncio.to_thread(sync_leader)
        self._cache.set(cache_key, results)
        return results

    async def get_all_flight_count(self) -> int:
        cache_key = 'total_count'
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached
        def sync_total():
            conn = self._get_conn()
            cursor = conn.execute('SELECT COUNT(*) FROM flights')
            return cursor.fetchone()[0]
        count = await asyncio.to_thread(sync_total)
        self._cache.set(cache_key, count)
        return count


bot.db = DatabaseManager(DB_FILE)
bot.flight_start_time = datetime.now(timezone.utc)


def check_flight_log_channel():
    async def predicate(interaction: discord.Interaction) -> bool:
        if interaction.channel_id != FLIGHT_LOG_CHANNEL_ID:
            await interaction.response.send_message(
                f"❌ Flight log command must be used in <#{FLIGHT_LOG_CHANNEL_ID}>",
                ephemeral=True
            )
            return False
        return True
    return app_commands.check(predicate)

def check_flight_commands_channel():
    async def predicate(interaction: discord.Interaction) -> bool:
        if interaction.channel_id != FLIGHT_COMMANDS_CHANNEL_ID:
            await interaction.response.send_message(
                f"❌ Flight commands must be used in <#{FLIGHT_COMMANDS_CHANNEL_ID}>",
                ephemeral=True
            )
            return False
        return True
    return app_commands.check(predicate)


@bot.tree.command(name="flight_log", description="Log a flight plan")
@app_commands.describe(
    username="Username",
    callsign="Callsign",
    aircraft="Aircraft",
    flight_rules="IFR/VFR",
    departing="Departure ICAO (allowed airports only)",
    arriving="Arrival ICAO (allowed airports only)",
    route="Route",
    flight_level="Flight level"
)
@check_flight_log_channel()
async def flight_log(
    interaction: discord.Interaction,
    username: str,
    callsign: str,
    aircraft: str,
    flight_rules: str,
    departing: str,
    arriving: str,
    route: str,
    flight_level: str
) -> None:
    try:
        if flight_rules.upper() not in ('IFR', 'VFR'):
            await interaction.response.send_message("❌ Flight rules must be IFR or VFR", ephemeral=True)
            return

        departing_upper = departing.upper()
        arriving_upper = arriving.upper()

        if not validate_airport(departing_upper):
            await interaction.response.send_message(
                f"❌ Departure airport `{departing_upper}` is not allowed.\n"
                f"Allowed airports: {', '.join(sorted(ALLOWED_AIRPORTS))}",
                ephemeral=True
            )
            return

        if not validate_airport(arriving_upper):
            await interaction.response.send_message(
                f"❌ Arrival airport `{arriving_upper}` is not allowed.\n"
                f"Allowed airports: {', '.join(sorted(ALLOWED_AIRPORTS))}",
                ephemeral=True
            )
            return

        flight_data = {
            "callsign": callsign.upper(),
            "aircraft": aircraft,
            "flight_rules": flight_rules.upper(),
            "departing": departing_upper,
            "arriving": arriving_upper,
            "route": route,
            "flight_level": flight_level
        }

        await bot.db.add_flight(str(interaction.user.id), interaction.user.name, flight_data)
        log_message = (
            f"Username: {username}\n"
            f"Callsign: {callsign.upper()}\n"
            f"Aircraft: {aircraft}\n"
            f"Flight Rules: {flight_rules.upper()}\n"
            f"Departing: {departing_upper}\n"
            f"Arriving: {arriving_upper}\n"
            f"Route: {route}\n"
            f"Flight Level: {flight_level}"
        )

        await interaction.response.send_message(log_message)
    except Exception as e:
        await interaction.response.send_message(f"❌ Error logging flight: {str(e)}", ephemeral=True)


@bot.tree.command(name="flight_profile", description="View your flight history")
@check_flight_commands_channel()
async def flight_profile(interaction: discord.Interaction) -> None:
    try:
        user_id = str(interaction.user.id)
        flights = await bot.db.get_user_flights(user_id, limit=10)
        total = await bot.db.get_user_flight_count(user_id)

        if not flights:
            await interaction.response.send_message("✈️ No flights logged yet. Use `/flight_log` to add one.", ephemeral=True)
            return

        embed = discord.Embed(
            title=f"✈️ {interaction.user.name}'s Flight Log",
            color=0x3498db,
            timestamp=datetime.now(timezone.utc)
        )

        for i, f in enumerate(flights[:5], 1):
            date = datetime.fromtimestamp(f['ts'], tz=timezone.utc).strftime('%m/%d %H:%M UTC')
            embed.add_field(
                name=f"#{total-i+1} {f['callsign']}",
                value=f"{f['departing']} → {f['arriving']} FL{f['flight_level']}\n{f['aircraft']}\n{date}",
                inline=False
            )

        if total > 5:
            embed.set_footer(text=f"{total} total flights • Use /flight_leaderboard for rankings")
        else:
            embed.set_footer(text=f"Total flights: {total}")

        await interaction.response.send_message(embed=embed)
    except Exception as e:
        await interaction.response.send_message(f"❌ Error loading profile: {str(e)}", ephemeral=True)


@bot.tree.command(name="flight_leaderboard", description="Top pilots by number of flights")
@check_flight_commands_channel()
async def flight_leaderboard(interaction: discord.Interaction) -> None:
    try:
        top = await bot.db.get_leaderboard(10)

        if not top:
            await interaction.response.send_message("✈️ No flights logged yet. Be the first!")
            return

        lines = []
        medals = ["🥇", "🥈", "🥉"]

        for i, (name, count) in enumerate(top, 1):
            medal = medals[i-1] if i <= 3 else f"`{i:2}`"
            lines.append(f"{medal} **{name[:20]}**: {count} flight{'s' if count != 1 else ''}")

        embed = discord.Embed(
            title="🏆 Pilot Leaderboard (Flights)",
            description="\n".join(lines),
            color=0xf1c40f
        )
        embed.set_footer(text="Only flights logged with /flight_log count")
        await interaction.response.send_message(embed=embed)
    except Exception as e:
        await interaction.response.send_message(f"❌ Error loading leaderboard: {str(e)}", ephemeral=True)


# ============================================================================
# TRAINING LOGS SYSTEM
# ============================================================================

def _is_trainer(interaction: discord.Interaction) -> bool:
    if _has_unrestricted_command_role(interaction.user) or interaction.user.guild_permissions.administrator:
        return True
    return any(r.id == IDLE_ROLE_ID for r in interaction.user.roles)


class TrainingLogModal(discord.ui.Modal, title="✈️ Log Training Session"):
    summary = TextInput(
        label="Summary of concepts/skills taught",
        style=discord.TextStyle.paragraph,
        placeholder="e.g., IFR approach procedures, holding patterns, radio phraseology...",
        required=True,
        max_length=1500
    )
    duration = TextInput(
        label="⏱Session Duration (minutes)",
        placeholder="e.g., 60",
        required=True,
        max_length=5
    )
    remarks = TextInput(
        label="Remarks (optional)",
        style=discord.TextStyle.paragraph,
        placeholder="Any additional notes about the session...",
        required=False,
        max_length=1000
    )
    progress_notes = TextInput(
        label="Progress Notes (optional)",
        style=discord.TextStyle.paragraph,
        placeholder="What improved? What still needs work?",
        required=False,
        max_length=1000
    )
    feedback = TextInput(
        label="Feedback on trainee performance (optional)",
        style=discord.TextStyle.paragraph,
        placeholder="e.g., Excellent radio discipline, needs more practice on landings",
        required=False,
        max_length=1000
    )

    def __init__(self, channel: discord.TextChannel, trainee_id: int, trainee_name: str):
        super().__init__()
        self.channel = channel
        self.trainee_id = trainee_id
        self.trainee_name = trainee_name

    async def on_submit(self, interaction: discord.Interaction):
        try:
            duration_min = int(self.duration.value)
            if duration_min <= 0:
                raise ValueError
        except ValueError:
            await interaction.response.send_message("Duration must be a positive integer (minutes).", ephemeral=True)
            return

        log_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "trainer_id": interaction.user.id,
            "trainer_name": str(interaction.user),
            "trainee_id": self.trainee_id,
            "trainee_name": self.trainee_name,
            "summary": self.summary.value,
            "session_duration": duration_min,
            "remarks": self.remarks.value or None,
            "progress_notes": self.progress_notes.value or None,
            "feedback": self.feedback.value or None,
        }

        ch_id_str = str(self.channel.id)
        async with _training_logs_lock:
            if ch_id_str not in training_logs_data:
                training_logs_data[ch_id_str] = []
            training_logs_data[ch_id_str].append(log_entry)
            await asyncio.to_thread(_save_json_sync, TRAINING_LOGS_FILE, training_logs_data)

        embed = discord.Embed(
            title="Training Session Logged",
            description=f"Session with **{self.trainee_name}** logged successfully.",
            color=discord.Color.green(),
            timestamp=datetime.now(timezone.utc)
        )
        embed.add_field(name="Duration", value=f"{duration_min} minutes", inline=True)
        embed.add_field(name="Summary", value=self.summary.value[:200] + ("..." if len(self.summary.value) > 200 else ""), inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=False)

        await process_trainer_log_promotion(interaction.user, interaction.guild)


@bot.tree.command(name="training_log", description="Log a training session (trainers only, inside training ticket)")
async def training_log(interaction: discord.Interaction):
    if not _is_trainer(interaction):
        await interaction.response.send_message("❌ You need the required role to log training sessions.", ephemeral=True)
        return

    if not interaction.channel.name.startswith("training-"):
        await interaction.response.send_message("❌ This command can only be used inside a training ticket channel.", ephemeral=True)
        return

    async with _tickets_lock:
        ticket = tickets_data.get(str(interaction.channel.id))
    if not ticket or ticket.get("status") != "open":
        await interaction.response.send_message("❌ No active training ticket found for this channel.", ephemeral=True)
        return

    trainee_id = ticket["user_id"]
    trainee_name = "Unknown"
    trainee = interaction.guild.get_member(trainee_id)
    if trainee is None:
        try:
            trainee = await interaction.guild.fetch_member(trainee_id)
        except Exception:
            trainee = None
    if trainee is not None:
        trainee_name = trainee.display_name
    else:
        user = await _get_or_fetch_user(trainee_id)
        if user is not None:
            trainee_name = user.name

    modal = TrainingLogModal(interaction.channel, trainee_id, trainee_name)
    await interaction.response.send_modal(modal)


class TrainingLogView(discord.ui.View):
    def __init__(self, logs: list, channel_name: str, current_page: int = 0):
        super().__init__(timeout=120)
        self.logs = logs
        self.channel_name = channel_name
        self.current_page = current_page
        self.total_pages = max(1, len(logs))
        self.message: discord.Message = None

    def _get_embed(self) -> discord.Embed:
        log = self.logs[self.current_page]
        embed = discord.Embed(
            title=f"Training Log — {self.channel_name}",
            description=f"**Page {self.current_page + 1} / {self.total_pages}**",
            color=discord.Color.blue(),
            timestamp=datetime.fromisoformat(log["timestamp"])
        )
        embed.add_field(name="Trained by", value=f"{log['trainer_name']} (<@{log['trainer_id']}>)", inline=True)
        embed.add_field(name="Duration", value=f"{log['session_duration']} minutes", inline=True)
        embed.add_field(name="Summary", value=log["summary"], inline=False)
        if log.get("remarks"):
            embed.add_field(name="Remarks", value=log["remarks"], inline=False)
        if log.get("progress_notes"):
            embed.add_field(name="Progress Notes", value=log["progress_notes"], inline=False)
        if log.get("feedback"):
            embed.add_field(name="Feedback", value=log["feedback"], inline=False)
        embed.set_footer(text=f"Logged at • Trainee: {log['trainee_name']}")
        return embed

    async def _update_message(self, interaction: discord.Interaction):
        embed = self._get_embed()
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="◀ Previous", style=discord.ButtonStyle.primary)
    async def previous_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.current_page > 0:
            self.current_page -= 1
            await self._update_message(interaction)

    @discord.ui.button(label="Next ▶", style=discord.ButtonStyle.primary)
    async def next_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.current_page < self.total_pages - 1:
            self.current_page += 1
            await self._update_message(interaction)

    async def on_timeout(self):
        for child in self.children:
            child.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except:
                pass


@bot.tree.command(name="view_training_log", description="View all training logs for this ticket (trainers only)")
async def view_training_log(interaction: discord.Interaction):
    if not _is_trainer(interaction):
        await interaction.response.send_message("❌ You need the required role to view training logs.", ephemeral=True)
        return

    if not interaction.channel.name.startswith("training-"):
        await interaction.response.send_message("❌ This command can only be used inside a training ticket channel.", ephemeral=True)
        return

    ch_id_str = str(interaction.channel.id)
    async with _training_logs_lock:
        logs = training_logs_data.get(ch_id_str, [])

    if not logs:
        embed = discord.Embed(
            title="📋 Training Logs",
            description="No training sessions have been logged for this ticket yet.\nUse `/training_log` after a session.",
            color=discord.Color.orange()
        )
        await interaction.response.send_message(embed=embed, ephemeral=False)
        return

    logs_sorted = sorted(logs, key=lambda x: x["timestamp"])
    view = TrainingLogView(logs_sorted, interaction.channel.name, 0)
    await interaction.response.send_message(embed=view._get_embed(), view=view)
    view.message = await interaction.original_response()


# ============================================================================
# TRAINING LOG BETA — FORUM POSTS WITH TOPIC ROLLOVER
# ============================================================================

BETA_LOG_FORUM_ID = 1451656811047420094

BETA_TOPICS: dict[str, list[str]] = {
    "pilot": [
        "IFR Clearance + Radio Check",
        "Taxiing",
        "Frequency Handoffs",
        "SIDs",
        "Enroute",
        "Emergencies",
        "Approach Plates",
        "Landing Procedures",
        "Go-Arounds",
        "Holding Patterns",
        "Weather Briefing",
        "Airspace & NOTAMs",
    ],
    "atc": [
        "Radio Phraseology",
        "Ground Control",
        "Tower Clearances",
        "Departure Sequencing",
        "Approach Sequencing",
        "Conflict Detection",
        "Emergencies",
        "Controller Handoffs",
        "ATIS & Weather",
        "Traffic Management",
    ],
    "gc": [
        "Safety Procedures",
        "Marshalling Signals",
        "Baggage Handling",
        "Aircraft Servicing",
        "Fuel Procedures",
        "Equipment Checks",
        "Ramp Coordination",
        "Incident Reporting",
        "Radio Communication",
        "Passenger Handling",
    ],
}

BETA_TYPE_LABELS = {"pilot": "Pilot Training", "atc": "ATC Training", "gc": "Ground Crew Training"}
_BETA_PURPOSE_TO_TYPE = {
    "Flight Training": "pilot",
    "ATC Training": "atc",
    "Ground Crew Training": "gc",
}


def _is_training_dept(interaction: discord.Interaction) -> bool:
    """Training department only."""
    if _has_unrestricted_command_role(interaction.user):
        return True
    if any(r.id == IDLE_ROLE_ID for r in interaction.user.roles):
        return True
    dep = config.get("training_department_role")
    if dep:
        return any(r.id == int(dep) for r in interaction.user.roles)
    return False


def _beta_training_type(ticket: dict) -> str:
    purpose = (ticket.get("purpose") or "").strip()
    if purpose in _BETA_PURPOSE_TO_TYPE:
        return _BETA_PURPOSE_TO_TYPE[purpose]
    low = purpose.lower()
    if "atc" in low:
        return "atc"
    if "ground" in low:
        return "gc"
    return "pilot"


def _beta_forum() -> discord.ForumChannel | None:
    channel = bot.get_channel(BETA_LOG_FORUM_ID)
    return channel if isinstance(channel, discord.ForumChannel) else None


def _beta_pick_tag(forum: discord.ForumChannel, ttype: str) -> list:
    """Match the forum sub-forum tags (pilot / atc / ground) to the training type."""
    keys = {"pilot": ("pilot", "flight"), "atc": ("atc",), "gc": ("ground", "gc")}[ttype]
    for tag in forum.available_tags:
        low = tag.name.lower()
        if any(k in low for k in keys):
            return [tag]
    return []


def _beta_parse_topics(raw: str, count: int) -> tuple[list[int], list[str]]:
    picked: set[int] = set()
    bad: list[str] = []
    for token in re.split(r"[^0-9]+", raw or ""):
        if not token:
            continue
        number = int(token)
        if 1 <= number <= count:
            picked.add(number)
        else:
            bad.append(token)
    return sorted(picked), bad


def _beta_covered_for(rec: dict) -> list[int]:
    """Topics covered up to and including this log (rollover applies)."""
    ttype = rec["training_type"]
    trainee = int(rec["trainee_id"])
    rec_id = int(rec["id"])
    covered: set[int] = set(rec.get("topics") or [])
    for log_id, other in training_log_beta["logs"].items():
        try:
            other_id = int(log_id)
        except (TypeError, ValueError):
            continue
        if other_id >= rec_id:
            continue
        if other.get("trainee_id") != trainee or other.get("training_type") != ttype:
            continue
        covered.update(other.get("topics") or [])
    return sorted(covered)


def _beta_refresh_state(trainee_id: int, ttype: str) -> None:
    """Store the latest covered topics per trainee and type."""
    covered: set[int] = set()
    for other in training_log_beta["logs"].values():
        if other.get("trainee_id") == int(trainee_id) and other.get("training_type") == ttype:
            covered.update(other.get("topics") or [])
    training_log_beta["trainee_topics"][f"{int(trainee_id)}:{ttype}"] = sorted(covered)


def _beta_mirror_summary(rec: dict) -> str:
    """One-line summary kept in training_logs_data for stats and ticket views."""
    topics = BETA_TOPICS[rec["training_type"]]
    picked = rec.get("topics") or []
    names = ", ".join(topics[i - 1] for i in picked if 1 <= i <= len(topics))
    return "Topics: " + (names or "none") + (f" | Notes: {rec['notes']}" if rec.get("notes") else "")


def _beta_post_embed(rec: dict, guild: discord.Guild | None) -> discord.Embed:
    ttype = rec["training_type"]
    topics = BETA_TOPICS[ttype]
    covered = _beta_covered_for(rec)

    ticket_url = f"https://discord.com/channels/{guild.id}/{rec['ticket_id']}" if guild else ""
    ticket_name = rec.get("ticket_name") or "ticket"
    ticket_line = f"[{ticket_name}]({ticket_url})" if ticket_url else f"`{ticket_name}`"

    lines = [f"> {name} {'✅' if i in covered else ''}".rstrip()
             for i, name in enumerate(topics, 1)]
    description = (
        f"**Instructor:** <@{rec['trainer_id']}>\n"
        f"**Trainee:** <@{rec['trainee_id']}>\n"
        f"**Ticket:** {ticket_line}\n\n"
        f"__**Total Topics Covered:**__\n" + "\n".join(lines) + "\n\n"
        f"**Notes:** {rec.get('notes') or '*None*'}"
    )

    embed = discord.Embed(
        title=f"Training Log #{rec['id']}",
        description=description[:4096],
        color=discord.Color.teal(),
        timestamp=datetime.fromisoformat(rec["created_at"]),
    )
    embed.set_footer(text=f"{BETA_TYPE_LABELS[ttype]} • {len(covered)}/{len(topics)} topics covered")
    return embed


def _beta_start_embed(channel, ticket: dict, ttype: str) -> discord.Embed:
    topics = BETA_TOPICS[ttype]
    covered = training_log_beta["trainee_topics"].get(f"{int(ticket['user_id'])}:{ttype}", [])
    lines = [f"`{i}` {name}{' ✅' if i in covered else ''}" for i, name in enumerate(topics, 1)]
    embed = discord.Embed(
        title="✈️ Training Log (Beta)",
        description=(
            f"**Ticket:** {channel.mention}\n"
            f"**Trainee:** <@{ticket['user_id']}>\n"
            f"**Type:** {BETA_TYPE_LABELS[ttype]}\n\n"
            "__**Topics**__\n" + "\n".join(lines) +
            "\n\nPress the button and type the new topic numbers, like `1 4 6`."
        ),
        color=discord.Color.teal(),
    )
    return embed


async def _beta_create_post(interaction: discord.Interaction, rec: dict) -> discord.Thread:
    forum = _beta_forum()
    if forum is None:
        raise RuntimeError(
            f"Channel {BETA_LOG_FORUM_ID} is missing or is not a forum channel."
        )
    embed = _beta_post_embed(rec, interaction.guild)
    content = f"{interaction.user.mention} logged a session with <@{rec['trainee_id']}>."
    result = await forum.create_thread(
        name=f"Training Log #{rec['id']}",
        content=content,
        embed=embed,
        applied_tags=_beta_pick_tag(forum, rec["training_type"]),
    )
    return getattr(result, "thread", result)


class BetaLogModal(discord.ui.Modal):
    def __init__(self, channel, ticket: dict, ttype: str):
        super().__init__(title="✈️ Training Log (Beta)")
        self.channel = channel
        self.ticket = ticket
        self.ttype = ttype
        self.topics = TextInput(
            label="New topics covered (numbers)",
            placeholder="e.g. 1 4 6 — leave empty for no new topic",
            required=False,
            max_length=100,
        )
        self.notes = TextInput(
            label="Notes",
            style=discord.TextStyle.paragraph,
            placeholder="General notes about this session...",
            required=False,
            max_length=1500,
        )
        self.add_item(self.topics)
        self.add_item(self.notes)

    async def on_submit(self, interaction: discord.Interaction):
        topics = BETA_TOPICS[self.ttype]
        picked, bad = _beta_parse_topics(self.topics.value, len(topics))
        if bad:
            await interaction.response.send_message(
                f"❌ These numbers are not topics (1–{len(topics)}): {', '.join(bad)}",
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True)

        async with _beta_logs_lock:
            new_id = int(training_log_beta.get("counter", 0)) + 1
            training_log_beta["counter"] = new_id
            await save_json(TRAINING_LOG_BETA_FILE, training_log_beta)

        trainee_id = int(self.ticket["user_id"])
        rec = {
            "id": new_id,
            "ticket_id": str(self.channel.id),
            "ticket_name": self.channel.name,
            "trainer_id": interaction.user.id,
            "trainee_id": trainee_id,
            "training_type": self.ttype,
            "topics": picked,
            "notes": (self.notes.value or "").strip() or None,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "thread_id": None,
            "edited_at": None,
        }

        try:
            thread = await _beta_create_post(interaction, rec)
        except Exception as e:
            async with _beta_logs_lock:
                # Another submit may already have taken new_id + 1; keep its number.
                if training_log_beta.get("counter") == new_id:
                    training_log_beta["counter"] = new_id - 1
                    await save_json(TRAINING_LOG_BETA_FILE, training_log_beta)
            await interaction.followup.send(f"❌ Could not create the forum post: {e}", ephemeral=True)
            return

        rec["thread_id"] = str(thread.id)
        log_entry = {
            "timestamp": rec["created_at"],
            "trainer_id": interaction.user.id,
            "trainer_name": str(interaction.user),
            "trainee_id": trainee_id,
            "trainee_name": str(getattr(interaction.guild.get_member(trainee_id), "display_name", "") if interaction.guild else ""),
            "summary": _beta_mirror_summary(rec),
            "session_duration": 0,
            "remarks": None,
            "progress_notes": None,
            "feedback": None,
            "source": "training_log_beta",
            "beta_log_id": rec["id"],
        }

        async with _beta_logs_lock:
            training_log_beta["logs"][str(new_id)] = rec
            _beta_refresh_state(trainee_id, self.ttype)
            await save_json(TRAINING_LOG_BETA_FILE, training_log_beta)

        async with _training_logs_lock:
            training_logs_data.setdefault(str(self.channel.id), []).append(log_entry)
            await asyncio.to_thread(_save_json_sync, TRAINING_LOGS_FILE, training_logs_data)

        url = f"https://discord.com/channels/{interaction.guild.id}/{thread.id}" if interaction.guild else ""
        await interaction.followup.send(
            f"✅ Logged as **Training Log #{new_id}**." + (f" [Open post]({url})" if url else ""),
            ephemeral=True,
        )

        await process_trainer_log_promotion(interaction.user, interaction.guild)


class BetaStartView(discord.ui.View):
    def __init__(self, channel, ticket: dict, ttype: str):
        super().__init__(timeout=300)
        self.channel = channel
        self.ticket = ticket
        self.ttype = ttype

    @discord.ui.button(label="✍️ Open log form", style=discord.ButtonStyle.primary)
    async def open_form(self, interaction: discord.Interaction, _button):
        await interaction.response.send_modal(BetaLogModal(self.channel, self.ticket, self.ttype))


@bot.tree.command(name="training_log_beta", description="Log a training session as a forum post (training dept only)")
async def training_log_beta_command(interaction: discord.Interaction):
    if not _is_training_dept(interaction):
        await interaction.response.send_message("❌ Training department only.", ephemeral=True)
        return

    if not getattr(interaction.channel, "name", "").startswith("training-"):
        await interaction.response.send_message("❌ This command only works inside a training ticket.", ephemeral=True)
        return

    async with _tickets_lock:
        ticket = tickets_data.get(str(interaction.channel.id))
    if not ticket or ticket.get("status") != "open":
        await interaction.response.send_message("❌ No active training ticket found for this channel.", ephemeral=True)
        return
    if ticket.get("stage") != "training":
        await interaction.response.send_message(
            "❌ Move the ticket to training first with `/proceed_training`.", ephemeral=True
        )
        return

    if _beta_forum() is None:
        await interaction.response.send_message(
            "❌ The training log forum channel was not found or is not a forum.", ephemeral=True
        )
        return

    ttype = _beta_training_type(ticket)
    await interaction.response.send_message(
        embed=_beta_start_embed(interaction.channel, ticket, ttype),
        view=BetaStartView(interaction.channel, ticket, ttype),
        ephemeral=True,
    )


async def _beta_update_embed_for(rec: dict, guild: discord.Guild | None) -> bool:
    """Edit the forum post of one log. Best effort: returns False on failure."""
    if not rec.get("thread_id"):
        return False
    forum = _beta_forum()
    thread = forum.get_thread(int(rec["thread_id"])) if forum else None
    if thread is None:
        thread = await _get_or_fetch_channel(int(rec["thread_id"]))
    if thread is None:
        print("⚠️ Could not fetch beta log thread")
        return False
    try:
        message = await thread.fetch_message(thread.id)
        await message.edit(embed=_beta_post_embed(rec, guild))
        return True
    except Exception as e:
        print(f"⚠️ Could not edit beta log post: {e}")
        return False


class BetaEditLogModal(discord.ui.Modal):
    def __init__(self, rec: dict):
        super().__init__(title="✏️ Edit Training Log")
        self.rec = rec
        self.topics = TextInput(
            label="Topics covered this session",
            default=" ".join(str(i) for i in (rec.get("topics") or [])),
            placeholder="e.g. 1 4 6",
            required=False,
            max_length=100,
        )
        self.notes = TextInput(
            label="Notes",
            style=discord.TextStyle.paragraph,
            default=rec.get("notes") or "",
            required=False,
            max_length=1500,
        )
        self.add_item(self.topics)
        self.add_item(self.notes)

    async def on_submit(self, interaction: discord.Interaction):
        rec = self.rec
        ttype = rec["training_type"]
        picked, bad = _beta_parse_topics(self.topics.value, len(BETA_TOPICS[ttype]))
        if bad:
            await interaction.response.send_message(
                f"❌ These numbers are not topics (1–{len(BETA_TOPICS[ttype])}): {', '.join(bad)}",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)

        rec["topics"] = picked
        rec["notes"] = (self.notes.value or "").strip() or None
        rec["edited_at"] = datetime.now(timezone.utc).isoformat()

        async with _beta_logs_lock:
            training_log_beta["logs"][str(rec["id"])] = rec
            _beta_refresh_state(rec["trainee_id"], ttype)
            await save_json(TRAINING_LOG_BETA_FILE, training_log_beta)
            same_trainee = [
                other for other in training_log_beta["logs"].values()
                if other is not rec
                and other.get("trainee_id") == rec["trainee_id"]
                and other.get("training_type") == ttype
            ]

        # Keep the old training_logs_data copy in step (views, stats, promotions).
        async with _training_logs_lock:
            for entry in training_logs_data.get(str(rec["ticket_id"]), []):
                if entry.get("source") != "training_log_beta":
                    continue
                if entry.get("beta_log_id") == rec["id"] or (
                    entry.get("beta_log_id") is None and entry.get("timestamp") == rec["created_at"]
                ):
                    entry["summary"] = _beta_mirror_summary(rec)
                    break
            await asyncio.to_thread(_save_json_sync, TRAINING_LOGS_FILE, training_logs_data)

        edited = await _beta_update_embed_for(rec, interaction.guild)

        # Later logs inherit topics from this one, so their posts need a refresh too.
        for other in same_trainee:
            if int(other.get("id", 0)) > int(rec["id"]):
                await _beta_update_embed_for(other, interaction.guild)

        await interaction.followup.send(
            f"✅ Updated **Training Log #{rec['id']}**." + ("" if edited else " Data saved, but the forum post could not be edited."),
            ephemeral=True,
        )


async def _open_edit_modal(interaction: discord.Interaction, rec: dict):
    if (
        interaction.user.id != rec["trainer_id"]
        and not interaction.user.guild_permissions.administrator
        and not _has_unrestricted_command_role(interaction.user)
    ):
        await interaction.response.send_message("❌ Only the instructor who wrote this log can edit it.", ephemeral=True)
        return
    await interaction.response.send_modal(BetaEditLogModal(rec))


class BetaEditSelect(discord.ui.Select):
    def __init__(self, records: list[dict]):
        self.records = records
        options = [
            discord.SelectOption(
                label=f"Training Log #{rec['id']}",
                value=str(rec["id"]),
                description=f"{BETA_TYPE_LABELS[rec['training_type']]} • {rec['created_at'][:10]}",
            )
            for rec in records[:25]
        ]
        super().__init__(placeholder="Pick the log to edit...", options=options, min_values=1, max_values=1)

    async def callback(self, interaction: discord.Interaction):
        rec = next((r for r in self.records if str(r["id"]) == self.values[0]), None)
        if rec is None:
            await interaction.response.send_message("❌ Log not found.", ephemeral=True)
            return
        await _open_edit_modal(interaction, rec)


class BetaEditSelectView(discord.ui.View):
    def __init__(self, records: list[dict]):
        super().__init__(timeout=300)
        self.add_item(BetaEditSelect(records))


@bot.tree.command(name="edit_training_log", description="Edit one of your training logs (training dept only)")
async def edit_training_log(interaction: discord.Interaction):
    if not _is_training_dept(interaction):
        await interaction.response.send_message("❌ Training department only.", ephemeral=True)
        return

    if not getattr(interaction.channel, "name", "").startswith("training-"):
        await interaction.response.send_message("❌ This command only works inside a training ticket.", ephemeral=True)
        return

    ticket_id = str(interaction.channel.id)
    records = [rec for rec in training_log_beta["logs"].values() if rec.get("ticket_id") == ticket_id]
    records.sort(key=lambda r: r["id"])
    if not _has_unrestricted_command_role(interaction.user) and not interaction.user.guild_permissions.administrator:
        records = [r for r in records if r.get("trainer_id") == interaction.user.id]

    if not records:
        await interaction.response.send_message("📋 You have no training logs on this ticket.", ephemeral=True)
        return

    if len(records) == 1:
        await _open_edit_modal(interaction, records[0])
        return

    embed = discord.Embed(
        title="✏️ Edit Training Log",
        description="Pick the log you want to edit.",
        color=discord.Color.teal(),
    )
    await interaction.response.send_message(embed=embed, view=BetaEditSelectView(records), ephemeral=True)


@bot.tree.command(name="training_log_posts", description="Show links to every training log post from this ticket")
async def training_log_posts(interaction: discord.Interaction):
    if not _is_training_dept(interaction):
        await interaction.response.send_message("❌ Training department only.", ephemeral=True)
        return

    if not getattr(interaction.channel, "name", "").startswith("training-"):
        await interaction.response.send_message("❌ This command only works inside a training ticket.", ephemeral=True)
        return

    ticket_id = str(interaction.channel.id)
    records = [rec for rec in training_log_beta["logs"].values() if rec.get("ticket_id") == ticket_id]
    records.sort(key=lambda r: r["id"])

    if not records:
        await interaction.response.send_message("📋 No training log posts for this ticket yet.", ephemeral=True)
        return

    lines = []
    for rec in records:
        when = rec.get("created_at", "")[:16].replace("T", " ")
        url = (f"https://discord.com/channels/{interaction.guild_id}/{rec['thread_id']}"
               if rec.get("thread_id") else "")
        name = f"Training Log #{rec['id']}"
        lines.append(f"• [{name}]({url}) — {when} UTC — <@{rec['trainer_id']}>" if url
                     else f"• {name} — {when} UTC — <@{rec['trainer_id']}>")

    embed = discord.Embed(
        title=f"🗂️ Training Log Posts — {interaction.channel.name}",
        description="\n".join(lines)[:4096],
        color=discord.Color.teal(),
    )
    await interaction.response.send_message(embed=embed, ephemeral=True)


# ============================================================================
# TRAINER STATS PANEL
# ============================================================================

# Only this ID (a user ID or a role ID) may open the trainer stats panel.
TRAINER_STATS_ADMIN_ID = 1451656810451828845


def _can_view_trainer_stats(interaction: discord.Interaction) -> bool:
    if _has_unrestricted_command_role(interaction.user) or interaction.user.id == TRAINER_STATS_ADMIN_ID:
        return True
    return any(r.id == TRAINER_STATS_ADMIN_ID
               for r in getattr(interaction.user, "roles", []) or [])


async def build_trainer_stats_snapshot() -> dict:
    """Read every training log once and group it per trainer."""
    async with _training_logs_lock:
        logs_by_channel = {ch: list(entries) for ch, entries in training_logs_data.items()}

    stats: dict[str, dict] = {}
    for channel_id, entries in logs_by_channel.items():
        for log in entries:
            trainer_id = log.get("trainer_id")
            if not trainer_id:
                continue
            tid = str(trainer_id)
            entry = stats.get(tid)
            if entry is None:
                entry = stats[tid] = {
                    "id": int(trainer_id),
                    "name": log.get("trainer_name") or f"<@{trainer_id}>",
                    "sessions": 0,
                    "minutes": 0,
                    "trainees": set(),
                    "tickets": set(),
                    "first": None,
                    "last": None,
                    "recent": [],
                }
            entry["sessions"] += 1
            entry["minutes"] += int(log.get("session_duration") or 0)
            if log.get("trainee_id"):
                entry["trainees"].add(str(log["trainee_id"]))
            entry["tickets"].add(channel_id)
            ts = log.get("timestamp")
            if ts:
                if entry["first"] is None or ts < entry["first"]:
                    entry["first"] = ts
                if entry["last"] is None or ts > entry["last"]:
                    entry["last"] = ts
            entry["recent"].append((channel_id, log))

    for tid, entry in stats.items():
        entry["completed"] = trainer_stats_data.get(tid, {}).get("completed_tickets", 0)
        entry["recent"].sort(key=lambda item: item[1].get("timestamp") or "", reverse=True)
    return stats


def _fmt_ts(ts) -> str:
    if not ts:
        return "Unknown"
    try:
        return datetime.fromisoformat(ts).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return str(ts)


def _trainer_overview_embed(stats: dict) -> discord.Embed:
    total_sessions = sum(e["sessions"] for e in stats.values())
    total_minutes = sum(e["minutes"] for e in stats.values())
    embed = discord.Embed(
        title="🧑‍✈️ Trainer Stats",
        description=(
            f"**{len(stats)}** trainer(s) • **{total_sessions}** session(s) • "
            f"**{total_minutes // 60}h {total_minutes % 60}m** taught in total\n"
            "Pick a trainer below to see their logs."
        ),
        color=discord.Color.teal(),
    )
    ordered = sorted(stats.values(), key=lambda e: (e["sessions"], e["minutes"]), reverse=True)
    for entry in ordered[:24]:
        last_ts = entry["recent"][0][1].get("timestamp") if entry["recent"] else None
        embed.add_field(
            name=entry["name"][:100] or f"<@{entry['id']}>",
            value=(
                f"Sessions: **{entry['sessions']}** • Time: **{entry['minutes']} min** • "
                f"Trainees: **{len(entry['trainees'])}** • Tickets closed: **{entry['completed']}**"
                f"\nLast session: {_fmt_ts(last_ts)}"
            ),
            inline=False,
        )
    if len(ordered) > 24:
        embed.set_footer(text=f"Showing 24 of {len(ordered)} trainers")
    return embed


def _trainer_detail_embed(entry: dict, guild: discord.Guild) -> discord.Embed:
    avg = entry["minutes"] // entry["sessions"] if entry["sessions"] else 0
    embed = discord.Embed(
        title=f"🧑‍✈️ {entry['name']}",
        color=discord.Color.teal(),
        timestamp=datetime.now(timezone.utc),
    )
    embed.add_field(name="Sessions logged", value=str(entry["sessions"]), inline=True)
    embed.add_field(name="Total time",      value=f"{entry['minutes']} min", inline=True)
    embed.add_field(name="Average session", value=f"{avg} min", inline=True)
    embed.add_field(name="Trainees taught", value=str(len(entry["trainees"])), inline=True)
    embed.add_field(name="Tickets closed",  value=str(entry["completed"]), inline=True)
    embed.add_field(name="First session",   value=_fmt_ts(entry["first"]), inline=True)
    embed.add_field(name="Last session",    value=_fmt_ts(entry["last"]), inline=True)

    lines = []
    for channel_id, log in entry["recent"][:5]:
        channel = guild.get_channel(int(channel_id)) if channel_id.isdigit() else None
        where = channel.mention if channel else f"`{channel_id}`"
        summary = str(log.get("summary") or "")[:160]
        lines.append(
            f"• {_fmt_ts(log.get('timestamp'))} — {log.get('session_duration', 0)} min in {where}\n"
            f"  {summary}"
        )
    embed.add_field(name="Recent sessions", value=("\n".join(lines) if lines else "None")[:1024], inline=False)
    return embed


class TrainerStatsSelect(discord.ui.Select):
    def __init__(self, stats: dict):
        ordered = sorted(stats.values(), key=lambda e: e["sessions"], reverse=True)[:25]
        options = [
            discord.SelectOption(
                label=(entry["name"] or f"<@{entry['id']}>")[:100],
                value=str(entry["id"]),
                description=(
                    f"{entry['sessions']} session{'s' if entry['sessions'] != 1 else ''} • "
                    f"{entry['minutes']} min"
                )[:100],
            )
            for entry in ordered
        ] or [discord.SelectOption(label="No sessions logged", value="none")]
        super().__init__(placeholder="Open a trainer's logs...", options=options,
                         min_values=1, max_values=1)
        self.stats = stats

    async def callback(self, interaction: discord.Interaction):
        value = self.values[0]
        entry = self.stats.get(value)
        if value == "none" or entry is None:
            await interaction.response.send_message("No data for this trainer.", ephemeral=True)
            return
        await interaction.response.edit_message(
            embed=_trainer_detail_embed(entry, interaction.guild),
            view=TrainerDetailView(self.stats),
        )


class TrainerStatsView(discord.ui.View):
    def __init__(self, stats: dict):
        super().__init__(timeout=300)
        self.stats = stats
        self.add_item(TrainerStatsSelect(stats))


class TrainerDetailView(discord.ui.View):
    def __init__(self, stats: dict):
        super().__init__(timeout=300)
        self.stats = stats
        self.add_item(TrainerStatsSelect(stats))

    @discord.ui.button(label="◀ All trainers", style=discord.ButtonStyle.secondary)
    async def back_button(self, interaction: discord.Interaction, _button):
        await interaction.response.edit_message(
            embed=_trainer_overview_embed(self.stats),
            view=TrainerStatsView(self.stats),
        )


@bot.tree.command(name="trainer_stats", description="Panel with each trainer's training logs and stats")
async def trainer_stats(interaction: discord.Interaction):
    if not _can_view_trainer_stats(interaction):
        await interaction.response.send_message("❌ You don't have permission to use this command.", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True)
    stats = await build_trainer_stats_snapshot()
    if not stats:
        await interaction.followup.send("📋 No training sessions have been logged yet.", ephemeral=True)
        return
    await interaction.followup.send(
        embed=_trainer_overview_embed(stats),
        view=TrainerStatsView(stats),
        ephemeral=True,
    )


@tasks.loop(hours=1)
async def flight_cache_cleanup():
    """Report cache use and free unused objects. The cache itself stays warm."""
    if _shutdown_flag:
        return
    try:
        if hasattr(bot, 'db') and bot.db:
            print(f"📈 Flight cache: {bot.db._cache.stats()}")
            gc.collect()
    except Exception as e:
        print(f"⚠️ Flight cache cleanup error: {e}")

@flight_cache_cleanup.before_loop
async def before_flight_cleanup():
    await bot.wait_until_ready()


# ============================================================================
# RUN
# ============================================================================

if __name__ == "__main__":
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        print("❌ DISCORD_TOKEN not set in .env")
    else:
        print("🚀 Starting bot...")
        try:
            import uvloop
            uvloop.install()
            print("⚡ uvloop enabled")
        except ImportError:
            pass
        try:
            bot.run(token)
        except discord.errors.LoginFailure:
            print("❌ Invalid token!")
        except Exception as e:
            print(f"❌ Fatal error: {e}")
