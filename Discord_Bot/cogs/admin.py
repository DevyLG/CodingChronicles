import discord
from discord import app_commands
from discord.ext import commands
from cogs.logs import log_mod_action
from cogs.utils import check_is_owner, user_label

class AdminCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="addadmin", description="Lets someone use the bot's staff commands in this server.")
    @app_commands.describe(user="Who to make a bot admin")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_owner()
    async def addadmin(self, interaction: discord.Interaction, user: discord.User):
        await self.bot.add_to("bot_admins", interaction.guild_id, user.id)
        await interaction.response.send_message(f"✅ {user.mention} is now a bot admin in this server.", ephemeral=True)
        await log_mod_action(interaction, "👑 Bot Admin Added", User=user_label(user))

    @app_commands.command(name="removeadmin", description="Takes away someone's access to the bot's staff commands.")
    @app_commands.describe(user="Which bot admin to remove")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_owner()
    async def removeadmin(self, interaction: discord.Interaction, user: discord.User):
        if not await self.bot.remove_from("bot_admins", interaction.guild_id, user.id):
            await interaction.response.send_message(f"❌ {user.mention} isn't a bot admin in this server.", ephemeral=True)
            return
        await interaction.response.send_message(f"🗑️ {user.mention} is no longer a bot admin in this server.", ephemeral=True)
        await log_mod_action(interaction, "👑 Bot Admin Removed", User=user_label(user))

async def setup(bot):
    await bot.add_cog(AdminCog(bot))
