import asyncio
import logging
import discord
from discord import app_commands
from discord.ext import commands
from cogs.utils import check_is_allowed, is_self_assignable, role_problem

log = logging.getLogger("bot.autoroles")

@app_commands.allowed_installs(guilds=True, users=False)
@app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
class AutoRolesCog(commands.GroupCog, name="autorole", description="Give new members roles automatically."):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="add", description="Gives a role to everyone who joins from now on.")
    @app_commands.describe(role="The role new members should get")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def autorole_add(self, interaction: discord.Interaction, role: discord.Role):
        if problem := role_problem(interaction, role):
            await interaction.response.send_message(problem, ephemeral=True)
            return
        await self.bot.add_to("autoroles", interaction.guild_id, role.id)
        await interaction.response.send_message(f"✅ New members will get {role.mention} when they join.", ephemeral=True)

    @app_commands.command(name="remove", description="Stops giving a role to new members.")
    @app_commands.describe(role="The role to stop giving out")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def autorole_remove(self, interaction: discord.Interaction, role: discord.Role):
        if await self.bot.remove_from("autoroles", interaction.guild_id, role.id):
            await interaction.response.send_message(f"✅ New members will no longer get {role.mention}.", ephemeral=True)
        else:
            await interaction.response.send_message(f"❌ {role.mention} isn't an auto-role.", ephemeral=True)

    @app_commands.command(name="list", description="Shows which roles new members get.")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def autorole_list(self, interaction: discord.Interaction):
        role_ids = self.bot.autoroles.get(interaction.guild_id)
        if not role_ids:
            await interaction.response.send_message("ℹ️ New members don't get any roles. Add one with `/autorole add`.", ephemeral=True)
            return
        embed = discord.Embed(
            title="📋 Auto-Roles",
            description="New members get:\n" + "\n".join(f"• <@&{role_id}>" for role_id in role_ids),
            color=discord.Color.blue()
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        guild = member.guild
        if not self.bot.autoroles.get(guild.id):
            return

        # Give Join Shield a moment to kick the member first
        await asyncio.sleep(2)
        if not guild.get_member(member.id):
            return

        roles = []
        for role_id in self.bot.autoroles.get(guild.id, ()):
            role = guild.get_role(role_id)
            if role and role >= guild.me.top_role:
                # Discord would refuse it, and the roles after it would be skipped
                log.warning("Skipped auto-role %s in %s because it is above my highest role", role.name, guild.name)
            elif role and is_self_assignable(role):
                roles.append(role)
            elif role:
                # The role may have gained staff permissions since it was configured
                log.warning("Skipped auto-role %s in %s because it has staff permissions", role.name, guild.name)
        if not roles:
            return
        try:
            await member.add_roles(*roles, reason="Auto-role on join")
        except discord.HTTPException as e:
            log.warning("Could not give auto-roles to %s in %s: %s", member, guild.name, e)

async def setup(bot):
    await bot.add_cog(AutoRolesCog(bot))
