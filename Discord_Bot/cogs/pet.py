import asyncio
import io
import logging
import random
import time
import weakref
import discord
from discord import app_commands
from discord.ext import commands
from cogs import pet_adventure, pet_rewards
from cogs.filter import find_blocked_words
from cogs.live import ActionError, is_private, send_private
from cogs.pet_art import pet_picture
from cogs.pet_creatures import CREATURES, EGGS
from cogs.utils import SafeModal, clean_name, explain_error, respond

log = logging.getLogger("bot.pet")

NAME_LENGTH = 24
NO_PINGS = discord.AllowedMentions.none()
NO_PET = "🥚 You don't have a pet yet. Hatch one with `/pet`!"
OLD_CARD = "🥚 This card is from an older version. Use `/pet` to hatch or see your pet, and `/adventure` for its team."

# --- Rules ---
# A pet is a dict that is saved as JSON:
# name, species (a key of CREATURES), born (Unix time), xp, needs: {need: 0 to 100}, at (Unix time the needs were last counted),
# hat (or None), scene, owned: [hats and scenes that were bought], played: {user ID: when they last played},
# helpers: {user ID: XP they gave it}, and everything about adventures (cogs/pet_adventure.py) and rewards (cogs/pet_rewards.py).
# The user IDs are text, because JSON has no number keys. All of this is about the main pet, which leads the team.

# need -> (emoji, hours from full to empty, color of its bar)
NEEDS = {"food": ("🍖", 48, 3), "fun": ("🎾", 72, 1), "clean": ("🫧", 96, 0)}
# XP from being taken care of -> how good friends it is with everyone. How grown up a pet is depends on its level: see STAGES in cogs/pet_adventure.py
FRIENDSHIP = (("New friend", 0), ("Friend", 150), ("Good friend", 600), ("Best friend", 1500), ("Soulmate", 4000))
FULL = 95           # A need this high can't be helped any further
HAPPY_BONUS = 1.25  # Its owner earns this much more while the pet is happy

# action -> (need, points, price, what happened)
CARE = {
    "feed": ("food", 25, 15, "gave {name} a snack"),
    "play": ("fun", 20, 0, "played with {name}"),
    "wash": ("clean", 40, 10, "gave {name} a bath"),
}
PLAY_WAIT = 2 * 3600
FINDS = (5, 15)  # Coins the owner finds while playing

def new_pet(name: str, now: int, species: str = None) -> dict:
    """A surprise if no species is given."""
    species = species or random.choices(EGGS, [pet_adventure.RARITY[CREATURES[key].rarity][0] for key in EGGS])[0]
    return pet_adventure.new_adventure(species) | {
        "name": name, "species": species, "born": now, "xp": 0,
        "needs": {need: 60 for need in NEEDS}, "at": now, "hat": None, "scene": "meadow", "owned": ["meadow"], "played": {}, "helpers": {}
    }

def catch_up(pet: dict, now: int):
    """Counts the time that passed: the needs go down and the team collects materials.

    A pet gets sad, but it never dies or runs away.
    """
    pet_rewards.fill_in(pet)
    left = max(0, now - pet["at"])
    while left > 0:
        # Hour by hour, because the team slows down as the main pet gets less happy
        step = left if mood(pet) == "sad" else min(left, 3600)
        # And no further than the end of a boost
        step = min([step, *(end - pet["at"] for end in pet["boosts"].values() if end > pet["at"])])
        slower = 1 + pet_adventure.bonuses(pet)["care"]
        step = min(step, max(1, pet_adventure.travel(pet, step)))
        for need, (_, lasts, _) in NEEDS.items():
            pet["needs"][need] = max(0, pet["needs"][need] - step / 3600 * 100 / lasts / slower)
        left -= step
        pet["at"] += step
    pet["at"] = max(now, int(pet["at"]))
    pet_rewards.new_quests(pet, now)

mood = pet_adventure.feeling

def friendship(pet: dict) -> int:
    return max(index for index, (_, xp) in enumerate(FRIENDSHIP) if pet["xp"] >= xp)

def with_bonus(pet: dict, coins: int) -> int:
    """What someone earns, counting how the pet feels and their rank. Call catch_up() first."""
    return round(coins * (HAPPY_BONUS if mood(pet) == "happy" else 1) * (1 + pet_adventure.RANK_COINS * pet["rank"]))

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
    """Thanks the helper too. Returns the name of the new friendship if it grew."""
    before = friendship(pet)
    pet["xp"] += round(xp)
    pet["helpers"][str(user_id)] = pet["helpers"].get(str(user_id), 0) + round(xp)
    return FRIENDSHIP[friendship(pet)][0] if friendship(pet) > before else None

def care(pet: dict, wallet: dict, user_id: int, action: str, now: int, mine: bool = True) -> tuple[str, str | None]:
    """Feeds, plays with or washes a pet, also a friend's. Returns (what happened, the new friendship if it grew)."""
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
    if mine:
        pet_adventure.count(pet, "care")
    told = f"You {story.format(name='**' + pet['name'] + '**')}"
    if action == "play":
        pet["played"][str(user_id)] = now
        if not mine:
            return f"🎾 {told}. It loved the visit!", grew
        found = with_bonus(pet, random.randint(*FINDS))
        wallet["coins"] += found
        return f"🎾 {told}, and it dug up {found} 🪙 for you!", grew
    return f"{NEEDS[need][0]} {told} for {price} 🪙. You have {wallet['coins']:,} left.", grew

# --- The card ---

def build_card(pet: dict, owner_id: int, private: bool = False) -> discord.ui.LayoutView:
    """The pet's message, except for its picture. A private one can be shown to everyone. Call catch_up() first."""
    # Imported here because polls loads after this file, and only its final copy knows the bar images
    from cogs.polls import draw_bar
    ui, feeling, index = discord.ui, mood(pet), friendship(pet)
    level, grown = pet["pets"][pet["species"]][0], pet_adventure.stage(pet, pet["species"])
    look = {"happy": discord.Color.green(), "okay": discord.Color.gold(), "sad": discord.Color.red()}[feeling]
    card = ui.Container(accent_color=look)
    card.add_item(ui.TextDisplay(f"## {pet['name']}\n-# <@{owner_id}>'s pet · {pet_adventure.STAGES[grown][0]} {CREATURES[pet['species']].name} · hatched <t:{pet['born']}:R>"))
    card.add_item(ui.MediaGallery(discord.MediaGalleryItem("attachment://pet.gif", description=f"{pet['name']} the {CREATURES[pet['species']].name}, feeling {feeling}")))

    lines = [f"{emoji} **{need.title()}** · {pet['needs'][need]:.0f}%\n{draw_bar(pet['needs'][need] / 100, color)}" for need, (emoji, _, color) in NEEDS.items()]
    if grown + 1 < len(pet_adventure.STAGES):
        name, goal = pet_adventure.STAGES[grown + 1]
        lines.append(f"⬆️ **Level {level}** · {name} at level {goal}\n{draw_bar(level / goal, 2)}")
    else:
        lines.append(f"⬆️ **Level {level}** · fully grown")
    title, start = FRIENDSHIP[index]
    if index + 1 < len(FRIENDSHIP):
        name, goal = FRIENDSHIP[index + 1]
        lines.append(f"💞 **{title}** · {pet['xp']:,} of {goal:,} until {name}\n{draw_bar((pet['xp'] - start) / (goal - start), 4)}")
    else:
        lines.append(f"💞 **{title}** · {pet['xp']:,}")
    card.add_item(ui.TextDisplay("\n".join(lines)))
    card.add_item(ui.Separator())

    notes = {
        "happy": f"💛 Happy! <@{owner_id}> earns {HAPPY_BONUS - 1:.0%} more coins.",
        "okay": f"🙂 Doing okay. When it's happy, <@{owner_id}> earns more coins.",
        "sad": "💧 Sad. It needs some care.",
    }[feeling]
    visitors = {user_id: xp for user_id, xp in pet["helpers"].items() if user_id != str(owner_id)}
    best = f"Best visitor: <@{max(visitors, key=visitors.get)}>" if visitors else "Friends can visit and take care of it too"
    notes += f"\n-# {best} · seen <t:{pet['at']}:R>"
    card.add_item(ui.TextDisplay(notes))

    row = ui.ActionRow()
    more = ui.ActionRow()
    for action, emoji in (("feed", "🍖"), ("play", "🎾"), ("wash", "🫧"), ("adventure", "🧭"), ("shop", "🛍️"), ("look", "🔄")):
        price = CARE[action][2] if action in CARE else 0
        label = {"look": "Refresh"}.get(action, action.title()) + (f" ({price})" if price else "")
        style = discord.ButtonStyle.primary if action in CARE else discord.ButtonStyle.secondary
        (row if action in CARE else more).add_item(PetButton(action, owner_id, label=label, emoji=emoji, style=style))
    if private:
        more.add_item(PetButton("show", owner_id, label="Show everyone", emoji="👀"))
    card.add_item(row)
    card.add_item(more)
    view = ui.LayoutView(timeout=None)
    view.add_item(card)
    return view

async def draw(pet: dict, owner_id: int, private: bool = False) -> tuple[discord.ui.LayoutView, discord.File]:
    picture = await asyncio.to_thread(pet_picture, pet["species"], pet["pets"][pet["species"]][2], pet_adventure.stage(pet, pet["species"]), mood(pet), pet["hat"], pet["scene"])
    return build_card(pet, owner_id, private), discord.File(io.BytesIO(picture), "pet.gif")

class PetButton(discord.ui.DynamicItem[discord.ui.Button], template=r"serverpet:(?P<action>[a-z]+)(?::(?P<owner>\d+))?"):
    """Knows whose pet it is for, so it keeps working after a restart. Cards from when a server shared one pet have no owner."""

    def __init__(self, action: str, owner_id: int | None, *, label: str = None, emoji=None, style=discord.ButtonStyle.secondary):
        super().__init__(discord.ui.Button(label=label or action.title(), emoji=emoji, style=style, custom_id=f"serverpet:{action}" + (f":{owner_id}" if owner_id else "")))
        self.action, self.owner_id = action, owner_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["action"], int(match["owner"]) if match["owner"] else None)

    async def callback(self, interaction: discord.Interaction):
        try:
            await interaction.client.get_cog("PetCog").press(interaction, self.action, self.owner_id)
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
        self.add_item(discord.ui.Label(text="What's its name?", description="Nobody knows what's inside until it hatches. Your team can find many more pets later.", component=self.pet_name))

    async def on_submit(self, interaction: discord.Interaction):
        await self.cog.hatch(interaction, self.pet_name.value)

def tidy_name(text: str) -> str:
    """Leaves out what Discord would turn into formatting or mentions."""
    return clean_name("".join(c for c in text if c not in "*_`~|<>#\\[]"), NAME_LENGTH)

class PetCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._locks: weakref.WeakValueDictionary[int, asyncio.Lock] = weakref.WeakValueDictionary()

    def lock(self, owner_id: int) -> asyncio.Lock:
        """One per pet, so its card is redrawn in the order people clicked."""
        lock = self._locks.get(owner_id)
        if lock is None:
            lock = self._locks[owner_id] = asyncio.Lock()
        return lock

    async def press(self, interaction: discord.Interaction, action: str, owner_id: int | None):
        if owner_id not in self.bot.pet_owners:
            raise ActionError(OLD_CARD)
        mine = interaction.user.id == owner_id
        if action == "den":
            raise ActionError(OLD_CARD)
        if action in ("shop", "adventure"):
            if not mine:
                raise ActionError(f"❌ That's someone else's. Use `/{action}` for your own.")
            await (self.bot.get_cog("EconomyCog").open_shop if action == "shop" else self.bot.get_cog("AdventureCog").open_adventure)(interaction)
            return
        await interaction.response.defer()
        if action == "show":
            await self.post(interaction, owner_id, private=False)
            return
        told = grew = None
        async with self.lock(owner_id):
            now, user_id = int(time.time()), interaction.user.id
            if action in CARE:
                def work(pet, wallet):
                    told, grew = care(pet, wallet, user_id, action, now, mine)
                    return told + (pet_rewards.settle(pet, wallet) if mine else ""), grew, pet
                told, grew, pet = await self.bot.db.async_visit_pet(owner_id, work, user_id)
            else:
                pet = await self.bot.db.async_get_pet(owner_id)
                catch_up(pet, now)
            view, picture = await draw(pet, owner_id, is_private(interaction))
            await interaction.edit_original_response(view=view, attachments=[picture], allowed_mentions=NO_PINGS)
        if told:
            await interaction.followup.send(told, ephemeral=True)
        if grew:
            await self.announce_friendship(interaction, pet, grew)

    async def announce_friendship(self, interaction: discord.Interaction, pet: dict, grew: str):
        await send_private(interaction, content=f"💞 {interaction.user.mention} took such good care of **{pet['name']}** that its friendship grew: **{grew}**!")

    async def post(self, interaction: discord.Interaction, owner_id: int, private: bool = True):
        pet = await self.bot.db.async_get_pet(owner_id)
        catch_up(pet, int(time.time()))
        view, picture = await draw(pet, owner_id, private)
        await interaction.followup.send(view=view, file=picture, ephemeral=private, allowed_mentions=NO_PINGS)

    def allowed_name(self, interaction: discord.Interaction, text: str) -> str:
        name = tidy_name(text)
        if not name or find_blocked_words(name, self.bot.blocked_words.get(interaction.guild_id, ())):
            raise ActionError("❌ That name doesn't work here. Try another one.")
        return name

    async def hatch(self, interaction: discord.Interaction, name: str):
        try:
            name = self.allowed_name(interaction, name)
        except ActionError as e:
            await interaction.response.send_message(str(e), ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        if not await self.bot.hatch_pet(interaction.user.id, new_pet(name, int(time.time()))):
            await interaction.followup.send("❌ You already have a pet. Use `/pet` to see it.", ephemeral=True)
            return
        await self.post(interaction, interaction.user.id)
        await self.bot.get_cog("PetBookCog").open_guide(interaction)

    @app_commands.command(name="pet", description="Shows your own pet, or hatches a random one the first time. You can visit your friends' pets too.")
    @app_commands.describe(member="Whose pet to visit", rename="A new name for your pet")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def pet(self, interaction: discord.Interaction, member: discord.User = None, rename: app_commands.Range[str, 1, NAME_LENGTH] = None):
        owner_id = (member or interaction.user).id
        mine = owner_id == interaction.user.id
        if owner_id not in self.bot.pet_owners:
            if mine:
                await interaction.response.send_modal(HatchModal(self))
            else:
                await interaction.response.send_message(f"🥚 {member.mention} doesn't have a pet yet.", ephemeral=True, allowed_mentions=NO_PINGS)
            return
        if rename:
            try:
                # The name shows in every server, so staff of one of them can't change it
                if not mine and interaction.user.id != self.bot.dev_id:
                    raise ActionError("❌ You can only rename your own pet.")
                name = self.allowed_name(interaction, rename)
            except ActionError as e:
                await interaction.response.send_message(str(e), ephemeral=True)
                return
        await interaction.response.defer(ephemeral=True)
        if rename:
            await self.bot.db.async_visit_pet(owner_id, lambda pet, wallet: pet.update(name=name))
        await self.post(interaction, owner_id)

async def setup(bot):
    bot.add_dynamic_items(PetButton)
    await bot.add_cog(PetCog(bot))
