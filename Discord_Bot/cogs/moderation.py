import asyncio
import datetime
import logging
import time
import discord
from discord import app_commands
from discord.ext import commands, tasks
from cogs.utils import DURATION_HELP, apply_timeout, check_is_allowed, deny_if_outranked, log_mod_action, parse_duration, send_log, user_label

log = logging.getLogger("bot.moderation")

MAX_MOVES = 15
MAX_TIMEOUT = datetime.timedelta(days=28) - datetime.timedelta(minutes=5)  # Discord allows 28 days
RENEW_AFTER = datetime.timedelta(days=1)
PURGE_SEARCH_LIMIT = 2000

class ModerationCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.timed_mute_check_loop.start()
        self.renew_timeouts_loop.start()

    async def cog_unload(self):
        self.timed_mute_check_loop.cancel()
        self.renew_timeouts_loop.cancel()

    # --- Mutes ---
    # A mute is a Discord timeout, so it holds even while the bot is offline. The database remembers it because
    # timeouts can't be longer than 28 days. Where Discord refuses a timeout (administrators, higher roles),
    # the bot deletes the member's messages and mutes them in voice instead.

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

    async def forget_mute(self, guild_id: int, user_id: int):
        await self.bot.remove_from("muted_members", guild_id, user_id)
        await self.bot.db.async_remove_timed_mute(guild_id, user_id)

    async def lift_voice_mute(self, guild_id: int, user_id: int, member: discord.Member | None, reason: str):
        """Removes a server mute now, or as soon as the member next joins voice (Discord only allows it while connected)."""
        if member and member.voice:
            if not member.voice.mute:
                return
            try:
                await member.edit(mute=False, reason=reason)
                return
            except discord.HTTPException:
                pass
        await self.bot.add_to("pending_voice_unmutes", guild_id, user_id)

    async def clear_pending_unmute(self, guild_id: int, user_id: int):
        if self.bot.has("pending_voice_unmutes", guild_id, user_id):
            await self.bot.remove_from("pending_voice_unmutes", guild_id, user_id)

    @tasks.loop(seconds=15)
    async def timed_mute_check_loop(self):
        try:
            for guild_id, user_id in await self.bot.db.async_get_due_mutes(int(time.time())):
                await self.bot.remove_from("muted_members", guild_id, user_id)
                guild = self.bot.get_guild(guild_id)
                member = guild.get_member(user_id) if guild else None
                await self.lift_voice_mute(guild_id, user_id, member, "Timed mute expired.")
                # Last, so an error above is retried instead of leaving them muted
                await self.bot.db.async_remove_timed_mute(guild_id, user_id)
        except Exception:
            log.exception("Error while ending timed mutes")

    @timed_mute_check_loop.before_loop
    async def before_timed_mute_loop(self):
        await self.bot.wait_until_ready()

    @app_commands.command(name="mute", description="Stops a member from chatting and talking in voice.")
    @app_commands.describe(
        member="Who to mute",
        duration="How long, e.g. 10m, 2h or 1d. Leave empty to mute until you unmute them",
        reason="Why. Shown in the log channel"
    )
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def mute(self, interaction: discord.Interaction, member: discord.Member, duration: str = None, reason: app_commands.Range[str, 1, 500] = None):
        if await deny_if_outranked(interaction, member):
            return
        seconds = parse_duration(duration) if duration else None
        if duration and not seconds:
            await interaction.response.send_message(f"❌ I don't understand `{duration[:50]}`. {DURATION_HELP}", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        guild_id = interaction.guild_id
        ends = int(time.time()) + seconds if seconds else None
        # Timer first: if anything fails after this, they are at least never muted forever by accident
        if ends:
            await self.bot.db.async_set_timed_mute(guild_id, member.id, ends)
        else:
            await self.bot.db.async_remove_timed_mute(guild_id, member.id)
        await self.bot.add_to("muted_members", guild_id, member.id)
        await self.clear_pending_unmute(guild_id, member.id)

        note = ""
        timed_out = await apply_timeout(member, self.timeout_end(ends), f"Muted by {interaction.user}" + (f": {reason}" if reason else ""))
        if not timed_out:
            note = (
                "\n⚠️ I couldn't use a Discord timeout, so I'll delete their messages instead. That only works while I'm online. "
                "Check my **Time Out Members** permission and role position. Administrators can't be timed out."
            )
            if member.voice:
                try:
                    await member.edit(mute=True, reason=f"Muted by {interaction.user}")
                except discord.HTTPException:
                    note += "\n⚠️ I couldn't mute them in voice either. Check my **Mute Members** permission."
        until = f"until <t:{ends}:f> (<t:{ends}:R>)" if ends else "until someone unmutes them"
        await interaction.followup.send(f"🤐 Muted {member.mention} {until}.{note}", ephemeral=True)
        await log_mod_action(interaction, "🤐 Member Muted", User=user_label(member), Expires=f"<t:{ends}:F>" if ends else "Never", Reason=reason)

    @app_commands.command(name="unmute", description="Lets a muted member chat and talk again.")
    @app_commands.describe(member="Who to unmute")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def unmute(self, interaction: discord.Interaction, member: discord.Member):
        if await deny_if_outranked(interaction, member):
            return
        await interaction.response.defer(ephemeral=True)
        await self.forget_mute(interaction.guild_id, member.id)
        await self.lift_voice_mute(interaction.guild_id, member.id, member, f"Unmuted by {interaction.user}")
        if member.is_timed_out():
            try:
                await member.timeout(None, reason=f"Unmuted by {interaction.user}")
            except discord.HTTPException:
                await interaction.followup.send(
                    f"❌ {member.mention} still has a Discord timeout that I couldn't remove. "
                    "Check my **Time Out Members** permission and role position, or remove it by right-clicking them.",
                    ephemeral=True
                )
                return
        await interaction.followup.send(f"🗣️ Unmuted {member.mention}.", ephemeral=True)
        await log_mod_action(interaction, "🗣️ Member Unmuted", User=user_label(member))

    # --- Voice bans ---

    @app_commands.command(name="voiceban", description="Stops a member from joining any voice channel.")
    @app_commands.describe(member="Who to ban from voice", reason="Why. Shown in the log channel")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def voiceban(self, interaction: discord.Interaction, member: discord.Member, reason: app_commands.Range[str, 1, 500] = None):
        if await deny_if_outranked(interaction, member):
            return
        await interaction.response.defer(ephemeral=True)
        await self.bot.add_to("voicebanned_members", interaction.guild_id, member.id)
        note = "" if await self.disconnect(member) else "\n⚠️ I couldn't disconnect them. Check my **Move Members** permission."
        await interaction.followup.send(f"🔇 {member.mention} can't join voice channels anymore.{note}", ephemeral=True)
        await log_mod_action(interaction, "🔇 Member Voice Banned", User=user_label(member), Reason=reason)

    @app_commands.command(name="unvoiceban", description="Lets a voice-banned member join voice channels again.")
    @app_commands.describe(member="Whose voice ban to lift")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def unvoiceban(self, interaction: discord.Interaction, member: discord.Member):
        if await deny_if_outranked(interaction, member):
            return
        await self.bot.remove_from("voicebanned_members", interaction.guild_id, member.id)
        await interaction.response.send_message(f"🔊 {member.mention} can join voice channels again.", ephemeral=True)
        await log_mod_action(interaction, "🔊 Voice Ban Lifted", User=user_label(member))

    async def disconnect(self, member: discord.Member) -> bool:
        """Returns False if the member is in voice and couldn't be disconnected."""
        if not member.voice:
            return True
        try:
            await member.move_to(None, reason="Voice banned")
            return True
        except discord.HTTPException:
            return False

    # --- Move spam ---

    async def move_spam_loop(self, member: discord.Member, channels: tuple[discord.VoiceChannel, discord.VoiceChannel]):
        key = (member.guild.id, member.id)
        try:
            for i in range(MAX_MOVES):
                if not member.voice or not member.voice.channel:
                    break
                await member.move_to(channels[(i + 1) % 2], reason="Move spam")
                await asyncio.sleep(3)
        except discord.HTTPException:
            pass  # They left, or the bot may not move them
        finally:
            if self.bot.spam_move_tasks.get(key) is asyncio.current_task():
                del self.bot.spam_move_tasks[key]

    @app_commands.command(name="move_spam", description="Bounces a member between two voice channels.")
    @app_commands.describe(member="Who to bounce", channel1="First channel", channel2="Second channel")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def move_spam(self, interaction: discord.Interaction, member: discord.Member, channel1: discord.VoiceChannel, channel2: discord.VoiceChannel):
        if await deny_if_outranked(interaction, member):
            return
        key = (interaction.guild_id, member.id)
        problem = None
        if member.id == interaction.user.id:
            problem = "❌ You can't do this to yourself."
        elif key in self.bot.spam_move_tasks:
            problem = f"❌ {member.mention} is already being bounced. Stop it with `/unmove`."
        elif not (member.voice and member.voice.channel):
            problem = f"❌ {member.mention} isn't in a voice channel."
        elif channel1.id == channel2.id:
            problem = "❌ Choose two different channels."
        if problem:
            await interaction.response.send_message(problem, ephemeral=True)
            return
        self.bot.spam_move_tasks[key] = asyncio.create_task(self.move_spam_loop(member, (channel1, channel2)))
        await interaction.response.send_message(f"🌀 Bouncing {member.mention} up to {MAX_MOVES} times. Stop it with `/unmove`.", ephemeral=True)
        await log_mod_action(interaction, "🌀 Move Spam Started", User=user_label(member))

    @app_commands.command(name="unmove", description="Stops bouncing a member between voice channels.")
    @app_commands.describe(member="Who to stop bouncing")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def unmove(self, interaction: discord.Interaction, member: discord.Member):
        if await deny_if_outranked(interaction, member):
            return
        task = self.bot.spam_move_tasks.pop((interaction.guild_id, member.id), None)
        if task:
            task.cancel()
            await interaction.response.send_message(f"✅ Stopped bouncing {member.mention}.", ephemeral=True)
        else:
            await interaction.response.send_message(f"❌ {member.mention} isn't being bounced.", ephemeral=True)

    # --- Channel tools ---

    @app_commands.command(name="purge", description="Deletes the latest messages in this channel.")
    @app_commands.describe(amount="How many messages to delete (1 to 500)", member="Only delete messages from this member")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def purge(self, interaction: discord.Interaction, amount: app_commands.Range[int, 1, 500], member: discord.User = None):
        await interaction.response.defer(ephemeral=True)
        if member:
            found = 0

            def is_target(message: discord.Message) -> bool:
                nonlocal found
                if message.author.id != member.id or found >= amount:
                    return False
                found += 1
                return True
            deleted = await interaction.channel.purge(limit=PURGE_SEARCH_LIMIT, check=is_target)
        else:
            deleted = await interaction.channel.purge(limit=amount)
        who = f" from {member.mention}" if member else ""
        await interaction.followup.send(f"🧹 Deleted {len(deleted)} message(s){who}.", ephemeral=True)
        await log_mod_action(
            interaction, "🧹 Messages Purged", Channel=interaction.channel.mention, Deleted=len(deleted), From=user_label(member) if member else None
        )

    @app_commands.command(name="redditmode", description="Adds ⬆️ and ⬇️ reactions to every message in this channel (on/off).")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def redditmode(self, interaction: discord.Interaction):
        enabled = await self.bot.toggle_channel_mode("reddit_mode_channels", interaction.channel_id)
        await interaction.response.send_message(
            "⬆️ Reddit mode is **on**. Every message here gets vote reactions." if enabled else "Reddit mode is **off** in this channel.", ephemeral=True
        )

    @app_commands.command(name="smashorpass", description="Adds 💥 and 🚫 reactions to every picture in this channel (on/off).")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def smashorpass(self, interaction: discord.Interaction):
        enabled = await self.bot.toggle_channel_mode("smash_or_pass_channels", interaction.channel_id)
        await interaction.response.send_message(
            "💥 Smash or Pass is **on**. Every upload here gets reactions." if enabled else "Smash or Pass is **off** in this channel.", ephemeral=True
        )

    # --- Listeners ---

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        """Ends the mute when staff remove its timeout by hand, so it doesn't come back."""
        if not (before.is_timed_out() and not after.is_timed_out() and self.bot.is_muted(after.guild.id, after.id)):
            return
        await self.forget_mute(after.guild.id, after.id)
        await self.lift_voice_mute(after.guild.id, after.id, after, "Timeout removed")
        embed = discord.Embed(title="🗣️ Member Unmuted", description="Someone removed their timeout.", color=discord.Color.orange(), timestamp=discord.utils.utcnow())
        embed.add_field(name="User", value=user_label(after), inline=False)
        await send_log(self.bot, after.guild, embed)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        """Leaving and rejoining doesn't end a mute."""
        if self.bot.is_muted(member.guild.id, member.id) and not member.is_timed_out():
            ends = (await self.bot.db.async_get_timed_mutes()).get((member.guild.id, member.id))
            await apply_timeout(member, self.timeout_end(ends), "Still muted")

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState):
        guild_id = member.guild.id
        if after.channel is None:
            task = self.bot.spam_move_tasks.pop((guild_id, member.id), None)
            if task:
                task.cancel()
            return

        if self.bot.has("voicebanned_members", guild_id, member.id):
            await self.disconnect(member)
            return

        try:
            if self.bot.is_muted(guild_id, member.id):
                if not after.mute and not member.is_timed_out():
                    await member.edit(mute=True, reason="Muted member")
            elif self.bot.has("pending_voice_unmutes", guild_id, member.id):
                # Their mute ended while they were out of voice
                if after.mute:
                    await member.edit(mute=False, reason="Mute ended while out of voice.")
                await self.clear_pending_unmute(guild_id, member.id)
        except discord.HTTPException:
            pass  # Tried again on their next voice update

    @commands.Cog.listener()
    async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent):
        """Stops muted members from speaking by editing their older messages."""
        message = payload.message
        if not message.guild or message.edited_at is None or not self.bot.is_muted(message.guild.id, message.author.id):
            return
        # Ignore events that don't change the text (e.g. pins and link previews)
        if payload.cached_message and payload.cached_message.content == message.content:
            return
        await self.delete_quietly(message)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if not message.guild or message.author == self.bot.user:
            return
        if self.bot.is_muted(message.guild.id, message.author.id):
            await self.delete_quietly(message)
            return

        reactions = []
        if message.channel.id in self.bot.reddit_mode_channels:
            reactions += ["⬆️", "⬇️"]
        if message.channel.id in self.bot.smash_or_pass_channels and message.attachments:
            reactions += ["💥", "🚫"]
        try:
            for reaction in reactions:
                await message.add_reaction(reaction)
        except discord.HTTPException:
            pass  # Deleted already, or the bot may not react here

    async def delete_quietly(self, message: discord.Message):
        try:
            await message.delete()
        except discord.HTTPException:
            pass

async def setup(bot):
    await bot.add_cog(ModerationCog(bot))
