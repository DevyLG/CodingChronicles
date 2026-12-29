"""Coinflip and slots. They only take the bot's coins, which can't be bought or turned into money."""
import random
import time
import discord
from discord import app_commands
from discord.ext import commands
from cogs import pet as pets
from cogs.live import ActionError
from cogs.pet_rewards import next_day, today
from cogs.utils import respond

MAX_BET = 500
MAX_LOSS = 1000  # A day. Winning makes room again
# symbol -> how many times the bet three of them pay. Two of the same give the bet back.
# All of them are as likely, so on average people get 89% of what they bet
REELS = {"🍒": 10, "🍀": 12, "🔔": 14, "⭐": 16, "💎": 20, "👑": 30}
NO_PINGS = discord.AllowedMentions.none()

def play(state: dict, wallet: dict, bet: int, now: int, game) -> tuple[int, object]:
    """Runs game(bet), which returns (what is paid back, what to show). Returns (what is paid back, what to show)."""
    pets.catch_up(state, now)
    lost = state["bets"][1] if state["bets"][0] == today(now) else 0
    if lost + bet > MAX_LOSS:
        left = MAX_LOSS - lost
        room = f"You can still bet up to {left:,} 🪙." if left > 0 else f"Your luck starts fresh <t:{next_day(now)}:R>."
        raise ActionError(f"🛑 You can lose at most {MAX_LOSS:,} 🪙 a day here. {room}")
    pets.spend(wallet, bet)
    paid, shown = game(bet)
    wallet["coins"] += paid
    state["bets"] = [today(now), max(0, lost + bet - paid)]
    return paid, shown

def flip(side: str, bet: int) -> tuple[int, str]:
    landed = random.choice(("heads", "tails"))
    return bet * 2 * (landed == side), landed

def spin(bet: int) -> tuple[int, list[str]]:
    reels = random.choices(list(REELS), k=3)
    same = max(map(reels.count, reels))
    return bet * REELS[reels[0]] if same == 3 else bet if same == 2 else 0, reels

class LuckCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id in self.bot.pet_owners:
            return True
        await respond(interaction, pets.NO_PET)
        return False

    async def bet(self, interaction: discord.Interaction, bet: int, game, tell):
        """tell(what is paid back, what to show) gives the first line of the answer."""
        await interaction.response.defer()
        try:
            paid, shown, coins = await self.bot.db.async_visit_pet(
                interaction.user.id, lambda state, wallet: (*play(state, wallet, bet, int(time.time()), game), wallet["coins"])
            )
        except ActionError as e:
            await interaction.followup.send(str(e), ephemeral=True)
            return
        result = f"won **{paid - bet:,}** 🪙! 🎉" if paid > bet else f"got the {bet:,} 🪙 back." if paid else f"lost {bet:,} 🪙."
        await interaction.followup.send(f"{tell(shown)}\n{interaction.user.mention} {result} You have {coins:,} now.", allowed_mentions=NO_PINGS)

    @app_commands.command(name="coinflip", description="Bet some of the bot's coins on heads or tails. If you're right, you get double.")
    @app_commands.describe(bet="How many coins", side="What it lands on")
    @app_commands.choices(side=[app_commands.Choice(name=name.title(), value=name) for name in ("heads", "tails")])
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def coinflip(self, interaction: discord.Interaction, bet: app_commands.Range[int, 1, MAX_BET], side: str = "heads"):
        await self.bet(interaction, bet, lambda bet: flip(side, bet), lambda landed: f"🪙 It landed on **{landed}**.")

    @app_commands.command(name="slots", description="Bet some of the bot's coins on the slot machine. Three of a kind pays 10 to 30 times your bet.")
    @app_commands.describe(bet="How many coins")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def slots(self, interaction: discord.Interaction, bet: app_commands.Range[int, 1, MAX_BET]):
        await self.bet(interaction, bet, spin, lambda reels: f"🎰 {' '.join(reels)}")

async def setup(bot):
    await bot.add_cog(LuckCog(bot))
