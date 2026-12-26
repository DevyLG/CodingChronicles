import datetime
import logging
import re
import discord
from discord import app_commands

log = logging.getLogger("bot.utils")

# --- Permission checks ---

def _check(test):
    async def predicate(interaction: discord.Interaction) -> bool:
        if test(interaction):
            return True
        raise app_commands.CheckFailure("Authorization failed.")
    return app_commands.check(predicate)

def is_owner_or_dev(interaction: discord.Interaction) -> bool:
    if interaction.user.id == interaction.client.dev_id:
        return True
    return interaction.guild is not None and interaction.user.id == interaction.guild.owner_id

def is_server_admin(interaction: discord.Interaction) -> bool:
    permissions = getattr(interaction.user, "guild_permissions", None)
    return is_owner_or_dev(interaction) or (permissions is not None and permissions.administrator)

def check_is_allowed():
    """For the bot developer, the server owner and bot admins."""
    return _check(lambda interaction: interaction.client.is_allowed(interaction))

def check_is_owner():
    """For the server owner and the bot developer only."""
    return _check(is_owner_or_dev)

def check_is_server_admin():
    """For members with Discord's Administrator permission, the server owner and the bot developer."""
    return _check(is_server_admin)

def check_is_dev():
    """For the bot developer only."""
    return _check(lambda interaction: interaction.user.id == interaction.client.dev_id)

def can_moderate(interaction: discord.Interaction, member: discord.Member) -> bool:
    """Whether the user outranks member. Members without any roles can be moderated by all bot admins."""
    if is_owner_or_dev(interaction):
        return True
    if member.id in (interaction.user.id, interaction.guild.owner_id):
        return False
    return member.top_role.is_default() or member.top_role < interaction.user.top_role

async def deny_if_outranked(interaction: discord.Interaction, member: discord.Member) -> bool:
    """Replies and returns True if the user may not act on member. Call before responding or deferring."""
    if can_moderate(interaction, member):
        return False
    await interaction.response.send_message(
        "❌ You can't use this on yourself, the server owner, or anyone whose highest role is equal to or above yours.",
        ephemeral=True
    )
    return True

def is_self_assignable(role: discord.Role) -> bool:
    """Whether a role is safe to hand out automatically: not default, bot-managed or carrying staff permissions."""
    has_staff_perms = role.permissions.value & discord.Permissions.elevated().value
    return not (role.is_default() or role.managed or has_staff_perms)

def role_problem(interaction: discord.Interaction, role: discord.Role) -> str | None:
    """Why the user can't set this role up to be handed out by the bot, or None if they can."""
    if not is_self_assignable(role):
        return f"❌ **{role.name}** can't be used: it is @everyone, managed by a bot, or has staff permissions."
    if interaction.user.id != interaction.guild.owner_id and role >= interaction.user.top_role:
        return f"❌ You can't use **{role.name}** because it is equal to or above your highest role."
    if role >= interaction.guild.me.top_role:
        return f"❌ I can't hand out **{role.name}** because it is equal to or above my highest role."
    return None

def is_exempt(bot, message: discord.Message) -> bool:
    """Whether staff excluded this message's channel or author from the word filter and spam protection."""
    channels = bot.filter_exempt_channels.get(message.guild.id, ())
    if message.channel.id in channels or getattr(message.channel, "parent_id", None) in channels:
        return True
    roles = bot.filter_exempt_roles.get(message.guild.id, ())
    return any(role.id in roles for role in getattr(message.author, "roles", ()))

async def apply_timeout(member: discord.Member, until: datetime.datetime, reason: str) -> bool:
    """Uses Discord's own timeout. Returns False if Discord refused, e.g. for administrators or higher roles."""
    try:
        await member.timeout(until, reason=truncate(reason, 512))
        return True
    except discord.HTTPException as e:
        log.info("Could not time out %s in %s: %s", member, member.guild.name, e)
        return False

# --- Parsing & formatting ---

MAX_DURATION = 365 * 86400
DURATION_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
DURATION_HELP = "Use a number and a unit, like `30s`, `10m`, `2h`, `1d` or `1h30m`, up to 1 year."

def parse_duration(text: str) -> int | None:
    """Turns '10m' or '1h30m' into seconds. Returns None if it isn't a duration between 1 second and 1 year."""
    text = text.lower().replace(" ", "")
    if not re.fullmatch(r"(?:[0-9]{1,9}[smhdw])+", text):
        return None
    seconds = sum(int(amount) * DURATION_UNITS[unit] for amount, unit in re.findall(r"([0-9]+)([smhdw])", text))
    return seconds if 0 < seconds <= MAX_DURATION else None

COLOR_NAMES = ("red", "blue", "green", "gold", "orange", "purple", "magenta", "teal", "yellow", "pink", "blurple")

def parse_color(text: str | None, default: discord.Color) -> discord.Color:
    """Reads a hex color like #FF5733 or a color name. Anything else gives the default."""
    text = (text or "").strip().lower()
    if text in COLOR_NAMES:
        return getattr(discord.Color, text)()
    match = re.fullmatch(r"(?:#|0x)?([0-9a-f]{6})", text)
    return discord.Color(int(match[1], 16)) if match else default

def truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 3] + "..."

def split_names(text: str) -> list[str]:
    """Splits a typed list on commas, semicolons and new lines."""
    return [name for part in re.split(r"[,;\n]", text) if (name := " ".join(part.split()))]

def clean_name(name: str, limit: int) -> str:
    return " ".join(name.split())[:limit].strip()

def number_repeats(names: list[str], limit: int) -> list[str]:
    """Two people can share a display name; adds a number so both can be told apart."""
    seen, result = {}, []
    for name in names:
        seen[name] = seen.get(name, 0) + 1
        result.append(name if seen[name] == 1 else f"{name[:limit - 5]} ({seen[name]})")
    return result

def user_label(user: discord.abc.User) -> str:
    return f"{user.mention} ({user} / {user.id})"

# --- Replies & logging ---

async def try_send(target, *args, **kwargs) -> discord.Message | None:
    """Sends a message where failure is acceptable (closed DMs, missing permissions). Returns None if it failed."""
    try:
        return await target.send(*args, **kwargs)
    except discord.HTTPException as e:
        log.debug("Could not send to %s: %s", target, e)
        return None

async def respond(interaction: discord.Interaction, content: str):
    """Privately replies whether or not the interaction was already answered."""
    try:
        if interaction.response.is_done():
            await interaction.followup.send(content, ephemeral=True)
        else:
            await interaction.response.send_message(content, ephemeral=True)
    except discord.HTTPException as e:
        log.warning("Could not reply to an interaction: %s", e)

async def send_log(bot, guild: discord.Guild, embed: discord.Embed):
    """Posts to the server's log channel, if there is one."""
    channel = bot.get_log_channel(guild)
    if not channel:
        return
    try:
        await channel.send(embed=embed)
    except discord.HTTPException as e:
        log.warning("Failed to post '%s' to the log channel in %s: %s", embed.title, guild.name, e)

async def log_mod_action(interaction: discord.Interaction, title: str, **fields):
    """Records a staff action in the log channel. Fields that are None are left out."""
    embed = discord.Embed(title=title, color=discord.Color.orange(), timestamp=discord.utils.utcnow())
    for name, value in fields.items():
        if value is not None:
            embed.add_field(name=name.replace("_", " "), value=truncate(str(value), 1024), inline=False)
    embed.add_field(name="Moderator", value=f"{interaction.user.mention} ({interaction.user.id})", inline=False)
    await send_log(interaction.client, interaction.guild, embed)

def explain_error(error: Exception) -> str:
    if isinstance(error, discord.Forbidden):
        return "❌ I don't have the Discord permissions to do that. `/settings` shows which ones I'm missing."
    if isinstance(error, discord.DiscordServerError):
        return "❌ Discord is having problems right now. Try again in a minute."
    return "❌ Something went wrong. The error was logged."

# --- Views and modals that tell the user when something breaks ---

class SafeView(discord.ui.View):
    async def on_error(self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item):
        log.error("Error in %s", type(self).__name__, exc_info=error)
        await respond(interaction, explain_error(error))

class SafeModal(discord.ui.Modal):
    async def on_error(self, interaction: discord.Interaction, error: Exception):
        log.error("Error in %s", type(self).__name__, exc_info=error)
        await respond(interaction, explain_error(error))
