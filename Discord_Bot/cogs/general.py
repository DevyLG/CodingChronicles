import discord
from discord import app_commands
from discord.ext import commands
from cogs.logs import log_channel
from cogs.utils import SafeView, check_is_allowed, truncate

# Which features /help lists under each heading. The commands and descriptions come from the commands themselves.
HELP_CATEGORIES = {
    "🛡️ Moderation": ("MutesCog", "ModerationCog", "WarningsCog", "FilterCog"),
    "🔒 Server Protection": ("AntiSpamCog", "ProtectionCog", "HoneypotCog", "AuditLogCog"),
    "👑 Server Setup": ("AdminCog", "AnnouncementsCog", "welcome", "RolesCog", "autorole", "name"),
    "🎫 Tickets": ("ticket",),
    "🔊 Temporary Voice": ("tempvoice",),
    "🎉 Community": ("PollsCog", "GiveawaysCog", "RemindersCog", "TournamentCog"),
    "🐾 Pets & Coins": ("PetCog", "AdventureCog", "CratesCog", "PetAdminCog", "PetBookCog", "TogetherCog", "PetGamesCog", "guild", "BossCog", "LeaderboardCog", "EconomyCog", "LuckCog"),
    "🎯 Games & Tools": ("SquadsCog", "SiegeRouletteCog", "UtilityCog", "GeneralCog"),
}

# What the bot needs in a server, and what stops working without it
NEEDED_PERMISSIONS = {
    "manage_roles": "auto-roles, role menus, roles in the coin shop, tickets and lockdowns",
    "manage_channels": "tickets, temporary voice and lockdowns",
    "moderate_members": "mutes and spam protection",
    "manage_guild": "pausing invites during raids",
    "manage_messages": "word filter, spam protection and purge",
    "manage_nicknames": "nickname enforcement",
    "kick_members": "Join Shield",
    "ban_members": "honeypot",
    "mute_members": "voice mutes",
    "move_members": "voice bans, temporary voice and move spam",
    "read_message_history": "purge and ticket transcripts",
    "embed_links": "most replies in channels",
    "attach_files": "ticket transcripts",
    "add_reactions": "Reddit mode and Smash or Pass",
}

# Where Discord's settings use a different name
PERMISSION_LABELS = {"moderate_members": "Time Out Members", "manage_guild": "Manage Server"}

async def can_use(command: app_commands.Command, interaction: discord.Interaction) -> bool:
    try:
        return all([await discord.utils.maybe_coroutine(check, interaction) for check in command.checks])
    except app_commands.CheckFailure:
        return False

async def help_pages(interaction: discord.Interaction) -> dict[str, list[app_commands.Command]]:
    """The commands this person can use, grouped by category."""
    tree = interaction.client.tree
    by_cog = {}
    for command in tree.walk_commands():
        if isinstance(command, app_commands.Command) and await can_use(command, interaction):
            by_cog.setdefault(command.binding.qualified_name, []).append(command)
    pages = {}
    for category, cog_names in HELP_CATEGORIES.items():
        found = [command for name in cog_names for command in by_cog.pop(name, ())]
        if found:
            pages[category] = found
    if leftover := [command for found in by_cog.values() for command in found]:
        pages["📦 Other"] = leftover
    return pages

def build_help_overview(pages: dict[str, list[app_commands.Command]]) -> discord.Embed:
    embed = discord.Embed(
        title="📖 Help",
        description="Choose a category below to see what each command does.\nOnly commands you can use here are listed.",
        color=discord.Color.blue()
    )
    for category, found in pages.items():
        names = sorted({command.qualified_name.split()[0] for command in found})
        embed.add_field(name=category, value=truncate(" ".join(f"`/{name}`" for name in names), 1024), inline=False)
    return embed

def build_help_page(category: str, found: list[app_commands.Command]) -> discord.Embed:
    lines = [f"**/{command.qualified_name}**\n{command.description}" for command in found]
    return discord.Embed(title=category, description=truncate("\n".join(lines), 4096), color=discord.Color.blue())

class HelpSelect(discord.ui.Select):
    def __init__(self, pages: dict[str, list[app_commands.Command]]):
        super().__init__(placeholder="Choose a category...", options=[
            discord.SelectOption(label="📖 Overview", value="overview"),
            *(discord.SelectOption(label=category, description=f"{len(found)} commands", value=category) for category, found in pages.items())
        ])
        self.pages = pages

    async def callback(self, interaction: discord.Interaction):
        choice = self.values[0]
        embed = build_help_overview(self.pages) if choice == "overview" else build_help_page(choice, self.pages[choice])
        await interaction.response.edit_message(embed=embed)

class HelpView(SafeView):
    def __init__(self, pages: dict[str, list[app_commands.Command]]):
        super().__init__(timeout=600)
        self.add_item(HelpSelect(pages))

class GeneralCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="help", description="Shows what the bot can do.")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def help(self, interaction: discord.Interaction):
        pages = await help_pages(interaction)
        await interaction.response.send_message(embed=build_help_overview(pages), view=HelpView(pages), ephemeral=True)

    @app_commands.command(name="settings", description="Shows how the bot is set up here and what it's missing.")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def settings(self, interaction: discord.Interaction):
        bot, guild = self.bot, interaction.guild
        locked = await bot.db.async_get_locked_channels(guild.id)

        def mentions(ids, prefix: str) -> str:
            return ", ".join(f"<{prefix}{i}>" for i in ids)

        def channel(channel_id: int | None) -> str:
            if not channel_id:
                return "❌ Off"
            return f"✅ <#{channel_id}>" if guild.get_channel(channel_id) else "⚠️ The channel was deleted"

        def in_guild(channel_ids: set[int]) -> str:
            return mentions([i for i in channel_ids if guild.get_channel(i)], "#")

        general_log = log_channel(bot, guild)
        min_days = bot.joinshield_settings.get(guild.id)
        words = len(bot.blocked_words.get(guild.id, ()))
        names = len(bot.enforced_names.get(guild.id, ()))
        sections = {
            "🛡️ Moderation": (
                ("Log channel", f"✅ {general_log.mention}" if general_log else "⚠️ None. Set one with `/setlogchannel`"),
                ("Audit log", "✅ On" if bot.audit_log_enabled.get(guild.id) else "❌ Off"),
                ("Word filter", f"✅ {words} blocked" if words else "❌ Off"),
                ("Muted", len(bot.muted_members.get(guild.id, ())) or "Nobody"),
                ("Voice banned", len(bot.voicebanned_members.get(guild.id, ())) or "Nobody"),
            ),
            "🔒 Protection": (
                ("Spam and raids", f"✅ On, invite links {'deleted' if guild.id in bot.invite_block_guilds else 'allowed'}" if guild.id in bot.antispam_guilds else "❌ Off. Turn it on with `/antispam`"),
                ("Join Shield", f"✅ Accounts must be {min_days} days old" if min_days else "❌ Off"),
                ("Honeypot", channel(bot.honeypot_channels.get(guild.id))),
                ("Locked channels", mentions(locked, "#") or "None"),
            ),
            "👥 Members": (
                ("Bot admins", mentions(bot.bot_admins.get(guild.id, ()), "@") or "None"),
                ("Auto-roles", mentions(bot.autoroles.get(guild.id, ()), "@&") or "None"),
                ("Welcome messages", channel((bot.welcome_settings.get(guild.id) or {}).get("channel_id"))),
                ("Enforced nicknames", f"{names} saved, enforcement {'on' if guild.id in bot.name_enforced_guilds else 'off'}"),
            ),
            "💬 Channels": (
                ("Ticket staff", mentions(bot.ticket_staff_roles.get(guild.id, ()), "@&") or "❌ None, so tickets are off"),
                ("Join-to-create voice", in_guild(bot.temp_generators) or "None"),
                ("Reddit mode", in_guild(bot.reddit_mode_channels) or "None"),
                ("Smash or Pass", in_guild(bot.smash_or_pass_channels) or "None"),
            ),
        }
        embed = discord.Embed(title=truncate(f"⚙️ Settings for {guild.name}", 256), color=discord.Color.blue())
        for title, rows in sections.items():
            embed.add_field(name=title, value=truncate("\n".join(f"**{label}**: {truncate(str(value), 300)}" for label, value in rows), 1024), inline=False)

        granted = guild.me.guild_permissions
        missing = [f"**{PERMISSION_LABELS.get(name) or name.replace('_', ' ').title()}** ({use})" for name, use in NEEDED_PERMISSIONS.items() if not getattr(granted, name)]
        embed.add_field(name="🔑 My permissions", value=truncate("⚠️ I'm missing:\n" + "\n".join(missing), 1024) if missing else "✅ I have everything I need", inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)

async def setup(bot):
    await bot.add_cog(GeneralCog(bot))
