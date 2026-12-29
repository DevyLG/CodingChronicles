import asyncio
import io
import logging
import random
import time
import weakref
import discord
from discord import app_commands
from discord.ext import commands
from cogs import pet_den
from cogs.live import ActionError
from cogs.pet_art import pet_picture
from cogs.pet_creatures import CREATURES, EGGS
from cogs.utils import SafeModal, clean_name, explain_error, respond

log = logging.getLogger("bot.pet")

NAME_LENGTH = 24
NO_PINGS = discord.AllowedMentions.none()
NO_PET = "🥚 This server has no pet yet. The server owner or a bot admin can hatch one with `/pet`."

# --- Rules ---
# A pet is a dict that is saved as JSON:
# name, species, color, born (Unix time), xp, needs: {need: 0 to 100}, at (Unix time the needs were last counted),
# hat (or None), scene, owned: [hats and scenes that were bought], played: {user ID: when they last played},
# helpers: {user ID: XP they gave it}, species: a key of CREATURES, forms: {species: color} of every kind it can turn into,
# den: the idle game (cogs/pet_den.py). The user IDs are text, because JSON has no number keys.

# need -> (emoji, hours from full to empty, color of its bar)
NEEDS = {"food": ("🍖", 48, 3), "fun": ("🎾", 72, 1), "clean": ("🫧", 96, 0)}
# XP needed for each stage
STAGES = (("Baby", 0), ("Kid", 150), ("Teen", 600), ("Adult", 1500), ("Legend", 4000))
FULL = 95           # A need this high can't be helped any further
HAPPY, SAD = 70, 35 # Average of the needs
HAPPY_BONUS = 1.25  # Everyone earns this much more while the pet is happy

# action -> (need, points, price, what happened)
CARE = {
    "feed": ("food", 25, 15, "gave {name} a snack"),
    "play": ("fun", 20, 0, "played with {name}"),
    "wash": ("clean", 40, 10, "gave {name} a bath"),
}
PLAY_WAIT = 2 * 3600
FINDS = (5, 15)  # Coins someone finds while playing

def new_pet(name: str, now: int, species: str = None) -> dict:
    """A surprise if no species is given."""
    species = species or random.choice(EGGS)
    color = random.choice(CREATURES[species].colors)
    return {
        "name": name, "species": species, "color": color, "forms": {species: color}, "den": pet_den.new_den(), "born": now, "xp": 0,
        "needs": {need: 60 for need in NEEDS}, "at": now, "hat": None, "scene": "meadow", "owned": ["meadow"], "played": {}, "helpers": {}
    }

def catch_up(pet: dict, now: int):
    """Counts the time that passed: the needs go down and the den gathers essence.

    A pet gets sad, but it never dies or runs away.
    """
    left = max(0, now - pet["at"])
    while left > 0:
        # Hour by hour, because the den slows down as the pet gets less happy. A sad pet stays sad
        step = left if mood(pet) == "sad" else min(left, 3600)
        pet_den.gain(pet["den"], pet_den.speed(pet["den"], mood(pet)) * step)
        for need, (_, lasts, _) in NEEDS.items():
            pet["needs"][need] = max(0, pet["needs"][need] - step / 3600 * 100 / lasts)
        left -= step
    pet["at"] = max(now, pet["at"])

def mood(pet: dict) -> str:
    average = sum(pet["needs"].values()) / len(NEEDS)
    if average < SAD or min(pet["needs"].values()) < 10:
        return "sad"
    return "happy" if average >= HAPPY else "okay"

def stage(pet: dict) -> int:
    return max(index for index, (_, xp) in enumerate(STAGES) if pet["xp"] >= xp)

def with_bonus(pet: dict, coins: int) -> int:
    """What someone earns, counting how the pet feels and the den's rank. Call catch_up() first."""
    return round(coins * (HAPPY_BONUS if mood(pet) == "happy" else 1) * (1 + pet_den.RANK_COINS * pet["den"]["rank"]))

def unlock(pet: dict, species: str) -> bool:
    """Lets the pet turn into another kind. Returns whether that is new."""
    if species in pet["forms"]:
        return False
    pet["forms"][species] = random.choice(CREATURES[species].colors)
    return True

def change_form(pet: dict, species: str):
    if species not in pet["forms"]:
        raise ActionError("❌ That creature has to be found in the den first.")
    pet["species"], pet["color"] = species, pet["forms"][species]

def spend(wallet: dict, price: int):
    if wallet["coins"] < price:
        raise ActionError(f"❌ That costs {price:,} 🪙 and you have {wallet['coins']:,}. You get coins from `/daily`, chatting, voice chat and playing with the pet.")
    wallet["coins"] -= price

def raise_need(pet: dict, need: str, points: float) -> float:
    """Returns how much it really went up."""
    before = pet["needs"][need]
    pet["needs"][need] = min(100, before + points)
    return pet["needs"][need] - before

def add_xp(pet: dict, user_id: int, xp: float) -> str | None:
    """Thanks the helper too. Returns the name of the new stage if it grew."""
    before = stage(pet)
    pet["xp"] += round(xp)
    pet["helpers"][str(user_id)] = pet["helpers"].get(str(user_id), 0) + round(xp)
    return STAGES[stage(pet)][0] if stage(pet) > before else None

def care(pet: dict, wallet: dict, user_id: int, action: str, now: int) -> tuple[str, str | None]:
    """Feeds, plays with or washes the pet. Returns (what happened, the new stage if it grew)."""
    need, points, price, story = CARE[action]
    catch_up(pet, now)
    if action == "play":
        pet["played"] = {who: when for who, when in pet["played"].items() if now - when < PLAY_WAIT}
        if last := pet["played"].get(str(user_id)):
            raise ActionError(f"⏳ {pet['name']} needs a break from you. Play again <t:{last + PLAY_WAIT}:R>.")
    if pet["needs"][need] >= FULL and action != "play":
        raise ActionError(f"❌ {pet['name']} {'is full' if action == 'feed' else 'is already squeaky clean'}. Try again later.")
    spend(wallet, price)
    grew = add_xp(pet, user_id, raise_need(pet, need, points))
    told = f"You {story.format(name='**' + pet['name'] + '**')}"
    if action == "play":
        pet["played"][str(user_id)] = now
        found = with_bonus(pet, random.randint(*FINDS))
        wallet["coins"] += found
        return f"🎾 {told}, and it dug up {found} 🪙 for you!", grew
    return f"{NEEDS[need][0]} {told} for {price} 🪙. You have {wallet['coins']:,} left.", grew

# --- The card ---

def build_card(pet: dict) -> discord.ui.LayoutView:
    """The pet's message, except for its picture. Call catch_up() first."""
    # Imported here because polls loads after this file, and only its final copy knows the bar images
    from cogs.polls import draw_bar
    ui, feeling, index = discord.ui, mood(pet), stage(pet)
    look = {"happy": discord.Color.green(), "okay": discord.Color.gold(), "sad": discord.Color.red()}[feeling]
    card = ui.Container(accent_color=look)
    card.add_item(ui.TextDisplay(f"## {pet['name']}\n-# {STAGES[index][0]} · {CREATURES[pet['species']].name} · hatched <t:{pet['born']}:R>"))
    card.add_item(ui.MediaGallery(discord.MediaGalleryItem("attachment://pet.gif", description=f"{pet['name']} the {CREATURES[pet['species']].name}, feeling {feeling}")))

    lines = [f"{emoji} **{need.title()}** · {pet['needs'][need]:.0f}%\n{draw_bar(pet['needs'][need] / 100, color)}" for need, (emoji, _, color) in NEEDS.items()]
    if index + 1 < len(STAGES):
        name, goal = STAGES[index + 1]
        start = STAGES[index][1]
        lines.append(f"⭐ **{pet['xp']:,} / {goal:,} XP** until {name}\n{draw_bar((pet['xp'] - start) / (goal - start), 4)}")
    else:
        lines.append(f"⭐ **{pet['xp']:,} XP** · fully grown")
    card.add_item(ui.TextDisplay("\n".join(lines)))
    card.add_item(ui.Separator())

    notes = {
        "happy": f"💛 Happy! Everyone earns {HAPPY_BONUS - 1:.0%} more coins.",
        "okay": "🙂 Doing okay. When it's happy, everyone earns more coins.",
        "sad": "💧 Sad. It needs some care.",
    }[feeling]
    if pet["helpers"]:
        best = max(pet["helpers"], key=pet["helpers"].get)
        notes += f"\n-# Best friend: <@{best}> · seen <t:{pet['at']}:R>"
    card.add_item(ui.TextDisplay(notes))

    row = ui.ActionRow()
    more = ui.ActionRow()
    for action, emoji in (("feed", "🍖"), ("play", "🎾"), ("wash", "🫧"), ("den", "🔮"), ("shop", "🛍️"), ("look", "🔄")):
        price = CARE[action][2] if action in CARE else 0
        label = {"look": "Refresh"}.get(action, action.title()) + (f" ({price})" if price else "")
        style = discord.ButtonStyle.primary if action in CARE else discord.ButtonStyle.secondary
        (row if action in CARE else more).add_item(PetButton(action, label=label, emoji=emoji, style=style))
    card.add_item(row)
    card.add_item(more)
    view = ui.LayoutView(timeout=None)
    view.add_item(card)
    return view

async def draw(pet: dict) -> tuple[discord.ui.LayoutView, discord.File]:
    picture = await asyncio.to_thread(pet_picture, pet["species"], pet["color"], stage(pet), mood(pet), pet["hat"], pet["scene"])
    return build_card(pet), discord.File(io.BytesIO(picture), "pet.gif")

class PetButton(discord.ui.DynamicItem[discord.ui.Button], template=r"serverpet:(?P<action>[a-z]+)"):
    """Belongs to the server it is pressed in, so it keeps working on old cards and after a restart."""

    def __init__(self, action: str, *, label: str = None, emoji=None, style=discord.ButtonStyle.secondary):
        super().__init__(discord.ui.Button(label=label or action.title(), emoji=emoji, style=style, custom_id=f"serverpet:{action}"))
        self.action = action

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["action"])

    async def callback(self, interaction: discord.Interaction):
        try:
            await interaction.client.get_cog("PetCog").press(interaction, self.action)
        except ActionError as e:
            await respond(interaction, str(e))
        except Exception as e:
            log.error("Error with pet action %s", self.action, exc_info=e)
            await respond(interaction, explain_error(e))

class HatchModal(SafeModal, title="🥚 The egg is hatching!"):
    def __init__(self, cog: "PetCog"):
        super().__init__()
        self.cog = cog
        self.pet_name = discord.ui.TextInput(max_length=NAME_LENGTH, placeholder="Biscuit")
        self.species = discord.ui.Select(options=[
            discord.SelectOption(label="Surprise us", value="surprise", emoji="🎲", default=True),
            *(discord.SelectOption(label=CREATURES[species].name, value=species) for species in EGGS)
        ])
        self.add_item(discord.ui.Label(text="What's its name?", component=self.pet_name))
        self.add_item(discord.ui.Label(text="What's inside?", description="It can turn into 200 others once you find them in its den.", component=self.species))

    async def on_submit(self, interaction: discord.Interaction):
        await self.cog.hatch(interaction, self.pet_name.value, self.species.values[0] if self.species.values else "surprise")

def tidy_name(text: str) -> str:
    """Leaves out what Discord would turn into formatting or mentions."""
    return clean_name("".join(c for c in text if c not in "*_`~|<>#\\[]"), NAME_LENGTH)

class PetCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._locks: weakref.WeakValueDictionary[int, asyncio.Lock] = weakref.WeakValueDictionary()

    def lock(self, guild_id: int) -> asyncio.Lock:
        """One per server, so cards are redrawn in the order people clicked."""
        lock = self._locks.get(guild_id)
        if lock is None:
            lock = self._locks[guild_id] = asyncio.Lock()
        return lock

    async def press(self, interaction: discord.Interaction, action: str):
        if interaction.guild_id not in self.bot.pet_guilds:
            raise ActionError(NO_PET)
        if action == "shop":
            await self.bot.get_cog("EconomyCog").open_shop(interaction)
            return
        if action == "den":
            await self.bot.get_cog("DenCog").open_den(interaction)
            return
        await interaction.response.defer()
        told = grew = None
        async with self.lock(interaction.guild_id):
            now, user_id = int(time.time()), interaction.user.id
            if action in CARE:
                def work(pet, wallet):
                    return *care(pet, wallet, user_id, action, now), pet
                told, grew, pet = await self.bot.db.async_visit_pet(interaction.guild_id, user_id, work)
            else:
                pet = await self.bot.db.async_get_pet(interaction.guild_id)
                catch_up(pet, now)
            view, picture = await draw(pet)
            await interaction.edit_original_response(view=view, attachments=[picture], allowed_mentions=NO_PINGS)
        if told:
            await interaction.followup.send(told, ephemeral=True)
        if grew:
            await self.announce_growth(interaction, pet, grew)

    async def announce_growth(self, interaction: discord.Interaction, pet: dict, grew: str):
        await interaction.followup.send(f"🎉 Thanks to {interaction.user.mention}, **{pet['name']}** grew up! It's a **{grew}** now.", allowed_mentions=NO_PINGS)

    async def post(self, interaction: discord.Interaction, pet: dict):
        catch_up(pet, int(time.time()))
        view, picture = await draw(pet)
        await interaction.followup.send(view=view, file=picture, allowed_mentions=NO_PINGS)

    async def hatch(self, interaction: discord.Interaction, name: str, species: str = "surprise"):
        name = tidy_name(name)
        if not name:
            await interaction.response.send_message("❌ That name doesn't work. Use some letters or numbers.", ephemeral=True)
            return
        await interaction.response.defer()
        if not await self.bot.hatch_pet(interaction.guild_id, new_pet(name, int(time.time()), species if species in EGGS else None)):
            await interaction.followup.send("❌ Someone else just hatched the egg. Use `/pet` to see it.", ephemeral=True)
            return
        await self.post(interaction, await self.bot.db.async_get_pet(interaction.guild_id))

    @app_commands.command(name="pet", description="Shows the pet this server raises together. Staff hatch it the first time.")
    @app_commands.describe(rename="A new name for it (staff only)")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    async def pet(self, interaction: discord.Interaction, rename: app_commands.Range[str, 1, NAME_LENGTH] = None):
        staff = self.bot.is_allowed(interaction)
        if interaction.guild_id not in self.bot.pet_guilds:
            if staff:
                await interaction.response.send_modal(HatchModal(self))
            else:
                await interaction.response.send_message(NO_PET, ephemeral=True)
            return
        if rename and not (staff and tidy_name(rename)):
            await interaction.response.send_message("❌ That name doesn't work." if staff else "❌ Only the server owner and bot admins can rename it.", ephemeral=True)
            return
        await interaction.response.defer()
        if rename:
            def work(pet, wallet):
                pet["name"] = tidy_name(rename)
            await self.bot.db.async_visit_pet(interaction.guild_id, interaction.user.id, work)
        await self.post(interaction, await self.bot.db.async_get_pet(interaction.guild_id))

async def setup(bot):
    bot.add_dynamic_items(PetButton)
    await bot.add_cog(PetCog(bot))
