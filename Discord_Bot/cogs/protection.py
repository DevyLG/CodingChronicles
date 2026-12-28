import logging
import discord
from discord import app_commands
from discord.ext import commands
from cogs.logs import log_mod_action, send_log
from cogs.utils import check_is_allowed, try_send, user_label

log = logging.getLogger("bot.protection")

class ProtectionCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="lockdown", description="Stops members from talking in a channel, or lets them talk again.")
    @app_commands.describe(state="Lock or unlock the channel", channel="Which channel (this one if left empty)")
    @app_commands.choices(state=[
        app_commands.Choice(name="On (lock)", value="on"),
        app_commands.Choice(name="Off (unlock)", value="off")
    ])
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def lockdown(self, interaction: discord.Interaction, state: str, channel: discord.TextChannel = None):
        channel = channel or interaction.channel
        if isinstance(channel, discord.Thread):
            await interaction.response.send_message("❌ Threads can't be locked with this. Use it on the channel the thread is in.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        db = self.bot.db
        everyone = interaction.guild.default_role
        overwrite = channel.overwrites_for(everyone)
        locking = state == "on"

        if locking:
            # Remember the current setting so unlocking restores it exactly
            if not await db.async_add_lockdown(channel.id, interaction.guild.id, overwrite.send_messages):
                await interaction.followup.send(f"ℹ️ {channel.mention} is already locked.", ephemeral=True)
                return
            overwrite.send_messages = False
        else:
            locked, previous = await db.async_get_lockdown(channel.id)
            if not locked:
                await interaction.followup.send(
                    f"❌ {channel.mention} wasn't locked with `/lockdown`, so there is nothing to undo. "
                    "To change who can talk there, edit the channel's permissions.",
                    ephemeral=True
                )
                return
            overwrite.send_messages = previous

        try:
            await channel.set_permissions(everyone, overwrite=overwrite, reason=f"Lockdown turned {state} by {interaction.user}")
        except discord.HTTPException as e:
            if locking:
                await db.async_remove_lockdown(channel.id)
            await interaction.followup.send(f"❌ I couldn't change that channel's permissions: {e}", ephemeral=True)
            return

        if locking:
            title, color = "🔒 Channel Locked", discord.Color.red()
            description = "Staff have locked this channel for now. Members can't send messages until it is unlocked."
            reply = f"🔒 {channel.mention} is locked. Unlock it with `/lockdown state:Off`."
        else:
            await db.async_remove_lockdown(channel.id)
            title, color = "🔓 Channel Unlocked", discord.Color.green()
            description = "You can talk here again."
            reply = f"🔓 {channel.mention} is back to how it was before."
        await interaction.followup.send(reply, ephemeral=True)
        await log_mod_action(interaction, title, Channel=channel.mention)
        # The lockdown itself may stop the bot from posting here
        await try_send(channel, embed=discord.Embed(title=title, description=description, color=color))

    @app_commands.command(name="joinshield", description="Kicks new members whose Discord account is too new.")
    @app_commands.describe(min_age_days="How many days old an account must be to join. 0 turns this off")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def joinshield(self, interaction: discord.Interaction, min_age_days: app_commands.Range[int, 0, 3650]):
        if min_age_days == 0:
            await self.bot.clear_value("joinshield_settings", interaction.guild_id)
            await interaction.response.send_message("🛡️ Join Shield is **off**.", ephemeral=True)
        else:
            await self.bot.set_value("joinshield_settings", interaction.guild_id, min_age_days)
            await interaction.response.send_message(
                f"🛡️ Join Shield is **on**. Accounts newer than **{min_age_days} day(s)** will be kicked when they join.", ephemeral=True
            )
        await log_mod_action(interaction, "🛡️ Join Shield Changed", Minimum_Account_Age=f"{min_age_days} days" if min_age_days else "Off")

    async def check_member(self, member: discord.Member) -> bool:
        """Kicks accounts that are too new. Returns whether the member was kicked."""
        guild = member.guild
        min_days = self.bot.joinshield_settings.get(guild.id) or 0
        if member.bot or min_days <= 0:
            return False  # Bots can only be added by staff
        age = (discord.utils.utcnow() - member.created_at).days
        if age >= min_days:
            return False

        # Tell them before kicking; the bot can't message them once they've left
        await try_send(
            member,
            f"👋 **{guild.name}** only lets in Discord accounts that are at least **{min_days} days old**, to prevent raids. "
            f"Yours is **{age} days old**, so you were removed. You can join again once it's old enough."
        )
        embed = discord.Embed(title="🛡️ Join Shield", color=discord.Color.orange(), timestamp=discord.utils.utcnow())
        embed.add_field(name="User", value=user_label(member), inline=False)
        embed.add_field(name="Account Age", value=f"{age} days (minimum {min_days})", inline=False)
        kicked = False
        try:
            await member.kick(reason=f"Join Shield: account is {age} days old, minimum is {min_days}")
            kicked = True
            embed.add_field(name="Result", value="✅ Kicked", inline=False)
        except discord.HTTPException as e:
            log.warning("Join Shield could not kick %s in %s: %s", member, guild.name, e)
            embed.add_field(name="Result", value="❌ I couldn't kick them. Check my **Kick Members** permission.", inline=False)
        await send_log(self.bot, guild, embed)
        return kicked

async def setup(bot):
    await bot.add_cog(ProtectionCog(bot))
