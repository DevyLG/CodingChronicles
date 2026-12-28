import asyncio
import discord
from discord import app_commands
from discord.ext import commands
from cogs.logs import log_mod_action
from cogs.utils import check_is_allowed, deny_if_outranked, user_label

MAX_MOVES = 15
PURGE_SEARCH_LIMIT = 2000

class ModerationCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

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
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState):
        guild_id = member.guild.id
        if after.channel is None:
            task = self.bot.spam_move_tasks.pop((guild_id, member.id), None)
            if task:
                task.cancel()
            return

        if self.bot.has("voicebanned_members", guild_id, member.id):
            await self.disconnect(member)

    async def add_vote_reactions(self, message: discord.Message):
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

async def setup(bot):
    await bot.add_cog(ModerationCog(bot))
