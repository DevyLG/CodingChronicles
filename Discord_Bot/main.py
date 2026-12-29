import asyncio
import hashlib
import json
import logging
import os
import sys

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

from cogs.live import ActionError
from cogs.utils import explain_error, respond
from db_manager import DatabaseManager

log = logging.getLogger("bot")

# --- Configuration & Environment ---

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# Shared code in the cogs folder that isn't a feature by itself
NOT_FEATURES = {'utils.py', 'logs.py', 'live.py', 'players.py', 'pet_art.py', 'pet_adventure.py', 'pet_boss.py', 'pet_creatures.py', 'pet_play.py', 'pet_rewards.py'}
COGS_DIR = os.path.join(BASE_DIR, "cogs")

load_dotenv(os.path.join(BASE_DIR, ".env"))
DISCORD_TOKEN = os.getenv('DISCORD_TOKEN')
if not DISCORD_TOKEN:
    raise RuntimeError("CRITICAL: DISCORD_TOKEN environment variable is missing.")

try:
    DEV_ID = int(os.getenv('DEV_ID', 445681610965123082))
except ValueError:
    DEV_ID = 445681610965123082


class BotCommandTree(app_commands.CommandTree):
    """Blocks muted members from speaking through slash commands, and explains command errors."""

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        bot = interaction.client
        if not interaction.guild_id or not bot.is_muted(interaction.guild_id, interaction.user.id):
            return True
        # Staff stay exempt so an owner or bot admin can never be locked out of /unmute
        if bot.is_allowed(interaction):
            return True
        if interaction.type is discord.InteractionType.application_command:
            await interaction.response.send_message("🤐 You are muted in this server and cannot use commands here.", ephemeral=True)
        return False

    async def on_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        original = getattr(error, "original", error)
        if isinstance(error, app_commands.CheckFailure) and interaction.response.is_done():
            return  # The feature already said why
        if isinstance(error, app_commands.CheckFailure):
            message = "❌ You don't have permission to use this command."
        elif isinstance(error, app_commands.TransformerError):
            message = f"❌ `{error.value}` isn't a valid value for that option."
        elif isinstance(error, (app_commands.CommandSignatureMismatch, app_commands.CommandNotFound)):
            message = "🔄 This command was just updated. Restart Discord (Ctrl+R) and try again."
        elif isinstance(original, ActionError):
            message = str(original)
        else:
            name = interaction.command.qualified_name if interaction.command else "unknown"
            log.error("Error in /%s (server %s)", name, interaction.guild_id, exc_info=original)
            message = explain_error(original)
        await respond(interaction, message)


class MyBot(commands.Bot):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.db = DatabaseManager()
        self.dev_id = DEV_ID
        self.failed_extensions: list[str] = []
        self.sync_task: asyncio.Task | None = None

        # --- Settings kept in memory (see the tables at the top of db_manager.py) ---
        # Change these with add_to / remove_from / set_value / clear_value / set_flag and the methods next to them so they are saved too.
        self.bot_admins: dict[int, set[int]] = {}
        self.muted_members: dict[int, set[int]] = {}
        self.voicebanned_members: dict[int, set[int]] = {}
        self.voice_muted_members: dict[int, set[int]] = {}
        self.blocked_words: dict[int, set[str]] = {}
        self.filter_exempt_roles: dict[int, set[int]] = {}
        self.filter_exempt_channels: dict[int, set[int]] = {}
        self.ticket_staff_roles: dict[int, set[int]] = {}
        self.autoroles: dict[int, set[int]] = {}

        self.honeypot_channels: dict[int, int] = {}
        self.honeypot_log_channels: dict[int, int] = {}
        self.mod_log_channels: dict[int, int] = {}
        self.boss_channels: dict[int, int] = {}
        self.joinshield_settings: dict[int, int] = {}
        self.audit_log_enabled: dict[int, int] = {}
        self.welcome_settings: dict[int, dict] = {}

        self.antispam_guilds: set[int] = set()
        self.invite_block_guilds: set[int] = set()
        self.name_enforced_guilds: set[int] = set()
        self.name_enforce_all_guilds: set[int] = set()
        self.enforced_names: dict[int, dict[int, tuple[str, str]]] = {}  # {guild: {user: (nickname, state)}}

        self.reddit_mode_channels: set[int] = set()
        self.smash_or_pass_channels: set[int] = set()
        self.temp_generators: set[int] = set()
        self.pet_owners: set[int] = set()  # {user}. Only they earn coins

        # Messages with a role menu, giveaway or poll, so other deletions don't need the database
        self.tracked_messages: set[int] = set()

        # --- Not saved ---
        self.spam_move_tasks: dict[tuple[int, int], asyncio.Task] = {}

    # --- Startup ---

    async def setup_hook(self):
        await self.db.init_db()
        await self.load_data()
        await self.load_cogs()
        await self.register_persistent_views()
        # In the background: Discord can make command updates wait
        self.sync_task = asyncio.create_task(self.sync_commands())

    async def load_cogs(self):
        for filename in sorted(os.listdir(COGS_DIR)):
            if not filename.endswith('.py') or filename in NOT_FEATURES:
                continue
            try:
                await self.load_extension(f'cogs.{filename[:-3]}')
            except Exception:
                self.failed_extensions.append(filename)
                log.exception("Failed to load %s", filename)
        log.info("Loaded %d features%s", len(self.cogs), f"; FAILED: {', '.join(self.failed_extensions)}" if self.failed_extensions else "")

    async def register_persistent_views(self):
        """Reconnects buttons and menus on messages sent before the restart."""
        async def giveaways():
            from cogs.giveaways import GiveawayView
            for giveaway in await self.db.async_load_active_giveaways():
                self.add_view(GiveawayView(giveaway.giveaway_id))

        async def role_menus():
            from cogs.roles import RoleMenuView
            for options in (await self.db.async_load_all_role_menus()).values():
                self.add_view(RoleMenuView(options))

        async def polls():
            from cogs.polls import PollView
            for message_id, question, options_json in await self.db.async_load_all_polls():
                self.add_view(PollView(message_id, question, json.loads(options_json)))

        async def tickets():
            from cogs.tickets import TicketWelcomeView
            self.add_view(TicketWelcomeView())

        async def siege_roulette():
            from cogs.siegeroulette import SiegeRouletteView
            self.add_view(SiegeRouletteView(self))

        async def temp_voice():
            from cogs.tempvoice import TempVoiceControlView
            self.add_view(TempVoiceControlView())

        for register in (giveaways, role_menus, polls, tickets, siege_roulette, temp_voice):
            try:
                await register()
            except Exception:
                log.exception("Buttons for %s won't work until the next restart", register.__name__)

    async def sync_commands(self, force: bool = False) -> int | None:
        """Sends slash commands to Discord if they changed since the last time. Returns how many, or None if skipped."""
        if self.failed_extensions and not force:
            log.warning("Not updating slash commands, because that would remove the ones that failed to load")
            return None
        try:
            payload = sorted((c.to_dict(self.tree) for c in self.tree.get_commands()), key=lambda c: (c["name"], c.get("type", 1)))
            fingerprint = hashlib.sha256(json.dumps([self.application_id, payload], sort_keys=True).encode()).hexdigest()
            if not force and fingerprint == await self.db.async_get_setting("synced_commands"):
                return None
            synced = await self.tree.sync()
            await self.db.async_set_setting("synced_commands", fingerprint)
            log.info("Updated %d slash commands on Discord", len(synced))
            return len(synced)
        except Exception:
            if force:
                raise
            log.exception("Could not update slash commands; use !sync to try again")
            return None

    async def load_data(self):
        for name, value in (await self.db.get_all_data()).items():
            setattr(self, name, value)

    # --- Changing saved settings (database first, then memory) ---

    async def add_to(self, name: str, guild_id: int, value):
        await self.db.async_add_to_set(name, guild_id, value)
        getattr(self, name).setdefault(guild_id, set()).add(value)

    async def remove_from(self, name: str, guild_id: int, value) -> bool:
        """Returns whether the value was there."""
        await self.db.async_remove_from_set(name, guild_id, value)
        values = getattr(self, name).get(guild_id, set())
        found = value in values
        values.discard(value)
        return found

    def has(self, name: str, guild_id: int, value) -> bool:
        return value in getattr(self, name).get(guild_id, ())

    async def set_value(self, name: str, guild_id: int, value):
        await self.db.async_set_value(name, guild_id, value)
        getattr(self, name)[guild_id] = value

    async def clear_value(self, name: str, guild_id: int) -> bool:
        """Returns whether there was a value."""
        await self.db.async_clear_value(name, guild_id)
        return getattr(self, name).pop(guild_id, None) is not None

    async def set_flag(self, name: str, guild_id: int, enabled: bool):
        await self.db.async_set_flag(name, guild_id, enabled)
        (getattr(self, name).add if enabled else getattr(self, name).discard)(guild_id)

    async def toggle_channel_mode(self, name: str, channel_id: int) -> bool:
        """Returns whether the mode is on now."""
        channels = getattr(self, name)
        enabled = channel_id not in channels
        await self.db.async_set_channel_mode(name, channel_id, enabled)
        (channels.add if enabled else channels.discard)(channel_id)
        return enabled

    async def set_enforced_name(self, guild_id: int, user_id: int, nickname: str, state: str):
        await self.db.async_set_enforced_name(guild_id, user_id, nickname, state)
        self.enforced_names.setdefault(guild_id, {})[user_id] = (nickname, state)

    async def remove_enforced_name(self, guild_id: int, user_id: int) -> bool:
        """Returns whether there was one."""
        await self.db.async_remove_enforced_name(guild_id, user_id)
        return self.enforced_names.get(guild_id, {}).pop(user_id, None) is not None

    async def set_temp_generator(self, guild_id: int, channel_id: int, enabled: bool):
        if enabled:
            await self.db.async_add_temp_generator(channel_id, guild_id)
            self.temp_generators.add(channel_id)
        else:
            await self.db.async_remove_temp_generator(channel_id)
            self.temp_generators.discard(channel_id)

    async def hatch_pet(self, user_id: int, pet: dict) -> bool:
        """Returns False if they already have a pet."""
        hatched = await self.db.async_create_pet(user_id, pet)
        self.pet_owners.add(user_id)
        return hatched

    async def remove_pets(self, user_id: int):
        """All of someone's pets. They keep their coins and can hatch a new one."""
        await self.db.async_delete_pet(user_id)
        self.pet_owners.discard(user_id)

    # --- Shared checks ---

    def runs_bot(self, guild: discord.Guild | None, user_id: int) -> bool:
        """Whether they are the developer, the server owner or a bot admin of this server."""
        if user_id == self.dev_id:
            return True
        return guild is not None and (user_id == guild.owner_id or self.has("bot_admins", guild.id, user_id))

    def is_allowed(self, interaction: discord.Interaction) -> bool:
        """Whether the user may use the staff commands here."""
        return self.runs_bot(interaction.guild, interaction.user.id)

    def is_staff(self, guild: discord.Guild, user: discord.abc.User) -> bool:
        """Whether the word filter, spam protection and the honeypot leave this person alone: whoever runs the bot, and administrators."""
        permissions = getattr(user, "guild_permissions", None)
        return self.runs_bot(guild, user.id) or (permissions is not None and permissions.administrator)

    def is_muted(self, guild_id: int, user_id: int) -> bool:
        return self.has("muted_members", guild_id, user_id)


bot = MyBot(
    command_prefix="!",
    intents=discord.Intents.all(),
    tree_cls=BotCommandTree,
    help_command=None,
    activity=discord.Game(name="/help")
)

# --- Event Listeners ---

@bot.event
async def on_ready():
    log.info("Logged in as %s, in %d server(s)", bot.user, len(bot.guilds))

@bot.event
async def on_command_error(ctx: commands.Context, error: commands.CommandError):
    # Other bots share the ! prefix, and the developer commands should stay unnoticed
    if not isinstance(error, (commands.CommandNotFound, commands.CheckFailure)):
        log.error("Error in !%s", ctx.command, exc_info=getattr(error, "original", error))

@bot.event
async def on_raw_message_delete(payload: discord.RawMessageDeleteEvent):
    await forget_messages({payload.message_id})

@bot.event
async def on_raw_bulk_message_delete(payload: discord.RawBulkMessageDeleteEvent):
    await forget_messages(payload.message_ids)

async def forget_messages(message_ids: set[int]):
    """Cleans up role menus, giveaways and polls whose messages were deleted."""
    tracked = bot.tracked_messages & message_ids
    if tracked:
        await bot.db.async_forget_messages(tracked)
        bot.tracked_messages -= tracked

@bot.event
async def on_guild_channel_delete(channel: discord.abc.GuildChannel):
    """Cleans up after channels that are deleted by hand, so nothing keeps pointing at them."""
    await bot.db.async_forget_channel(channel.id)
    for channels in (bot.temp_generators, bot.reddit_mode_channels, bot.smash_or_pass_channels, bot.filter_exempt_channels.get(channel.guild.id, set())):
        channels.discard(channel.id)

# --- Developer Text Commands ---
# Slash commands update themselves at startup; these are for doing it by hand.

def is_developer():
    async def predicate(ctx: commands.Context) -> bool:
        return ctx.author.id == bot.dev_id or await bot.is_owner(ctx.author)
    return commands.check(predicate)

@bot.command(aliases=["dev_sync"])
@is_developer()
async def sync(ctx: commands.Context):
    """Updates slash commands everywhere."""
    try:
        await ctx.send(f"✅ Updated {await bot.sync_commands(force=True)} commands everywhere. Restart Discord (Ctrl+R) if you don't see them.")
    except Exception as e:
        await ctx.send(f"❌ Failed to update commands: {e}")

@bot.command(aliases=["dev_testsync"])
@is_developer()
@commands.guild_only()
async def testsync(ctx: commands.Context):
    """Copies slash commands to this server only. They show up twice until !unsync."""
    try:
        bot.tree.copy_global_to(guild=ctx.guild)
        synced = await bot.tree.sync(guild=ctx.guild)
        await ctx.send(f"⚡ Copied {len(synced)} commands to **{ctx.guild.name}**. Use `!unsync` to remove the copies.")
    except Exception as e:
        await ctx.send(f"❌ Failed to copy commands: {e}")

@bot.command()
@is_developer()
@commands.guild_only()
async def unsync(ctx: commands.Context):
    """Removes this server's own copies of the slash commands."""
    try:
        bot.tree.clear_commands(guild=ctx.guild)
        await bot.tree.sync(guild=ctx.guild)
        await ctx.send("🧹 Removed this server's command copies. The normal commands still work.")
    except Exception as e:
        await ctx.send(f"❌ Failed to remove the copies: {e}")

# Run the Bot
if __name__ == "__main__":
    # Names with emoji must never crash logging on consoles that can't show them
    sys.stdout.reconfigure(errors="backslashreplace")
    discord.utils.setup_logging(handler=logging.StreamHandler(sys.stdout), root=True)
    bot.run(DISCORD_TOKEN, log_handler=None)
