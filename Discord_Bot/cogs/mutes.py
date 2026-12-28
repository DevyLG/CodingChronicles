import datetime
import logging
import time
import discord
from discord import app_commands
from discord.ext import commands, tasks
from cogs.logs import log_mod_action, send_log
from cogs.utils import DURATION_HELP, apply_timeout, check_is_allowed, deny_if_outranked, parse_duration, truncate, user_label

log = logging.getLogger("bot.mutes")

MAX_TIMEOUT = datetime.timedelta(days=28) - datetime.timedelta(minutes=5)  # Discord allows 28 days
RENEW_AFTER = datetime.timedelta(days=1)

class MutesCog(commands.Cog):
    """Everything about mutes. Others only need mute(), unmute() and bot.is_muted(), which do every step themselves.

    A mute is a Discord timeout, so it holds even while the bot is offline. The database remembers it because
    timeouts can't be longer than 28 days. Where Discord refuses a timeout (administrators, higher roles),
    the bot deletes the member's messages and mutes them in voice instead. It remembers who it muted in voice
    (voice_muted_members), so it never lifts a voice mute that staff set by hand.
    """

    def __init__(self, bot):
        self.bot = bot
        self.unmuting: set[tuple[int, int]] = set()  # (server, member) whose timeout the bot is removing right now

    async def cog_load(self):
        self.timed_mute_check_loop.start()
        self.renew_timeouts_loop.start()

    async def cog_unload(self):
        self.timed_mute_check_loop.cancel()
        self.renew_timeouts_loop.cancel()

    def timeout_end(self, ends: int | None) -> datetime.datetime:
        """When the mute ends, or the latest moment Discord allows."""
        latest = discord.utils.utcnow() + MAX_TIMEOUT
        return min(latest, datetime.datetime.fromtimestamp(ends, datetime.timezone.utc)) if ends else latest

    @tasks.loop(hours=1)
    async def renew_timeouts_loop(self):
        """Extends timeouts of long mutes, and adds them to mutes from before the bot used timeouts."""
        try:
            now = discord.utils.utcnow()
            timers = await self.bot.db.async_get_timed_mutes()
            for guild_id, user_ids in list(self.bot.muted_members.items()):
                guild = self.bot.get_guild(guild_id)
                for user_id in list(user_ids) if guild else ():
                    member = guild.get_member(user_id)
                    ends = timers.get((guild_id, user_id))
                    if not member or (ends and ends <= now.timestamp()):
                        continue
                    until = self.timeout_end(ends)
                    if not member.is_timed_out() or until - member.timed_out_until > RENEW_AFTER:
                        await apply_timeout(member, until, "Still muted")
        except Exception:
            log.exception("Error while renewing timeouts")

    @renew_timeouts_loop.before_loop
    async def before_renew_timeouts_loop(self):
        await self.bot.wait_until_ready()

    # --- Changing a mute ---

    async def mute(self, member: discord.Member, ends: int | None, reason: str) -> tuple[bool, bool]:
        """Mutes until the time ends, or for good.

        Returns (timed_out, silent_in_voice). Without a timeout, the bot deletes their messages and mutes them in voice.
        """
        guild_id = member.guild.id
        # Timer first: if anything fails after this, they are at least never muted forever by accident
        if ends:
            await self.bot.db.async_set_timed_mute(guild_id, member.id, ends)
        else:
            await self.bot.db.async_remove_timed_mute(guild_id, member.id)
        await self.bot.add_to("muted_members", guild_id, member.id)
        if await apply_timeout(member, self.timeout_end(ends), reason):
            return True, True
        if not member.voice or member.voice.mute:
            return False, True
        try:
            await self.mute_in_voice(member, reason)
            return False, True
        except discord.HTTPException:
            return False, False

    async def unmute(self, member: discord.Member, reason: str) -> bool:
        """Ends the mute and its timeout. Returns False, leaving them muted, if Discord refused to remove the timeout."""
        key = (member.guild.id, member.id)
        if member.is_timed_out():
            self.unmuting.add(key)
            try:
                await member.timeout(None, reason=truncate(reason, 512))
            except discord.HTTPException as e:
                log.warning("Could not remove the timeout of %s in %s: %s", member, member.guild.name, e)
                return False
            finally:
                self.unmuting.discard(key)
        await self.forget_mute(*key, member, reason)
        return True

    async def forget_mute(self, guild_id: int, user_id: int, member: discord.Member | None, reason: str):
        """Everything about ending a mute except the timeout, which may have ended by itself."""
        await self.bot.remove_from("muted_members", guild_id, user_id)
        if member and member.voice:
            try:
                await self.unmute_in_voice(member, member.voice, reason)
            except discord.HTTPException:
                pass  # Tried again on their next voice update
        # Last, so an error above is retried instead of leaving them muted
        await self.bot.db.async_remove_timed_mute(guild_id, user_id)

    async def mute_in_voice(self, member: discord.Member, reason: str):
        await member.edit(mute=True, reason=truncate(reason, 512))
        await self.bot.add_to("voice_muted_members", member.guild.id, member.id)

    async def unmute_in_voice(self, member: discord.Member, voice: discord.VoiceState, reason: str):
        """Lifts a voice mute that came from the bot. Discord only allows it while they are in voice."""
        if not self.bot.has("voice_muted_members", member.guild.id, member.id):
            return
        if voice.mute:
            await member.edit(mute=False, reason=truncate(reason, 512))
        await self.bot.remove_from("voice_muted_members", member.guild.id, member.id)

    @tasks.loop(seconds=15)
    async def timed_mute_check_loop(self):
        try:
            due = await self.bot.db.async_get_due_mutes(int(time.time()))
        except Exception:
            log.exception("Could not load the timed mutes")
            return
        for guild_id, user_id in due:
            try:
                guild = self.bot.get_guild(guild_id)
                await self.forget_mute(guild_id, user_id, guild.get_member(user_id) if guild else None, "Timed mute expired.")
            except Exception:
                log.exception("Could not end the mute of %s; trying again soon", user_id)

    @timed_mute_check_loop.before_loop
    async def before_timed_mute_loop(self):
        await self.bot.wait_until_ready()

    # --- Commands ---

    @app_commands.command(name="mute", description="Stops a member from chatting and talking in voice.")
    @app_commands.describe(
        member="Who to mute",
        duration="How long, e.g. 10m, 2h or 1d. Leave empty to mute until you unmute them",
        reason="Why. Shown in the log channel"
    )
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def mute_command(self, interaction: discord.Interaction, member: discord.Member, duration: str = None, reason: app_commands.Range[str, 1, 500] = None):
        if await deny_if_outranked(interaction, member):
            return
        seconds = parse_duration(duration) if duration else None
        if duration and not seconds:
            await interaction.response.send_message(f"❌ I don't understand `{duration[:50]}`. {DURATION_HELP}", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        ends = int(time.time()) + seconds if seconds else None
        note = ""
        timed_out, silent_in_voice = await self.mute(member, ends, f"Muted by {interaction.user}" + (f": {reason}" if reason else ""))
        if not timed_out:
            note = (
                "\n⚠️ I couldn't use a Discord timeout, so I'll delete their messages instead. That only works while I'm online. "
                "Check my **Time Out Members** permission and role position. Administrators can't be timed out."
            )
            if not silent_in_voice:
                note += "\n⚠️ I couldn't mute them in voice either. Check my **Mute Members** permission."
        until = f"until <t:{ends}:f> (<t:{ends}:R>)" if ends else "until someone unmutes them"
        await interaction.followup.send(f"🤐 Muted {member.mention} {until}.{note}", ephemeral=True)
        await log_mod_action(interaction, "🤐 Member Muted", User=user_label(member), Expires=f"<t:{ends}:F>" if ends else "Never", Reason=reason)

    @app_commands.command(name="unmute", description="Lets a muted member chat and talk again.")
    @app_commands.describe(member="Who to unmute")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def unmute_command(self, interaction: discord.Interaction, member: discord.Member):
        if await deny_if_outranked(interaction, member):
            return
        await interaction.response.defer(ephemeral=True)
        if not await self.unmute(member, f"Unmuted by {interaction.user}"):
            await interaction.followup.send(
                f"❌ {member.mention} is still muted, because I couldn't remove their Discord timeout. "
                "Check my **Time Out Members** permission and role position, or remove it by right-clicking them.",
                ephemeral=True
            )
            await log_mod_action(interaction, "⚠️ Unmute Failed", User=user_label(member), Problem="Discord didn't let me remove their timeout, so they are still muted.")
            return
        await interaction.followup.send(f"🗣️ Unmuted {member.mention}.", ephemeral=True)
        await log_mod_action(interaction, "🗣️ Member Unmuted", User=user_label(member))

    # --- Keeping mutes in place ---

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        """Ends the mute when staff remove its timeout by hand, so it doesn't come back."""
        key = (after.guild.id, after.id)
        if not (before.is_timed_out() and not after.is_timed_out() and self.bot.is_muted(*key)) or key in self.unmuting:
            return
        await self.forget_mute(*key, after, "Timeout removed")
        embed = discord.Embed(title="🗣️ Member Unmuted", description="Someone removed their timeout.", color=discord.Color.orange(), timestamp=discord.utils.utcnow())
        embed.add_field(name="User", value=user_label(after), inline=False)
        await send_log(self.bot, after.guild, embed)

    async def restore_mute(self, member: discord.Member):
        """Leaving and rejoining doesn't end a mute."""
        if self.bot.is_muted(member.guild.id, member.id) and not member.is_timed_out():
            ends = (await self.bot.db.async_get_timed_mutes()).get((member.guild.id, member.id))
            await apply_timeout(member, self.timeout_end(ends), "Still muted")

    async def check_message(self, message: discord.Message) -> bool:
        """Deletes what muted members write, also when they edit an older message. Returns whether the author is muted."""
        if not self.bot.is_muted(message.guild.id, message.author.id):
            return False
        try:
            await message.delete()
        except discord.HTTPException:
            pass
        return True

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState):
        guild_id = member.guild.id
        if after.channel is None or self.bot.has("voicebanned_members", guild_id, member.id):
            return
        try:
            if self.bot.is_muted(guild_id, member.id):
                if not after.mute and not member.is_timed_out():
                    await self.mute_in_voice(member, "Muted member")
            else:
                await self.unmute_in_voice(member, after, "Mute ended while out of voice.")  # If it was the bot's
        except discord.HTTPException:
            pass  # Tried again on their next voice update

async def setup(bot):
    await bot.add_cog(MutesCog(bot))
