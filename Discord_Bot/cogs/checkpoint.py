import logging
import discord
from discord.ext import commands

log = logging.getLogger("bot.checkpoint")

# Who looks at a message, in this order. The first one that deals with it ends the search, so nobody is
# punished twice for one message. Each is (feature, method, whether it also looks at edited messages).
MESSAGE_CHECKS = (
    ("HoneypotCog", "check_message", False),
    ("ModerationCog", "check_message", True),   # Muted members
    ("AntiSpamCog", "check_spam", False),
    ("FilterCog", "check_message", True),
    ("AntiSpamCog", "check_invites", True),
)

class CheckpointCog(commands.Cog):
    """Every message passes through here once. The features decide what isn't allowed; this decides who gets asked first."""

    def __init__(self, bot):
        self.bot = bot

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

async def setup(bot):
    await bot.add_cog(CheckpointCog(bot))
