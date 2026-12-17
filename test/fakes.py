"""Small fake Discord objects used by the tests.

They copy only the parts of discord.py that main.py touches: ids, names,
roles, permissions, and the async send / edit calls.
"""

from __future__ import annotations

import types


# ---------------------------------------------------------------------------
# Async call recorder
# ---------------------------------------------------------------------------

class Recorder:
    """Stands in for an async function and remembers how it was called."""

    def __init__(self, result=None):
        self.calls: list[tuple[tuple, dict]] = []
        self.result = result

    async def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self.result

    @property
    def called(self) -> bool:
        return bool(self.calls)

    @property
    def last(self):
        return self.calls[-1] if self.calls else ((), {})


# ---------------------------------------------------------------------------
# Messages, channels, roles, members, guilds
# ---------------------------------------------------------------------------

class FakeMessage:
    def __init__(self, content: str = "", author=None, channel=None):
        self.content = content
        self.author = author
        self.channel = channel
        self.id = 9001
        self.edits: list[dict] = []
        self.deleted = False

    async def edit(self, **kwargs):
        self.edits.append(kwargs)
        return self

    async def delete(self):
        self.deleted = True


class FakeCategory:
    def __init__(self, cid: int, name: str):
        self.id = cid
        self.name = name
        self.channels: list = []

    def __str__(self):
        return self.name


class FakeChannel:
    def __init__(self, cid: int = 500, name: str = "training-1", guild=None, category=None):
        self.id = cid
        self.name = name
        self.mention = f"<#{cid}>"
        self.guild = guild
        self.category = category
        self.topic = None
        self.threads: list = []
        self.sent: list[dict] = []
        self.edits: list[dict] = []
        self.deleted = False
        self.created_threads: list[dict] = []

    async def send(self, content=None, **kwargs):
        self.sent.append({"content": content, **kwargs})
        return FakeMessage(content or "", channel=self)

    async def edit(self, **kwargs):
        self.edits.append(kwargs)
        return self

    async def delete(self, *args, **kwargs):
        self.deleted = True

    async def set_permissions(self, *args, **kwargs):
        return None

    async def create_thread(self, **kwargs):
        self.created_threads.append(kwargs)
        thread = FakeThread(len(self.created_threads), kwargs.get("name", "thread"), self)
        self.threads.append(thread)
        return types.SimpleNamespace(thread=thread, message=FakeMessage())

    def history(self, limit=None, oldest_first=True):
        async def _gen():
            for item in []:
                yield item
        return _gen()

    def __str__(self):
        return self.name


class FakeThread(FakeChannel):
    def __init__(self, tid: int, name: str, parent=None):
        super().__init__(cid=tid, name=name, guild=getattr(parent, "guild", None))
        self.parent = parent
        self.messages: dict[int, FakeMessage] = {}

    async def fetch_message(self, message_id: int):
        return self.messages.setdefault(message_id, FakeMessage())


class FakePermissions:
    def __init__(self, **overrides):
        self.administrator = False
        self.manage_messages = False
        self.kick_members = False
        self.ban_members = False
        self.manage_roles = False
        self.manage_channels = False
        self.manage_guild = False
        self.moderate_members = False
        self.manage_nicknames = False
        for key, value in overrides.items():
            setattr(self, key, value)


class FakeRole:
    def __init__(self, rid: int, name: str = "role"):
        self.id = rid
        self.name = name
        self.mention = f"<@&{rid}>"
        self.position = 1

    def __str__(self):
        return self.name


class FakeMember:
    def __init__(self, uid: int = 100, name: str = "user", guild=None,
                 roles=None, permissions=None, admin: bool = False):
        self.id = uid
        self.name = name
        self.display_name = name
        self.mention = f"<@{uid}>"
        self.guild = guild
        self.roles = list(roles or [])
        self.guild_permissions = permissions or FakePermissions(administrator=admin)
        self.avatar = None
        self.default_avatar = types.SimpleNamespace(url="https://cdn/default.png")
        self.discriminator = "0000"
        self.created_at = None
        self.joined_at = None
        self.bot = False
        self.top_role = self.roles[-1] if self.roles else FakeRole(0, "none")
        self.sent: list[dict] = []
        self.added_roles: list = []
        self.removed_roles: list = []
        self.kicked = False
        self.banned = False
        self.nick = None

    def __str__(self):
        return f"{self.name}#{self.discriminator}"

    async def send(self, content=None, **kwargs):
        self.sent.append({"content": content, **kwargs})
        return FakeMessage(content or "", author=self)

    async def add_roles(self, *roles, **kwargs):
        self.added_roles.extend(roles)

    async def remove_roles(self, *roles, **kwargs):
        self.removed_roles.extend(roles)

    async def kick(self, *args, **kwargs):
        self.kicked = True

    async def ban(self, *args, **kwargs):
        self.banned = True

    async def edit(self, **kwargs):
        self.nick = kwargs.get("nick", self.nick)

    async def timeout(self, *args, **kwargs):
        return None


class FakeGuild:
    def __init__(self, gid: int = 999, name: str = "Test Guild"):
        self.id = gid
        self.name = name
        self.members: list[FakeMember] = []
        self.channels: list[FakeChannel] = []
        self.roles: list[FakeRole] = []
        self.categories: list[FakeCategory] = []
        self.default_role = FakeRole(1, "@everyone")
        self.owner_id = 1
        self.me = FakeMember(2, "bot", guild=self)
        self.unbanned: list = []

    def get_member(self, uid):
        return next((m for m in self.members if m.id == uid), None)

    def get_role(self, rid):
        return next((r for r in self.roles if r.id == rid), None)

    def get_channel(self, cid):
        return next((c for c in self.channels if c.id == cid), None)

    async def fetch_member(self, uid):
        member = self.get_member(uid)
        if member is None:
            raise LookupError(f"member {uid} not found")
        return member

    async def create_text_channel(self, name, **kwargs):
        channel = FakeChannel(len(self.channels) + 100, name, guild=self,
                              category=kwargs.get("category"))
        self.channels.append(channel)
        return channel

    async def create_category(self, name, **kwargs):
        category = FakeCategory(len(self.categories) + 600, name)
        self.categories.append(category)
        return category

    async def create_role(self, name, **kwargs):
        role = FakeRole(len(self.roles) + 300, name)
        self.roles.append(role)
        return role

    async def unban(self, user, reason=None):
        self.unbanned.append(user)


# ---------------------------------------------------------------------------
# Interaction
# ---------------------------------------------------------------------------

class FakeResponse:
    def __init__(self):
        self.messages: list[dict] = []
        self.modals: list = []
        self.deferred = 0
        self.original: FakeMessage | None = None

    async def send_message(self, content=None, **kwargs):
        self.messages.append({"content": content, **kwargs})
        return FakeMessage(content or "")

    async def defer(self, **kwargs):
        self.deferred += 1

    async def send_modal(self, modal):
        self.modals.append(modal)

    async def edit_message(self, **kwargs):
        self.messages.append(kwargs)

    def is_done(self) -> bool:
        return bool(self.messages or self.modals or self.deferred)


class FakeFollowup:
    def __init__(self):
        self.messages: list[dict] = []

    async def send(self, content=None, **kwargs):
        self.messages.append({"content": content, **kwargs})
        return FakeMessage(content or "")


class FakeInteraction:
    def __init__(self, user=None, guild=None, channel=None, client=None):
        self.user = user or FakeMember()
        self.guild = guild or FakeGuild()
        self.channel = channel or FakeChannel(guild=self.guild)
        self.client = client
        self.guild_id = getattr(self.guild, "id", None)
        self.id = 1234
        self.locale = "en-US"
        self.response = FakeResponse()
        self.followup = FakeFollowup()

    async def original_response(self):
        message = FakeMessage()
        self.response.original = message
        return message

    async def edit_original_response(self, **kwargs):
        return FakeMessage()

    def text(self) -> str:
        """All text the handler sent back to the user, embeds included."""
        parts = []
        for message in self.response.messages + self.followup.messages:
            parts.append(message.get("content") or "")
            embed = message.get("embed")
            if embed is not None:
                parts.append(embed.title or "")
                parts.append(embed.description or "")
                parts.extend(f"{f.name}: {f.value}" for f in embed.fields)
        return "\n".join(p for p in parts if p)


def make_interaction(*, uid: int = 100, admin: bool = False, staff: bool = False,
                     channel_name: str = "training-1", roles=None,
                     guild: FakeGuild | None = None) -> FakeInteraction:
    guild = guild or FakeGuild()
    perms = FakePermissions(administrator=admin)
    role_list = list(roles or [])
    if staff:
        role_list.append(FakeRole(1400000000000000001, "staff"))
    member = FakeMember(uid, "tester", guild=guild, roles=role_list, permissions=perms)
    guild.members.append(member)
    channel = FakeChannel(501, channel_name, guild=guild)
    guild.channels.append(channel)
    return FakeInteraction(user=member, guild=guild, channel=channel)
