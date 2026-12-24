import json
import discord
from discord import app_commands
from discord.ext import commands
from cogs.utils import SafeView, truncate

POLL_EMOJIS = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣"]

def build_poll_embed(question: str, options: list[str], counts: list[int]) -> discord.Embed:
    total = sum(counts)
    lines = []
    for emoji, option, count in zip(POLL_EMOJIS, options, counts):
        share = count / total if total else 0
        filled = round(share * 10)
        lines.append(f"{emoji} **{truncate(option, 300)}**\n`{'█' * filled}{'░' * (10 - filled)}` **{count}** ({share:.0%})")
    embed = discord.Embed(title=f"📊 {truncate(question, 250)}", description="\n\n".join(lines), color=discord.Color.blurple())
    embed.set_footer(text=f"{total} vote(s) • Click to vote, click again to take it back")
    return embed

class PollButton(discord.ui.Button):
    def __init__(self, message_id: int, option_index: int, question: str, options: list[str]):
        super().__init__(
            label=truncate(options[option_index], 75),
            style=discord.ButtonStyle.secondary,
            emoji=POLL_EMOJIS[option_index],
            custom_id=f"poll:{message_id}:{option_index}"
        )
        self.message_id = message_id
        self.option_index = option_index
        self.question = question
        self.options = options

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        voted, counts = await interaction.client.db.async_cast_poll_vote(self.message_id, interaction.user.id, self.option_index, len(self.options))
        try:
            await interaction.message.edit(embed=build_poll_embed(self.question, self.options, counts))
        except discord.HTTPException:
            pass  # The vote is saved and will show after the next one
        option = truncate(self.options[self.option_index], 300)
        await interaction.followup.send(f"✅ You voted for **{option}**." if voted else f"↩️ You took back your vote for **{option}**.", ephemeral=True)

class PollView(SafeView):
    def __init__(self, message_id: int, question: str, options: list[str]):
        super().__init__(timeout=None)
        for index in range(len(options)):
            self.add_item(PollButton(message_id, index, question, options))

class PollsCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="poll", description="Creates a poll with live results.")
    @app_commands.describe(question="What to ask", options="2 to 5 choices, separated by commas (or by | if a choice contains a comma)")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    async def poll(self, interaction: discord.Interaction, question: app_commands.Range[str, 1, 250], options: app_commands.Range[str, 1, 1000]):
        choices = [choice.strip() for choice in options.split("|" if "|" in options else ",") if choice.strip()]
        if not 2 <= len(choices) <= 5:
            await interaction.response.send_message("❌ Give 2 to 5 choices, separated by commas. For example: `Valorant, Siege, Minecraft`", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        message = await interaction.channel.send(embed=build_poll_embed(question, choices, [0] * len(choices)))
        await self.bot.db.async_create_poll(message.id, interaction.guild_id, interaction.channel_id, question, json.dumps(choices))
        self.bot.tracked_messages.add(message.id)
        # The buttons need the message's ID, so they are added after sending
        await message.edit(view=PollView(message.id, question, choices))
        await interaction.followup.send("✅ Poll created!", ephemeral=True)

async def setup(bot):
    await bot.add_cog(PollsCog(bot))
