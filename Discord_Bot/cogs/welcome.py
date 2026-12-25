import discord
from discord import app_commands
from discord.ext import commands
from cogs.utils import check_is_allowed, truncate, try_send

PLACEHOLDERS = "You can use {user}, {name}, {server} and {count}"

def format_message(template: str, member: discord.Member, mention: bool = True) -> str:
    values = {
        "{user}": member.mention if mention else member.display_name,
        "{name}": member.display_name,
        "{server}": member.guild.name,
        "{count}": str(member.guild.member_count or 0)
    }
    for placeholder, value in values.items():
        template = template.replace(placeholder, value)
    return truncate(template, 4000)

@app_commands.allowed_installs(guilds=True, users=False)
@app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
class WelcomeCog(commands.GroupCog, name="welcome", description="Greet new members and say goodbye."):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="setup", description="Posts a message when someone joins or leaves.")
    @app_commands.describe(
        channel="Where to post the messages",
        welcome_message=f"Message for new members. {PLACEHOLDERS}",
        goodbye_message=f"Message when someone leaves. {PLACEHOLDERS}"
    )
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def welcome_setup(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
        welcome_message: app_commands.Range[str, 1, 1000] = "Welcome to **{server}**, {user}! You are member **#{count}**.",
        goodbye_message: app_commands.Range[str, 1, 1000] = "Goodbye **{name}**, thanks for visiting **{server}**."
    ):
        await interaction.response.defer(ephemeral=True)
        await self.bot.db.async_set_welcome_settings(interaction.guild_id, channel.id, welcome_message, goodbye_message)
        self.bot.welcome_settings[interaction.guild_id] = {
            "channel_id": channel.id, "welcome_msg": welcome_message, "goodbye_msg": goodbye_message
        }
        preview = discord.Embed(title="Preview", color=discord.Color.green())
        preview.add_field(name="Someone joins", value=truncate(format_message(welcome_message, interaction.user), 1024), inline=False)
        preview.add_field(name="Someone leaves", value=truncate(format_message(goodbye_message, interaction.user, mention=False), 1024), inline=False)
        await interaction.followup.send(f"✅ Welcome and goodbye messages will be posted in {channel.mention}.", embed=preview, ephemeral=True)

    @app_commands.command(name="disable", description="Turns welcome and goodbye messages off.")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def welcome_disable(self, interaction: discord.Interaction):
        await self.bot.db.async_disable_welcome_settings(interaction.guild_id)
        self.bot.welcome_settings.pop(interaction.guild_id, None)
        await interaction.response.send_message("✅ Welcome and goodbye messages are off.", ephemeral=True)

    async def post(self, member: discord.Member, message_key: str, title: str, color: discord.Color, mention: bool):
        settings = self.bot.welcome_settings.get(member.guild.id)
        if member.bot or not settings or not settings[message_key]:
            return
        channel = member.guild.get_channel(settings["channel_id"])
        if not channel:
            return
        embed = discord.Embed(
            title=truncate(title, 256),
            description=format_message(settings[message_key], member, mention),
            color=color,
            timestamp=discord.utils.utcnow()
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        await try_send(
            channel,
            content=member.mention if mention else None,
            embed=embed,
            allowed_mentions=discord.AllowedMentions(users=[member], everyone=False, roles=False)
        )

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        await self.post(member, "welcome_msg", f"👋 Welcome to {member.guild.name}!", discord.Color.green(), mention=True)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        await self.post(member, "goodbye_msg", "👋 Member Left", discord.Color.orange(), mention=False)

async def setup(bot):
    await bot.add_cog(WelcomeCog(bot))
