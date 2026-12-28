"""Where logs go. Everything that posts to a log channel or chooses one goes through here."""
import logging
import discord
from cogs.utils import truncate

log = logging.getLogger("bot.logs")

# Settings that hold a channel. Bans from the honeypot can go to a channel of their own; everything else is general.
GENERAL = "mod_log_channels"
HONEYPOT = "honeypot_log_channels"

def log_channel(bot, guild: discord.Guild) -> discord.TextChannel | None:
    """The channel from /setlogchannel, or None.

    Never replaced by another channel: logs contain private content, like deleted messages and ticket transcripts.
    """
    return guild.get_channel(getattr(bot, GENERAL).get(guild.id)) if guild else None

async def set_log_channel(interaction: discord.Interaction, setting: str, channel: discord.TextChannel) -> str:
    """Saves the channel. Returns a warning to add to the reply, or an empty string."""
    await interaction.client.set_value(setting, interaction.guild_id, channel.id)
    if not channel.permissions_for(interaction.guild.default_role).view_channel:
        return ""
    contents = "Logs can contain deleted messages and ticket transcripts" if setting == GENERAL else "The logs show who was banned"
    return f"\n⚠️ Everyone can see that channel. {contents}, so a private channel is better."

async def send_log(bot, guild: discord.Guild, embed: discord.Embed, *, setting: str = GENERAL, file: discord.File = None) -> bool:
    """Posts to the log channel. Returns whether that worked. Honeypot bans use the general one if they have none of their own."""
    channel = guild.get_channel(getattr(bot, setting).get(guild.id)) or log_channel(bot, guild)
    if not channel:
        return False
    try:
        await channel.send(embed=embed, **({"file": file} if file else {}))
        return True
    except Exception as e:  # Whatever went wrong, a log never stops what is being logged
        log.warning("Failed to post '%s' to the log channel in %s: %s", embed.title, guild.name, e)
        return False

async def log_mod_action(interaction: discord.Interaction, title: str, **fields):
    """Records a staff action in the log channel. Fields that are None are left out."""
    embed = discord.Embed(title=title, color=discord.Color.orange(), timestamp=discord.utils.utcnow())
    for name, value in fields.items():
        if value is not None:
            embed.add_field(name=name.replace("_", " "), value=truncate(str(value), 1024), inline=False)
    embed.add_field(name="Moderator", value=f"{interaction.user.mention} ({interaction.user.id})", inline=False)
    await send_log(interaction.client, interaction.guild, embed)
