import discord
from discord import app_commands
from discord.ext import commands
from cogs import pet_adventure as rules
from cogs.live import ShowButton
from cogs.utils import SafeView, shown_name

NO_PINGS = discord.AllowedMentions.none()
MEDALS = ("🥇", "🥈", "🥉")
SHOWN = 10
# board -> (emoji, title)
BOARDS = {"rank": ("⚔️", "Highest rank"), "pets": ("🐾", "Most pets"), "coins": ("🪙", "Most coins"), "guilds": ("🤝", "Strongest guilds")}

def score_of(board: str, state: dict, coins: int) -> tuple[tuple, str]:
    """(what to sort by, how it is shown)"""
    if board == "rank":
        strength = rules.strength(state)
        return (state["rank"], strength), f"{rules.RANKS[state['rank']]} · {strength:,} strength"
    if board == "pets":
        return (len(state["pets"]),), f"{len(state['pets'])} {'pet' if len(state['pets']) == 1 else 'pets'}"
    return (coins,), f"{coins:,} 🪙"

class LeaderboardView(SafeView):
    def __init__(self, cog: "LeaderboardCog", board: str, here: bool, can_be_here: bool, private: bool = True):
        super().__init__(timeout=900)
        self.cog, self.board, self.here, self.can_be_here, self.private = cog, board, here, can_be_here, private
        self.menu = discord.ui.Select(options=[discord.SelectOption(label=title, value=key, emoji=emoji, default=key == board) for key, (emoji, title) in BOARDS.items()])
        self.menu.callback = self.pick
        self.add_item(self.menu)
        if can_be_here and board != "guilds":
            button = discord.ui.Button(label="Show every server" if here else "Show only this server", emoji="🌍" if here else "🏠")
            button.callback = self.switch
            self.add_item(button)
        if private:
            self.add_item(ShowButton(self.for_everyone))

    async def for_everyone(self, interaction: discord.Interaction) -> dict:
        return {"embed": await self.cog.embed(interaction, self.board, self.here), "view": LeaderboardView(self.cog, self.board, self.here, self.can_be_here, private=False)}

    async def pick(self, interaction: discord.Interaction):
        await interaction.response.defer()
        await self.show(interaction, self.menu.values[0], self.here)

    async def switch(self, interaction: discord.Interaction):
        await interaction.response.defer()
        await self.show(interaction, self.board, not self.here)

    async def show(self, interaction: discord.Interaction, board: str, here: bool):
        await interaction.edit_original_response(embed=await self.cog.embed(interaction, board, here), view=LeaderboardView(self.cog, board, here, self.can_be_here, self.private), allowed_mentions=NO_PINGS)

class LeaderboardCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def server(self, interaction: discord.Interaction) -> discord.Guild | None:
        return self.bot.get_guild(interaction.guild_id) if interaction.guild_id else None

    async def embed(self, interaction: discord.Interaction, board: str, here: bool) -> discord.Embed:
        db, server = self.bot.db, self.server(interaction)
        states = await db.async_get_all_pets()
        emoji, title = BOARDS[board]
        if board == "guilds":
            entries = []
            for guild in await db.async_get_pet_guilds():
                strength = sum(rules.strength(states[user_id]) for user_id in guild["members"] if user_id in states)
                count = len(guild["members"])
                entries.append(((strength,), interaction.user.id in guild["members"], f"**{discord.utils.escape_markdown(guild['name'])}** · {strength:,} strength · {count} {'person' if count == 1 else 'people'}"))
        else:
            coins = await db.async_get_all_coins()
            entries = [
                (score, user_id == interaction.user.id, f"{shown_name(self.bot, user_id)} · {text}") for user_id, state in states.items()
                if not here or (server and server.get_member(user_id)) for score, text in [score_of(board, state, coins.get(user_id, 0))]
            ]
        entries.sort(key=lambda entry: entry[0], reverse=True)
        lines = [f"{MEDALS[place] if place < 3 else f'`{place + 1}.`'} {text}" for place, (_, _, text) in enumerate(entries[:SHOWN])]
        lines += [f"\n`{place + 1}.` {text}" for place, (_, mine, text) in enumerate(entries) if mine and place >= SHOWN]
        where = f"in {server.name}" if here and server and board != "guilds" else "everywhere"
        return discord.Embed(title=f"{emoji} {title} {where}", color=discord.Color.gold(), description="\n".join(lines) or "Nobody yet. Will you be the first?")

    @app_commands.command(name="leaderboard", description="Shows who has the highest rank, the most pets or coins, and the strongest guilds.")
    @app_commands.describe(board="What to compare")
    @app_commands.choices(board=[app_commands.Choice(name=title, value=key) for key, (_, title) in BOARDS.items()])
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def leaderboard(self, interaction: discord.Interaction, board: str = "rank"):
        await interaction.response.defer(ephemeral=True)
        await interaction.followup.send(embed=await self.embed(interaction, board, False), view=LeaderboardView(self, board, False, self.server(interaction) is not None), ephemeral=True, allowed_mentions=NO_PINGS)

async def setup(bot):
    await bot.add_cog(LeaderboardCog(bot))
