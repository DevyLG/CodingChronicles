import logging
import time
import discord
from discord import app_commands
from discord.ext import commands
from cogs.logs import HONEYPOT, log_channel, log_mod_action, send_log, set_log_channel
from cogs.utils import check_is_server_admin, try_send

log = logging.getLogger("bot.honeypot")

REPEAT_SECONDS = 30

class HoneypotCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.recently_caught: dict[tuple[int, int], float] = {}

    @app_commands.command(name="honeypot", description="Bans anyone who posts in a trap channel, to catch spam bots.")
    @app_commands.describe(channel="The trap channel. Everyone who isn't an administrator gets banned for posting here")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @app_commands.default_permissions(administrator=True)
    @check_is_server_admin()
    async def honeypot(self, interaction: discord.Interaction, channel: discord.TextChannel):
        await interaction.response.defer(ephemeral=True)
        await self.bot.set_value("honeypot_channels", interaction.guild_id, channel.id)

        embed = discord.Embed(
            title="🚨 DO NOT POST IN THIS CHANNEL",
            description=(
                "This channel is a trap for spam bots. If you post anything here, **you will be banned automatically** "
                "and your messages from the past 24 hours will be deleted from the whole server.\n\n"
                "If that happened to you by mistake, contact an admin to appeal."
            ),
            color=discord.Color.red()
        )
        posted = await try_send(channel, embed=embed)
        notes = [f"✅ {channel.mention} is now a honeypot. Anyone who posts there will be banned."]
        if not posted:
            notes.append(f"⚠️ I couldn't post the warning message in {channel.mention}. **Post one yourself** so real people know to stay out.")
        if not interaction.guild.me.guild_permissions.ban_members:
            notes.append("⚠️ I don't have the **Ban Members** permission yet, so the trap won't work until you give it to me.")
        await interaction.followup.send("\n".join(notes), ephemeral=True)
        await log_mod_action(interaction, "🍯 Honeypot Enabled", Channel=channel.mention)

    @app_commands.command(name="honeypot_logs", description="Chooses where honeypot bans are logged.")
    @app_commands.describe(channel="The channel to post honeypot bans in")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @app_commands.default_permissions(administrator=True)
    @check_is_server_admin()
    async def honeypot_logs(self, interaction: discord.Interaction, channel: discord.TextChannel):
        warning = await set_log_channel(interaction, HONEYPOT, channel)
        if not log_channel(self.bot, interaction.guild):
            warning += "\nℹ️ Only honeypot bans go there. Choose a channel for all other logs with `/setlogchannel`."
        await interaction.response.send_message(f"✅ Honeypot bans will be logged in {channel.mention}.{warning}", ephemeral=True)

    @app_commands.command(name="honeypot_disable", description="Turns the honeypot off.")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @app_commands.default_permissions(administrator=True)
    @check_is_server_admin()
    async def honeypot_disable(self, interaction: discord.Interaction):
        if not await self.bot.clear_value("honeypot_channels", interaction.guild_id):
            await interaction.response.send_message("❌ This server doesn't have a honeypot.", ephemeral=True)
            return
        await interaction.response.send_message("✅ The honeypot is off. Posting in that channel is safe now, so remove the warning message.", ephemeral=True)
        await log_mod_action(interaction, "🍯 Honeypot Disabled")

    async def check_message(self, message: discord.Message) -> bool:
        """Bans whoever posts in the trap channel. Returns whether they were caught."""
        guild, author = message.guild, message.author
        if self.bot.honeypot_channels.get(guild.id) != message.channel.id:
            return False
        if author.bot or message.is_system() or author.id in (guild.owner_id, self.bot.dev_id):
            return False
        if isinstance(author, discord.Member) and author.guild_permissions.administrator:
            return False

        try:
            await message.delete()
        except discord.HTTPException:
            pass

        # Spam bots post several messages at once; ban and log only once
        now = time.monotonic()
        self.recently_caught = {key: caught for key, caught in self.recently_caught.items() if now - caught < REPEAT_SECONDS}
        key = (guild.id, author.id)
        if key not in self.recently_caught:
            self.recently_caught[key] = now
            await self.ban(guild, author)
        return True

    async def ban(self, guild: discord.Guild, author: discord.Member):
        embed = discord.Embed(title="🚨 Honeypot Triggered", color=discord.Color.dark_red(), timestamp=discord.utils.utcnow())
        embed.add_field(name="Username", value=author.name)
        embed.add_field(name="Display Name", value=author.global_name or "None")
        embed.add_field(name="ID", value=str(author.id), inline=False)
        try:
            await guild.ban(author, delete_message_seconds=86400, reason="Posted in the honeypot channel.")
            embed.add_field(name="Result", value="✅ Banned, and their messages from the past 24 hours were deleted.", inline=False)
            log.info("Honeypot banned %s (%s) in %s", author, author.id, guild.name)
        except discord.HTTPException as e:
            embed.add_field(name="Result", value=f"❌ I couldn't ban them. Check my **Ban Members** permission and role position. ({e})", inline=False)
            log.warning("Honeypot could not ban %s (%s) in %s: %s", author, author.id, guild.name, e)

        await send_log(self.bot, guild, embed, setting=HONEYPOT)

async def setup(bot):
    await bot.add_cog(HoneypotCog(bot))
