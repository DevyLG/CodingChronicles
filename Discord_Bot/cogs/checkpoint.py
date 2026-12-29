import logging
import discord
from discord.ext import commands

log = logging.getLogger("bot.checkpoint")

# Who looks at a message, in this order. The first one that deals with it ends the search, so nobody is
# punished twice for one message. Each is (feature, method, whether it also looks at edited messages).
MESSAGE_CHECKS = (
    ("HoneypotCog", "check_message", False),
    ("MutesCog", "check_message", True),
    ("AntiSpamCog", "check_spam", False),
    ("FilterCog", "check_message", True),
    ("AntiSpamCog", "check_invites", True),
)

# What happens to a new member once Join Shield lets them stay, in this order
WELCOME_STEPS = (
    ("MutesCog", "restore_mute"),
    ("name", "enforce"),
    ("autorole", "give_roles"),
    ("welcome", "say_welcome"),
)

class CheckpointCog(commands.Cog):
    """Every message and new member passes through here once. The features decide what isn't allowed; this decides who gets asked first.

    The audit log and raid protection listen for themselves, because they also count the people who are kicked.
    """

    def __init__(self, bot):
        self.bot = bot
        self.not_welcomed: set[tuple[int, int]] = set()  # (server, member) of people who joined but weren't let in yet

    async def ask(self, feature: str, method: str, *args) -> bool:
        """Whether a feature dealt with it. One that is broken or didn't load is skipped, so the others keep working."""
        cog = self.bot.get_cog(feature)
        if not cog:
            return False
        try:
            return bool(await getattr(cog, method)(*args))
        except Exception:
            log.exception("%s.%s failed", feature, method)
            return False

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if not message.guild or message.author == self.bot.user:
            return
        for feature, method, _ in MESSAGE_CHECKS:
            if await self.ask(feature, method, message):
                return
        await self.ask("ModerationCog", "add_vote_reactions", message)
        await self.ask("EconomyCog", "earn_from_chat", message)

    @commands.Cog.listener()
    async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent):
        """Re-checks edited messages, including ones too old to be cached."""
        message = payload.message
        # Link previews and pins also raise this event; only real edits set edited_at
        if not message.guild or message.author == self.bot.user or message.edited_at is None:
            return
        if payload.cached_message and payload.cached_message.content == message.content:
            return
        for feature, method, checks_edits in MESSAGE_CHECKS:
            if checks_edits and await self.ask(feature, method, message):
                return

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        key = (member.guild.id, member.id)
        self.not_welcomed.add(key)
        if await self.ask("ProtectionCog", "check_member", member):
            return
        self.not_welcomed.discard(key)
        if not member.guild.get_member(member.id):
            return  # They left in the meantime
        for feature, method in WELCOME_STEPS:
            await self.ask(feature, method, member)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        key = (member.guild.id, member.id)
        if key in self.not_welcomed:
            self.not_welcomed.discard(key)  # Nobody saw them arrive, so there is no goodbye either
        else:
            await self.ask("welcome", "say_goodbye", member)

async def setup(bot):
    await bot.add_cog(CheckpointCog(bot))
