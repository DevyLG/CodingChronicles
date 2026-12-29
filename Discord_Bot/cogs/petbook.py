import asyncio
import io
import time
import discord
from discord import app_commands
from discord.ext import commands
from cogs import pet as pets
from cogs import pet_adventure as rules
from cogs import pet_play as play
from cogs.adventure import icon, level_text, stars
from cogs.live import ActionError, ActionView, ShowButton, send_private
from cogs.pet_art import book_page, pet_picture
from cogs.pet_creatures import CREATURES, SETS, WORLDS as GROUPS

NO_PINGS = discord.AllowedMentions.none()

# --- The guide for new players: (title, text) ---

GUIDE = (
    ("🐾 Your pet", "Take care of your main pet with `/pet`: feed it, play with it and wash it. A **happy** pet makes your team 25% faster, and you earn 25% more coins.\n\nYou also get coins from `/daily`, chatting and voice chat."),
    ("🧭 Adventures", "Open `/adventure`. Your team collects materials and eggs in a world, **also while you're away**.\n\n1. Press **Unload** when the backpack fills up.\n2. Press **Hatch** when you have eggs.\n3. Press **Explore** every 5 minutes for something extra."),
    ("⬆️ Getting stronger", "Press **Pets** in `/adventure` to pick your team and level it up. Pets grow up on the way to level 100, and look better every time.\n\nEach pet needs the materials of its **home world**. A stronger team opens the next world."),
    ("🧬 Stars and shinies", "When a pet hatches again, you get an **extra one**. Fuse it for a star, up to 5, or trade it with a friend using `/trade`.\n\nOne in 100 eggs is **shiny** 💫. See who you're missing in `/collection`."),
    ("⭐ Starting over", "When your team is strong enough and you found enough pets, you can **rank up**. You start over, but you keep your pets and everything is faster from then on.\n\nThe highest rank is Sequence 0."),
    ("🎉 With friends", "Start a team with `/guild create` and do the `/guild quests`. Fight the weekend `/boss`, a friend with `/battle`, or go on a `/coop` trip.\n\nMore to do: `/fish`, `/puzzle` and `/dungeon`. Only you can see your own screens. Press **Show everyone** 👀 to show one off, like your `/profile`."),
)

class GuideView(ActionView):
    def __init__(self, page: int = 0):
        super().__init__(timeout=900)
        self.page = page
        self.back.disabled, self.next.disabled = page == 0, page == len(GUIDE) - 1

    def message(self) -> dict:
        title, text = GUIDE[self.page]
        return {"embed": discord.Embed(title=title, description=text, color=discord.Color.teal()).set_footer(text=f"Page {self.page + 1} of {len(GUIDE)} · /petguide shows this again"), "view": self}

    @discord.ui.button(label="Back", emoji="◀️")
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(**GuideView(self.page - 1).message())

    @discord.ui.button(label="Next", emoji="▶️", style=discord.ButtonStyle.primary)
    async def next(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(**GuideView(self.page + 1).message())

# --- The collection book ---

class BookView(ActionView):
    def __init__(self, cog: "PetBookCog", owner: discord.abc.User, state: dict, world: int, private: bool = True):
        super().__init__(timeout=900)
        self.cog, self.owner, self.state, self.world, self.private = cog, owner, state, world, private
        self.menu = discord.ui.Select(options=[
            discord.SelectOption(label=place.name, value=str(number), emoji=place.emoji, default=number == world, description=f"{sum(key in state['pets'] for key in keys)} of {len(keys)} found")
            for number, place in enumerate(rules.WORLDS, 1) for keys in [self.keys(number)]
        ])
        self.menu.callback = self.pick
        self.add_item(self.menu)
        if private:
            self.add_item(ShowButton(self.for_everyone))

    @staticmethod
    def keys(world: int) -> list[str]:
        return [key for group in GROUPS for key in SETS[group, world]]

    async def message(self) -> dict:
        have, place = self.state["pets"], rules.WORLDS[self.world - 1]
        picture = await asyncio.to_thread(book_page, tuple((key, have[key][2] if key in have else None) for key in self.keys(self.world)))
        embed = discord.Embed(title=f"📖 {self.owner.display_name}'s collection · {place.emoji} {place.name}", color=discord.Color.teal())
        for group, (emoji, name) in GROUPS.items():
            missing = [f"{rules.RARITY[CREATURES[key].rarity][3]} {CREATURES[key].name}" for key in SETS[group, self.world] if key not in have]
            embed.add_field(name=f"{emoji} {name} · {len(SETS[group, self.world]) - len(missing)} of {len(SETS[group, self.world])}", value="Missing: " + ", ".join(missing) if missing else "✅ All found!", inline=False)
        embed.set_image(url="attachment://book.png")
        embed.set_footer(text=f"{len(have)} of {len(CREATURES)} pets · {sum(rules.is_shiny(self.state, key) for key in have)} shiny · {sum(self.state['copies'].values())} extra to fuse or trade")
        return {"embed": embed, "view": self, "file": discord.File(io.BytesIO(picture), "book.png")}

    async def for_everyone(self, interaction: discord.Interaction) -> dict:
        return await BookView(self.cog, self.owner, self.state, self.world, private=False).message()

    async def pick(self, interaction: discord.Interaction):
        await interaction.response.defer()
        message = await BookView(self.cog, self.owner, await self.cog.look(self.owner), int(self.menu.values[0]), self.private).message()
        await interaction.edit_original_response(attachments=[message.pop("file")], **message)

class PetBookCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def look(self, owner: discord.abc.User) -> dict:
        """Someone's pets as they are now, without saving anything."""
        state = await self.bot.db.async_get_pet(owner.id)
        if not state:
            raise ActionError(f"🥚 {owner.mention} doesn't have a pet yet.")
        pets.catch_up(state, int(time.time()))
        return state

    async def open_guide(self, interaction: discord.Interaction):
        send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        await send(**GuideView().message(), ephemeral=True)

    @app_commands.command(name="petguide", description="Explains the pet game in six short pages.")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def petguide(self, interaction: discord.Interaction):
        await self.open_guide(interaction)

    @app_commands.command(name="collection", description="A book of all the pets you found, and the ones you're still missing.")
    @app_commands.describe(member="Whose book to look at")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def collection(self, interaction: discord.Interaction, member: discord.User = None):
        await interaction.response.defer(ephemeral=True)
        owner = member or interaction.user
        state = await self.look(owner)
        await interaction.followup.send(**await BookView(self, owner, state, state["trip"]["world"]).message(), ephemeral=True, allowed_mentions=NO_PINGS)

    @app_commands.command(name="profile", description="A card with someone's best pets, badges and records.")
    @app_commands.describe(member="Whose card to look at")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def profile(self, interaction: discord.Interaction, member: discord.User = None):
        await interaction.response.defer(ephemeral=True)
        owner = member or interaction.user
        state = await self.look(owner)
        coins = (await self.bot.db.async_get_wallet(owner.id))["coins"]
        guild = await self.bot.db.async_get_pet_guild(user_id=owner.id)
        have, main = play.stats(state), state["species"]
        embed = discord.Embed(title=f"{owner.display_name} · {rules.RANKS[state['rank']]}", color=discord.Color.gold())
        embed.set_author(name="🐾 Pet profile")
        embed.add_field(name="⚔️ Strength", value=f"{rules.strength(state):,}")
        embed.add_field(name="🐾 Pets", value=f"{have['pets']} of {len(CREATURES)}")
        embed.add_field(name="🪙 Coins", value=f"{coins:,}")
        best = sorted(state["pets"], key=lambda key: -rules.fight(state, key))[:3]
        embed.add_field(name="Best pets", inline=False, value="\n".join(f"{icon(key)} **{CREATURES[key].name}** · {level_text(state, key)} {stars(state, key)}" for key in best))
        embed.add_field(name="Records", inline=False, value=(
            f"⚔️ {have['won']} battles won, {state['battles'].get('lost', 0)} lost · 🏰 Dungeon floor {have['floor']}\n"
            f"🎣 {have['fish']} of {len(play.FISH)} fish · 🧩 {have['right']} puzzles · 💫 {have['shiny']} shiny"
        ))
        earned = play.badges(state)
        embed.add_field(name=f"Badges · {len(earned)} of {len(play.BADGES)}", inline=False, value=" · ".join(f"{emoji} {name}" for emoji, name in earned) or "None yet. Find 10 pets for the first one.")
        if guild:
            embed.set_footer(text=f"🤝 {guild['name']} · level {play.guild_level(guild['xp'])}")
        picture = await asyncio.to_thread(pet_picture, main, state["pets"][main][2], rules.stage(state, main), pets.mood(state), state["hat"], state["scene"])
        embed.set_image(url="attachment://pet.gif")
        await send_private(interaction, embed=embed, file=discord.File(io.BytesIO(picture), "pet.gif"))

async def setup(bot):
    await bot.add_cog(PetBookCog(bot))
