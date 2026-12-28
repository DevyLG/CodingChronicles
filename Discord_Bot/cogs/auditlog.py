import discord
from discord import app_commands
from discord.ext import commands
from cogs.logs import log_channel, send_log
from cogs.utils import check_is_allowed, truncate, user_label

class AuditLogCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def is_enabled(self, guild: discord.Guild | None) -> bool:
        return guild is not None and bool(self.bot.audit_log_enabled.get(guild.id))

    @app_commands.command(name="auditlog", description="Logs edited and deleted messages, joins and leaves.")
    @app_commands.describe(state="Turn the audit log on or off")
    @app_commands.choices(state=[
        app_commands.Choice(name="On", value="on"),
        app_commands.Choice(name="Off", value="off")
    ])
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def auditlog(self, interaction: discord.Interaction, state: str):
        await interaction.response.defer(ephemeral=True)
        await self.bot.set_value("audit_log_enabled", interaction.guild_id, int(state == "on"))
        if state == "off":
            await interaction.followup.send("📋 The audit log is now **off**.", ephemeral=True)
            return
        channel = log_channel(self.bot, interaction.guild)
        where = f"Events will be posted in {channel.mention}." if channel else "⚠️ There is no log channel yet, so nothing will be posted. Choose one with `/setlogchannel`."
        await interaction.followup.send(f"📋 The audit log is now **on**. {where}", ephemeral=True)

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message):
        if message.author.bot or not self.is_enabled(message.guild) or not (message.content or message.attachments):
            return
        embed = discord.Embed(title="🗑️ Message Deleted", color=discord.Color.red(), timestamp=discord.utils.utcnow())
        embed.add_field(name="Author", value=f"{message.author.mention} (`{message.author.id}`)")
        embed.add_field(name="Channel", value=message.channel.mention)
        if message.content:
            embed.add_field(name="Content", value=truncate(message.content, 1024), inline=False)
        if message.attachments:
            embed.add_field(name="Attachments", value=truncate("\n".join(a.filename for a in message.attachments), 1024), inline=False)
        await send_log(self.bot, message.guild, embed)

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if before.author.bot or before.content == after.content or not self.is_enabled(before.guild):
            return
        embed = discord.Embed(
            title="✏️ Message Edited",
            description=f"[Jump to message]({after.jump_url})",
            color=discord.Color.orange(),
            timestamp=discord.utils.utcnow()
        )
        embed.add_field(name="Author", value=f"{before.author.mention} (`{before.author.id}`)")
        embed.add_field(name="Channel", value=before.channel.mention)
        embed.add_field(name="Before", value=truncate(before.content, 1024) or "*Empty*", inline=False)
        embed.add_field(name="After", value=truncate(after.content, 1024) or "*Empty*", inline=False)
        await send_log(self.bot, before.guild, embed)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if not self.is_enabled(member.guild):
            return
        created = int(member.created_at.timestamp())
        embed = discord.Embed(title="📥 Member Joined", color=discord.Color.green(), timestamp=discord.utils.utcnow())
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.add_field(name="Member", value=user_label(member), inline=False)
        embed.add_field(name="Account Created", value=f"<t:{created}:F> (<t:{created}:R>)", inline=False)
        await send_log(self.bot, member.guild, embed)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        if not self.is_enabled(member.guild):
            return
        embed = discord.Embed(title="📤 Member Left", color=discord.Color.dark_grey(), timestamp=discord.utils.utcnow())
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.add_field(name="Member", value=user_label(member), inline=False)
        if member.joined_at:
            joined = int(member.joined_at.timestamp())
            embed.add_field(name="Joined", value=f"<t:{joined}:D> (<t:{joined}:R>)", inline=False)
        await send_log(self.bot, member.guild, embed)

async def setup(bot):
    await bot.add_cog(AuditLogCog(bot))
