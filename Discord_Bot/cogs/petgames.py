"""Fishing, the daily puzzle and the dungeon. The rules are in cogs/pet_play.py."""
import time
import discord
from discord import app_commands
from discord.ext import commands
from cogs import pet as pets
from cogs import pet_adventure as rules
from cogs import pet_play as play
from cogs import pet_rewards as rewards
from cogs.adventure import icon
from cogs.live import ActionError, ActionView, ShowButton, send_private
from cogs.pet_creatures import CREATURES
from cogs.utils import respond


class GameView(ActionView):
    """A private screen. Every button changes the pets of whoever clicked and then shows the screen again."""
    def __init__(self, cog: "PetGamesCog", state: dict):
        super().__init__(timeout=900)
        self.cog, self.state = cog, state
        self.add_item(ShowButton(self.for_everyone, row=1))

    async def for_everyone(self, interaction: discord.Interaction) -> dict:
        """Without the buttons, because they change the pets of whoever clicks."""
        return {"content": f"-# From {interaction.user.mention}", "embed": self.message()["embed"]}

    def button(self, label: str, emoji: str, style: discord.ButtonStyle, work, disabled: bool = False, row: int = 0):
        """work(state, wallet) returns what happened, or (what happened, something worth showing everyone)."""
        async def click(interaction: discord.Interaction):
            await interaction.response.defer()
            try:
                (note, state), news = await self.cog.change(interaction, lambda state, wallet: (work(state, wallet), state))
            except ActionError as e:
                note, news = str(e), ""
                state = await self.cog.bot.get_cog("AdventureCog").current(interaction.user.id)
            note, proud = note if isinstance(note, tuple) else (note, "")
            await interaction.edit_original_response(**type(self)(self.cog, state).message(note + news))
            if proud:
                await send_private(interaction, content=f"{interaction.user.mention} {proud}")
        item = discord.ui.Button(label=label, emoji=emoji, style=style, disabled=disabled, row=row)
        item.callback = click
        self.add_item(item)

# --- Fishing ---

class FishView(GameView):
    def __init__(self, cog, state: dict):
        super().__init__(cog, state)
        kept = play.fishing(state, int(state["at"]))
        if kept["line"]:
            self.button("Reel it in", "🎣", discord.ButtonStyle.success, self.reel)
            if kept["line"]["pull"] < play.MAX_PULL:
                self.button("Wait for something bigger", "⏳", discord.ButtonStyle.secondary, self.wait)
        else:
            self.button(f"Cast ({play.BAIT - kept['casts']} bait)", "🪱", discord.ButtonStyle.primary, self.cast, disabled=kept["casts"] >= play.BAIT)
            if kept["rod"] < len(play.ROD_PRICES):
                self.button(f"Better rod ({play.ROD_PRICES[kept['rod']]:,} 🪙)", "⬆️", discord.ButtonStyle.secondary, self.better_rod)

    def cast(self, state: dict, wallet: dict) -> str:
        play.cast(state, int(time.time()))
        return "🎣 Splash! Something is pulling on your line..."

    def wait(self, state: dict, wallet: dict) -> str:
        if not play.wait_longer(state, int(time.time())):
            return "💨 It got away, with your bait."
        return ("🎣 It pulls harder...", "🎣 It's strong! Your rod bends.", "🎣 It's a monster! Reel it in!")[state["fishing"]["line"]["pull"] - 1]

    def reel(self, state: dict, wallet: dict) -> str | tuple[str, str]:
        key, length, coins, new, done = play.reel_in(state, wallet, int(time.time()))
        fish = play.FISH[key]
        text = f"{rules.RARITY[fish.rarity][3]} You caught a **{fish.name}**, {length} cm long! +{coins:,} 🪙{' · 🆕 New!' if new else ''}"
        if done:
            text += f"\n🏅 That was the last fish of **{rules.WORLDS[fish.world - 1].name}**. You get a {rewards.name_of('golden')}!"
        return (text, f"caught a legendary **{fish.name}**, {length} cm long! 🎣") if fish.rarity == "legendary" else text

    def better_rod(self, state: dict, wallet: dict) -> str:
        kept = play.fishing(state, int(time.time()))
        if kept["rod"] >= len(play.ROD_PRICES):
            raise ActionError("❌ This is the best rod there is.")
        pets.spend(wallet, play.ROD_PRICES[kept["rod"]])
        kept["rod"] += 1
        return f"⬆️ Your rod is level **{kept['rod']}** now. Fish get away less often."

    def message(self, note: str = "") -> dict:
        kept, here = self.state["fishing"], self.state["trip"]["world"]
        lines = []
        for key, fish in play.FISH.items():
            if fish.world == here:
                caught = kept["caught"].get(key)
                lines.append(f"{rules.RARITY[fish.rarity][3]} " + (f"**{fish.name}** · {caught[0]} caught, longest {caught[1]} cm" if caught else "❔ *Not caught yet*"))
        embed = discord.Embed(title=f"🎣 Fishing in {rules.WORLDS[here - 1].name}", color=discord.Color.blue(), description=note or "Cast your line. Waiting makes rare fish more likely, but it can get away.")
        embed.add_field(name="Lives here", value="\n".join(lines), inline=False)
        if kept["line"]:
            embed.add_field(name="On your line", value=f"If you wait, there's a **{play.escape_chance(self.state):.0%}** chance that it gets away.", inline=False)
        embed.set_footer(text=f"{len(kept['caught'])} of {len(play.FISH)} kinds caught · rod level {kept['rod']} · Your team's world decides what you can catch")
        return {"embed": embed, "view": self}

# --- The dungeon ---

class DungeonView(GameView):
    def __init__(self, cog, state: dict):
        super().__init__(cog, state)
        kept = play.dungeon(state, int(state["at"]))
        if run := kept["run"]:
            boss = run["floor"] % play.BOSS_FLOORS == 0
            self.button("Fight the boss" if boss else "Fight", "⚔️", discord.ButtonStyle.danger, self.through("fight"))
            if not boss:
                self.button("Take the mystery door", "🚪", discord.ButtonStyle.primary, self.through("mystery"))
            self.button(f"Leave with {run['coins']} coins", "🏃", discord.ButtonStyle.secondary, self.through("leave"))
        else:
            left = play.DUNGEON_RUNS - kept["runs"]
            self.button(f"Go in ({left} left today)", "🏰", discord.ButtonStyle.success, self.enter, disabled=left <= 0)

    def through(self, door: str):
        def work(state: dict, wallet: dict) -> str | tuple[str, str]:
            before = state["dungeon"].get("best", 0)
            told, best = play.step(state, wallet, door, int(time.time())), state["dungeon"]["best"]
            return (told, f"beat floor **{best}** of the dungeon! 🏰") if best > before and best % (2 * play.BOSS_FLOORS) == 0 else told
        return work

    def enter(self, state: dict, wallet: dict) -> str:
        play.enter(state, int(time.time()))
        floor = state["dungeon"]["run"]["floor"]
        return "🏰 The gate falls shut behind your team." + (f" You take the stairs to floor {floor}." if floor > 1 else "")

    def message(self, note: str = "") -> dict:
        from cogs.polls import draw_bar  # See build_card() in cogs/pet.py
        kept = self.state["dungeon"]
        embed = discord.Embed(title="🏰 The dungeon", color=discord.Color.dark_purple(), description=note or "Every floor is harder than the one before. Leave in time: if your team is beaten, you only keep half of the coins.")
        if run := kept["run"]:
            who = play.guard(run["floor"], kept["day"])
            hard = play.floor_strength(run["floor"]) / max(1, rules.strength(self.state))
            looks = "easy" if hard < 0.3 else "fair" if hard < 1 else "hard" if hard < 2.5 else "deadly"
            embed.title += f" · floor {run['floor']}"
            embed.add_field(name=f"❤️ {run['health']} health", value=f"{draw_bar(run['health'] / 100, 3)}\n🪙 {run['coins']} coins so far", inline=False)
            embed.add_field(name="👹 Boss" if run["floor"] % play.BOSS_FLOORS == 0 else "In front of you", value=f"{icon(who)} **{CREATURES[who].name}** · looks **{looks}** for your team\n-# The mystery door can hide a fountain, a treasure or an ambush." if run["floor"] % play.BOSS_FLOORS else f"{icon(who)} **{CREATURES[who].name}** · looks **{looks}** for your team", inline=False)
        embed.set_footer(text=f"Your best: floor {kept['best']} · The first time past every {play.BOSS_FLOORS}th floor gives a crate")
        return {"embed": embed, "view": self}

# --- The puzzle ---

class PuzzleView(ActionView):
    def __init__(self, cog: "PetGamesCog", day: str):
        super().__init__(timeout=900)
        self.cog, self.day = cog, day
        for index, text in enumerate(play.puzzle(day)[1]):
            button = discord.ui.Button(label=text, style=discord.ButtonStyle.primary, row=index // 2)
            button.callback = lambda interaction, index=index: self.pick(interaction, index)
            self.add_item(button)

    async def pick(self, interaction: discord.Interaction, index: int):
        await interaction.response.defer()

        def work(state, wallet):
            return play.answer(state, wallet, self.day, index, int(time.time())), state["puzzle"]["streak"]
        ((right, answer, coins), streak), news = await self.cog.change(interaction, work)
        text = f"✅ Right, it's **{answer}**! +{coins} 🪙{news}" if right else f"❌ Not this time. The answer was **{answer}**.{news}"
        await interaction.edit_original_response(content=f"{text}\nThe next puzzle comes <t:{rewards.next_day(int(time.time()))}:R>.", embed=None, view=None)
        if right:
            await send_private(interaction, content=f"🧩 {interaction.user.mention} solved today's `/puzzle`!" + (f" That's {streak} days in a row. 🔥" if streak > 1 else ""))

class PetGamesCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id in self.bot.pet_owners:
            return True
        await respond(interaction, pets.NO_PET)
        return False

    async def change(self, interaction: discord.Interaction, work) -> tuple:
        return await self.bot.get_cog("AdventureCog").change(interaction, work)

    async def open(self, interaction: discord.Interaction, view: type[GameView]):
        await interaction.response.defer(ephemeral=True)
        await interaction.followup.send(**view(self, await self.bot.get_cog("AdventureCog").current(interaction.user.id)).message(), ephemeral=True)

    @app_commands.command(name="fish", description=f"Catch {len(play.FISH)} kinds of fish, four in each world. You get {play.BAIT} bait a day.")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def fish(self, interaction: discord.Interaction):
        await self.open(interaction, FishView)

    @app_commands.command(name="dungeon", description="Climb as high as your team can, and leave before it's too late.")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def dungeon(self, interaction: discord.Interaction):
        await self.open(interaction, DungeonView)

    @app_commands.command(name="puzzle", description="One question a day, the same for everybody. A right answer gives coins.")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def puzzle(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        now, state = int(time.time()), await self.bot.get_cog("AdventureCog").current(interaction.user.id)
        if play.answered(state, now):
            raise ActionError(f"🧩 You already answered today. The next puzzle comes <t:{rewards.next_day(now)}:R>.")
        day = rewards.today(now)
        embed = discord.Embed(title="🧩 Today's puzzle", description=f"{play.puzzle(day)[0]}\n\n-# You have one try. Days in a row give more coins.", color=discord.Color.blurple())
        await interaction.followup.send(embed=embed, view=PuzzleView(self, day), ephemeral=True)

async def setup(bot):
    await bot.add_cog(PetGamesCog(bot))
