import discord
from discord import app_commands
from discord.ext import commands
from cogs.logs import log_mod_action
from cogs.utils import SafeModal, check_is_allowed, parse_color

class AnnouncementModal(SafeModal, title="Create Announcement"):
    announce_title = discord.ui.TextInput(label="Title", placeholder="e.g. Server Maintenance", max_length=256)
    announce_body = discord.ui.TextInput(
        label="Message", style=discord.TextStyle.long, placeholder="Type your announcement here...", max_length=3500
    )
    embed_color = discord.ui.TextInput(
        label="Color (optional)", placeholder="e.g. #ff0000 or red (blue if left empty)", required=False, max_length=10
    )
    footer_text = discord.ui.TextInput(label="Footer (optional)", placeholder="e.g. Sent by Server Staff", required=False, max_length=1000)
    image_url = discord.ui.TextInput(label="Image or GIF link (optional)", placeholder="https://...", required=False, max_length=1024)

    def __init__(self, channel: discord.TextChannel, ping: str | None):
        super().__init__()
        self.channel = channel
        self.ping = ping

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        embed = discord.Embed(
            title=self.announce_title.value,
            description=self.announce_body.value,
            color=parse_color(self.embed_color.value, discord.Color.blue())
        )
        if footer := self.footer_text.value.strip():
            embed.set_footer(text=footer)
        url = self.image_url.value.strip()
        if url.startswith(("http://", "https://")):
            embed.set_image(url=url)

        try:
            message = await self.channel.send(
                content=f"@{self.ping}" if self.ping else None, embed=embed, allowed_mentions=discord.AllowedMentions(everyone=True)
            )
        except discord.HTTPException as e:
            # Give the text back, so a long announcement is never lost to a permission problem.
            # Without the image, because a broken link would make Discord refuse this message too
            embed.set_image(url=None)
            await interaction.followup.send(f"❌ I couldn't post in {self.channel.mention}: {e}\nHere is your announcement, so you can copy it:", embed=embed, ephemeral=True)
            return
        await interaction.followup.send(f"✅ Announcement posted: {message.jump_url}", ephemeral=True)
        await log_mod_action(interaction, "📢 Announcement Posted", Channel=self.channel.mention, Title=self.announce_title.value)

class AnnouncementsCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="announce", description="Opens a form to write and post an announcement.")
    @app_commands.describe(channel="Where to post the announcement", ping="Who to ping with it")
    @app_commands.choices(ping=[
        app_commands.Choice(name="Nobody", value="none"),
        app_commands.Choice(name="@everyone", value="everyone"),
        app_commands.Choice(name="@here", value="here")
    ])
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def announce(self, interaction: discord.Interaction, channel: discord.TextChannel, ping: str = "none"):
        await interaction.response.send_modal(AnnouncementModal(channel, None if ping == "none" else ping))

async def setup(bot):
    await bot.add_cog(AnnouncementsCog(bot))
