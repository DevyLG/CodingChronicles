from datetime import datetime, timezone
import discord
from discord import app_commands
from discord.ext import commands
from cogs.logs import log_mod_action
from cogs.utils import check_is_allowed, deny_if_outranked, truncate, try_send, user_label

def format_date(timestamp: str) -> str:
    """The database stores UTC text; Discord shows <t:...> in each reader's own time zone."""
    try:
        return f"<t:{int(datetime.fromisoformat(timestamp).replace(tzinfo=timezone.utc).timestamp())}:f>"
    except (TypeError, ValueError):
        return str(timestamp)

class WarningsCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="warn", description="Warns a member and keeps it on record.")
    @app_commands.describe(member="Who to warn", reason="What they did. They will see this")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def warn(self, interaction: discord.Interaction, member: discord.Member, reason: app_commands.Range[str, 1, 1000]):
        if member.bot:
            await interaction.response.send_message("❌ You can't warn a bot.", ephemeral=True)
            return
        if await deny_if_outranked(interaction, member):
            return

        await interaction.response.defer(ephemeral=True)
        total = await self.bot.db.async_add_warning(interaction.guild_id, member.id, interaction.user.id, reason)
        told = await try_send(member, embed=discord.Embed(
            title=truncate(f"⚠️ You were warned in {interaction.guild.name}", 256),
            description=f"**Reason**: {reason}\nThis is warning #{total}.",
            color=discord.Color.orange()
        ))
        note = "" if told else "\nℹ️ Their DMs are closed, so they weren't told."
        await interaction.followup.send(f"⚠️ Warned {member.mention} (warning #{total}). Reason: {reason}{note}", ephemeral=True)
        await log_mod_action(interaction, "⚠️ Warning Issued", User=user_label(member), Reason=reason, Total_Warnings=total)

    @app_commands.command(name="warns", description="Shows a member's warnings.")
    @app_commands.describe(member="Whose warnings to show")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def warns(self, interaction: discord.Interaction, member: discord.Member):
        warns = await self.bot.db.async_get_warnings(interaction.guild_id, member.id)
        if not warns:
            await interaction.response.send_message(f"✅ {member.mention} has no warnings.", ephemeral=True)
            return

        embed = discord.Embed(title=f"⚠️ Warnings for {member}", color=discord.Color.yellow())
        embed.set_thumbnail(url=member.display_avatar.url)
        # Newest first, stopping before Discord's limits (25 fields, 6000 characters in total)
        for i, (moderator_id, reason, timestamp) in enumerate(warns[:25]):
            name = f"Warning #{len(warns) - i}"
            value = f"**Reason**: {truncate(reason, 900)}\n**By**: <@{moderator_id}>\n**Date**: {format_date(timestamp)}"
            if len(embed) + len(name) + len(value) > 5900:
                break
            embed.add_field(name=name, value=value, inline=False)
        if len(embed.fields) < len(warns):
            embed.set_footer(text=f"Showing the latest {len(embed.fields)} of {len(warns)} warnings.")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="clearwarns", description="Deletes all of a member's warnings.")
    @app_commands.describe(member="Whose warnings to delete")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def clearwarns(self, interaction: discord.Interaction, member: discord.Member):
        if await deny_if_outranked(interaction, member):
            return
        cleared = await self.bot.db.async_clear_warnings(interaction.guild_id, member.id)
        await interaction.response.send_message(f"✅ Deleted {cleared} warning(s) for {member.mention}.", ephemeral=True)
        await log_mod_action(interaction, "🧹 Warnings Cleared", User=user_label(member), Deleted=cleared)

async def setup(bot):
    await bot.add_cog(WarningsCog(bot))
