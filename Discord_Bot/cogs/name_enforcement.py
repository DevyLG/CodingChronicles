import asyncio
import discord
from discord import app_commands
from discord.ext import commands, tasks
from cogs.utils import check_is_allowed, deny_if_outranked

STATE_LABELS = {
    "enabled": "🟢 Always enforced",
    "disabled": "🔴 Not enforced",
    "default": "🟡 Follows the server default"
}

@app_commands.allowed_installs(guilds=True, users=False)
@app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
class NameEnforcerCog(commands.GroupCog, name="name", description="Lock members' nicknames."):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.enforce_nicknames_loop.start()

    async def cog_unload(self):
        self.enforce_nicknames_loop.cancel()

    # --- Enforcement ---

    def forced_name(self, guild_id: int, user_id: int) -> str | None:
        """The nickname a member must have right now, or None if theirs isn't enforced."""
        if guild_id not in self.bot.name_enforced_guilds:
            return None
        nickname, state = self.bot.enforced_names.get(guild_id, {}).get(user_id, (None, None))
        if state == "enabled" or (state == "default" and guild_id in self.bot.name_enforce_all_guilds):
            return nickname
        return None

    async def enforce(self, member: discord.Member) -> bool:
        """Puts a member's enforced nickname back. Returns whether it had to be changed."""
        forced = self.forced_name(member.guild.id, member.id)
        if not forced or member.display_name == forced:
            return False
        if member.id == member.guild.owner_id or member.top_role >= member.guild.me.top_role:
            return False  # Discord doesn't let bots rename these members
        try:
            await member.edit(nick=forced, reason="Enforced nickname")
        except discord.HTTPException:
            pass
        return True

    @tasks.loop(seconds=30)
    async def enforce_nicknames_loop(self):
        """Catches changes made while the bot was offline or lacked permission."""
        for guild_id in list(self.bot.name_enforced_guilds):
            guild = self.bot.get_guild(guild_id)
            if not guild:
                continue
            for user_id in list(self.bot.enforced_names.get(guild_id, {})):
                member = guild.get_member(user_id)
                if member and await self.enforce(member):
                    await asyncio.sleep(0.5)

    @enforce_nicknames_loop.before_loop
    async def before_enforce_loop(self):
        await self.bot.wait_until_ready()

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        await self.enforce(member)

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        if before.display_name != after.display_name:
            await self.enforce(after)

    # --- Commands ---

    async def save(self, guild_id: int, user_id: int, nickname: str, state: str):
        await self.bot.db.async_set_enforced_name(guild_id, user_id, nickname, state)
        self.bot.enforced_names.setdefault(guild_id, {})[user_id] = (nickname, state)

    @app_commands.command(name="change", description="Sets a member's nickname and stops them from changing it.")
    @app_commands.describe(member="Whose nickname to set", name="The nickname they must keep")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def name_change(self, interaction: discord.Interaction, member: discord.Member, name: str):
        if member.id != interaction.user.id and await deny_if_outranked(interaction, member):
            return
        # Discord collapses repeated spaces, which would make the name look changed forever
        nickname = " ".join(name.split())
        if not 1 <= len(nickname) <= 32:
            await interaction.response.send_message("❌ A nickname must be 1 to 32 characters long.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        await self.save(interaction.guild_id, member.id, nickname, "enabled")
        try:
            await member.edit(nick=nickname, reason=f"Nickname set by {interaction.user}")
            reply = f"✅ {member.mention} is now **{discord.utils.escape_markdown(nickname)}**."
        except discord.HTTPException:
            reply = f"⚠️ I saved the name, but I'm not allowed to rename {member.mention}. My role must be above theirs, and nobody can rename the server owner."
        if interaction.guild_id not in self.bot.name_enforced_guilds:
            reply += "\nℹ️ Name enforcement is off in this server, so they can still change it. Turn it on with `/name server`."
        await interaction.followup.send(reply, ephemeral=True)

    @app_commands.command(name="remove", description="Forgets a member's enforced nickname, so they can change it again.")
    @app_commands.describe(member="Whose enforced nickname to remove")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def name_remove(self, interaction: discord.Interaction, member: discord.User):
        # Takes any user, so people who left the server can be removed too
        if isinstance(member, discord.Member) and member.id != interaction.user.id and await deny_if_outranked(interaction, member):
            return
        if self.bot.enforced_names.get(interaction.guild_id, {}).pop(member.id, None) is None:
            await interaction.response.send_message(f"❌ {member.mention} doesn't have an enforced nickname.", ephemeral=True)
            return
        await self.bot.db.async_remove_enforced_name(interaction.guild_id, member.id)
        await interaction.response.send_message(f"✅ {member.mention} can change their nickname again.", ephemeral=True)

    @app_commands.command(name="toggle", description="Turns enforcement on or off for one member, or sets the default.")
    @app_commands.describe(state="What to change it to", member="Who to change it for. Leave empty to change the server default")
    @app_commands.choices(state=[
        app_commands.Choice(name="On", value="on"),
        app_commands.Choice(name="Off", value="off"),
        app_commands.Choice(name="Reset (follow the server default)", value="reset")
    ])
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def name_toggle(self, interaction: discord.Interaction, state: str, member: discord.Member = None):
        guild_id = interaction.guild_id
        if member is None:
            if state == "reset":
                await interaction.response.send_message("❌ The server default can only be on or off. To reset one person, choose a member.", ephemeral=True)
                return
            await self.bot.set_flag("name_enforce_all_guilds", guild_id, state == "on")
            if state == "on":
                reply = "🟢 By default, everyone's saved nickname is now enforced, except members set to off."
            else:
                reply = "🔴 By default, saved nicknames are no longer enforced, except for members set to on."
            await interaction.response.send_message(reply, ephemeral=True)
            return

        if await deny_if_outranked(interaction, member):
            return
        saved = self.bot.enforced_names.get(guild_id, {}).get(member.id)
        if not saved:
            await interaction.response.send_message(f"❌ {member.mention} doesn't have an enforced nickname. Set one with `/name change`.", ephemeral=True)
            return
        new_state = {"on": "enabled", "off": "disabled", "reset": "default"}[state]
        await self.save(guild_id, member.id, saved[0], new_state)
        await interaction.response.send_message(f"{member.mention}: {STATE_LABELS[new_state]}", ephemeral=True)

    @app_commands.command(name="server", description="The main switch for nickname enforcement in this server.")
    @app_commands.describe(state="Turn nickname enforcement on or off")
    @app_commands.choices(state=[
        app_commands.Choice(name="On", value="on"),
        app_commands.Choice(name="Off", value="off")
    ])
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def name_server(self, interaction: discord.Interaction, state: str):
        await self.bot.set_flag("name_enforced_guilds", interaction.guild_id, state == "on")
        reply = "🟢 Nickname enforcement is **on** in this server." if state == "on" else "🔴 Nickname enforcement is **off** in this server. Saved names are kept."
        await interaction.response.send_message(reply, ephemeral=True)

    @app_commands.command(name="list", description="Shows all enforced nicknames in this server.")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def name_list(self, interaction: discord.Interaction):
        names = self.bot.enforced_names.get(interaction.guild_id)
        if not names:
            await interaction.response.send_message("ℹ️ No nicknames are enforced in this server. Add one with `/name change`.", ephemeral=True)
            return
        switched_on = interaction.guild_id in self.bot.name_enforced_guilds
        default_on = interaction.guild_id in self.bot.name_enforce_all_guilds
        lines = [
            f"<@{user_id}> → **{discord.utils.escape_markdown(nickname)}** • {STATE_LABELS[state]}"
            for user_id, (nickname, state) in list(names.items())[:30]
        ]
        embed = discord.Embed(title="📋 Enforced Nicknames", description="\n".join(lines), color=discord.Color.blue())
        embed.add_field(name="Enforcement in this server", value="🟢 On" if switched_on else "🔴 Off (`/name server` turns it on)")
        embed.add_field(name="Server default", value="Enforced" if default_on else "Not enforced")
        if len(names) > 30:
            embed.set_footer(text=f"Showing 30 of {len(names)}.")
        await interaction.response.send_message(embed=embed, ephemeral=True)

async def setup(bot):
    await bot.add_cog(NameEnforcerCog(bot))
