import re
import discord
from discord import app_commands
from discord.ext import commands
from cogs.utils import SafeView, check_is_allowed, is_self_assignable, parse_color, role_problem, truncate

CUSTOM_EMOJI = re.compile(r"<a?:[a-zA-Z0-9_]+:[0-9]+>")
ROLE_REFERENCE = re.compile(r"<@&([0-9]+)>|([0-9]{15,20})")

def is_valid_emoji(text: str | None) -> bool:
    text = (text or "").strip()
    if CUSTOM_EMOJI.fullmatch(text):
        return True
    # Standard emoji: at least one non-ASCII character and no letters
    return any(ord(c) > 127 for c in text) and not any(c.isalpha() for c in text)

def find_role(guild: discord.Guild, text: str) -> discord.Role | None:
    """Finds a role by mention, ID or name. Names may contain numbers, like 'Level 5'."""
    match = ROLE_REFERENCE.fullmatch(text)
    if match:
        return guild.get_role(int(match[1] or match[2]))
    name = text.lstrip("@").casefold()
    return discord.utils.find(lambda role: role.name.casefold() == name, guild.roles)

class RoleMenuButton(discord.ui.Button):
    def __init__(self, role_id: int, label: str, emoji: str = None):
        super().__init__(
            label=truncate(label, 80),
            style=discord.ButtonStyle.secondary,
            custom_id=f"rolemenu:role:{role_id}",
            emoji=emoji.strip() if is_valid_emoji(emoji) else None
        )
        self.role_id = role_id

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        member = interaction.user
        role = interaction.guild.get_role(self.role_id)
        try:
            if not role:
                reply = "❌ That role was deleted."
            elif role in member.roles:
                await member.remove_roles(role, reason="Role menu")
                reply = f"➖ Removed **{role.name}**."
            elif not is_self_assignable(role):
                # The role may have gained staff permissions since the menu was made
                reply = f"❌ You can't give yourself **{role.name}** because it has staff permissions."
            else:
                await member.add_roles(role, reason="Role menu")
                reply = f"✅ You now have **{role.name}**."
        except discord.Forbidden:
            reply = f"❌ I'm not allowed to manage **{role.name}**. Ask staff to move my role above it in the server settings."
        await interaction.followup.send(reply, ephemeral=True)

class RoleMenuView(SafeView):
    def __init__(self, options):
        """options: [(role_id, label, emoji)]"""
        super().__init__(timeout=None)
        for role_id, label, emoji in options:
            self.add_item(RoleMenuButton(role_id, label, emoji))

class RolesCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def parse_options(self, interaction: discord.Interaction, text: str) -> tuple[list[tuple], str | None]:
        """Reads '@Role, emoji, label | @Role2 ...'. Returns (options, error message)."""
        options = {}
        for entry in re.split(r"[|;\n]", text):
            parts = [part.strip() for part in entry.split(",", 2)]
            if not parts[0]:
                continue
            role = find_role(interaction.guild, parts[0])
            if not role:
                return [], f"❌ I can't find the role `{truncate(parts[0], 100)}`. Mention it like @Role, or type its exact name."
            if problem := role_problem(interaction, role):
                return [], problem

            extras = [part for part in parts[1:] if part]
            emoji = extras.pop(0) if extras and is_valid_emoji(extras[0]) else None
            if len(parts) == 3 and parts[1] and not emoji and len(extras) > 1:
                extras.pop(0)  # Three parts means the middle one was meant to be an emoji
            options[role.id] = (role.id, truncate(extras[0] if extras else role.name, 80), emoji)

        if not options:
            return [], "❌ Add at least one role. For example: `@Gamer, 🎮, Gaming | @Artist, 🎨`"
        if len(options) > 25:
            return [], "❌ A menu can have at most 25 roles."
        return list(options.values()), None

    @app_commands.command(name="rolemenu", description="Posts buttons that let members give themselves roles.")
    @app_commands.describe(
        channel="Where to post the menu",
        embed_title="The menu's title",
        embed_description="The text under the title",
        options="Role, emoji, button text (last two optional), split by |. E.g. @Gamer, 🎮, Gaming | @Artist",
        color="A hex color like #FF5733, or a name like red"
    )
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def rolemenu(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
        embed_title: app_commands.Range[str, 1, 256],
        embed_description: app_commands.Range[str, 1, 4000],
        options: str,
        color: str = None
    ):
        await interaction.response.defer(ephemeral=True)
        parsed, error = self.parse_options(interaction, options)
        if error:
            await interaction.followup.send(error, ephemeral=True)
            return

        embed = discord.Embed(title=embed_title, description=embed_description, color=parse_color(color, discord.Color.blue()))
        try:
            message = await channel.send(embed=embed, view=RoleMenuView(parsed))
        except discord.HTTPException as e:
            await interaction.followup.send(f"❌ I couldn't post the menu in {channel.mention}: {e}", ephemeral=True)
            return
        await self.bot.db.async_create_role_menu(message.id, interaction.guild_id, channel.id, parsed)
        self.bot.tracked_messages.add(message.id)
        await interaction.followup.send(f"✅ Role menu posted: {message.jump_url}", ephemeral=True)

async def setup(bot):
    await bot.add_cog(RolesCog(bot))
