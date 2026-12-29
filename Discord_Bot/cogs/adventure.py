import asyncio
import io
import logging
import time
import weakref
import discord
from discord import app_commands
from discord.ext import commands
from cogs import pet as pets
from cogs import pet_adventure as rules
from cogs import pet_rewards as rewards
from cogs.crates import CratesView, ExploreView, quests_embed
from cogs.live import ActionError, is_private, send_private
from cogs.pet_art import pet_picture, portrait, team_picture
from cogs.pet_creatures import CREATURES, SETS, WORLDS as GROUPS
from cogs.utils import SafeView, explain_error, respond

log = logging.getLogger("bot.adventure")

EMOJI_PREFIX = "den1_"
HATCH_AT_ONCE = 10
NO_PINGS = discord.AllowedMentions.none()
PET_COUNT = sum(map(len, SETS.values()))
creature_emojis: dict[str, discord.Emoji] = {}  # Small pictures of the pets. Fills up while they are uploaded

async def upload_creature_emojis(bot):
    """Finds the pets' pictures on the bot's Discord application, and uploads any that are missing."""
    found = {emoji.name: emoji for emoji in await bot.fetch_application_emojis()}
    creature_emojis.update({key: found[EMOJI_PREFIX + key] for key in CREATURES if EMOJI_PREFIX + key in found})
    for key in CREATURES:
        if key not in creature_emojis:
            creature_emojis[key] = await bot.create_application_emoji(name=EMOJI_PREFIX + key, image=await asyncio.to_thread(portrait, key))

def icon(species: str) -> str:
    return str(creature_emojis.get(species, "🐾"))

# --- Texts ---

def stars(state: dict, key: str) -> str:
    return "⭐" * state["pets"][key][1] + "💫" * rules.is_shiny(state, key)

def power_text(state: dict, key: str) -> str:
    emoji, name, _ = rules.POWERS[rules.POWER_OF[key]]
    return f"{emoji} {name} +{rules.power_amount(state, key):.0%}"

def level_text(state: dict, key: str) -> str:
    return f"level {state['pets'][key][0]} {rules.STAGES[rules.stage(state, key)][0]}"

def special_text(key: str) -> str:
    title, power, amount, test = rules.SPECIALS[key]
    emoji, _, what = rules.POWERS[power]
    return f"✨ **{title}:** {emoji} {what}, +{amount:.0%} {rules.TESTS[test][0]}".rstrip()

def holds(state: dict) -> str:
    return " · ".join(f"{rules.WORLDS[int(world) - 1].emoji} {amount:,}" for world, amount in sorted(state["materials"].items(), key=lambda item: int(item[0])) if amount)

def opened_text(worlds: list[int]) -> str:
    return "".join(f"\n🗺️ **{rules.WORLDS[world - 1].name}** is open now!" for world in worlds)

def boosts_text(state: dict) -> str:
    names = {"rally": "📣 Team boost, 50% faster", "speed": "⚡ 2x speed", "loot": "🧲 2x loot", "luck": "🍀 2x luck"}
    active = [f"{name} until <t:{state['boosts'][kind]}:t>" for kind, name in names.items() if rules.boost(state, kind) > 1]
    return "\n" + " · ".join(active) if active else ""

# --- The card ---

def build_card(state: dict, owner_id: int, private: bool = False) -> discord.ui.LayoutView:
    """The adventure's message, except for its picture. A private one can be shown to everyone. Call catch_up() first."""
    from cogs.polls import draw_bar  # See build_card() in cogs/pet.py
    ui, trip, feeling = discord.ui, state["trip"], rules.feeling(state)
    world, room, strength = rules.WORLDS[trip["world"] - 1], rules.capacity(state), rules.strength(state)
    eggs, found = sum(state["eggs"].values()), len(state["pets"])
    card = ui.Container(accent_color=discord.Color.teal())
    card.add_item(ui.TextDisplay(f"## 🧭 {state['name']}'s team\n-# <@{owner_id}> · {rules.RANKS[state['rank']]} · ⚔️ {strength:,} strength · 🐾 {found} pets"))
    card.add_item(ui.MediaGallery(discord.MediaGalleryItem("attachment://team.gif", description=f"The team in {world.name}")))

    until = "**full!** Unload it to keep going" if trip["bag"] >= room else f"full <t:{int(state['at'] + rules.seconds_left(state))}:R>"
    if state["porter"]:
        until += f"\n-# 🛒 Your porter can still unload {state['porter'] - state['carried']} of {state['porter']} times by itself. Unload to give it a rest"
    note = {"happy": "💛 25% faster, because {} is happy", "okay": "🙂 A happy main pet makes the team 25% faster", "sad": "💧 40% slower, because {} is sad"}[feeling].format(state["name"])
    card.add_item(ui.TextDisplay(
        f"**{world.name}** · world {trip['world']}\n🎒 {int(trip['bag']):,} of {room:,} {world.emoji} {world.material} · {until}\n{draw_bar(trip['bag'] / room, 0)}\n"
        f"-# {rules.rate(state) * rules.speed_boost(state):,.0f} an hour · {note}{boosts_text(state)}"
    ))
    card.add_item(ui.TextDisplay("\n".join(
        f"{icon(key)} **{CREATURES[key].name}** · {level_text(state, key)} {stars(state, key)} · {power_text(state, key)}" for key in rules.whole_team(state)
    )))
    card.add_item(ui.Separator())

    goals = []
    if state["open"] < len(rules.WORLDS):
        after = rules.WORLDS[state["open"]]
        goals.append(f"🗺️ **Next world: {after.name}** · {strength:,} of {after.needs:,} strength\n{draw_bar(min(1, strength / after.needs), 3)}")
    if needed := rules.goal(state):
        goals.append(
            f"⭐ **Next rank: {rules.RANKS[state['rank'] + 1]}** · {strength:,} of {needed[0]:,} strength · {found} of {needed[1]} pets\n"
            f"{draw_bar(min(1, strength / needed[0], found / needed[1]), 4)}"
        )
    if have := holds(state):
        goals.append(f"-# You have {have}")
    card.add_item(ui.TextDisplay("\n".join(goals) or "👑 You reached the highest rank there is."))

    if state["open"] > 1:
        menu = ui.ActionRow()
        menu.add_item(WorldMenu(owner_id, [
            discord.SelectOption(label=place.name, value=str(number), emoji=place.emoji, default=number == trip["world"],
                                 description=f"{place.material} · {sum(key in state['pets'] for group in GROUPS for key in SETS[group, number])} of {sum(len(SETS[group, number]) for group in GROUPS)} pets found")
            for number, place in enumerate(rules.WORLDS[:state["open"]], 1)
        ]))
        card.add_item(menu)
    row, active, more = ui.ActionRow(), ui.ActionRow(), ui.ActionRow()
    row.add_item(AdventureButton("unload", owner_id, emoji="🎒", style=discord.ButtonStyle.primary))
    row.add_item(AdventureButton("eggs", owner_id, label=f"Hatch ({eggs})" if eggs else "Hatch", emoji="🥚", style=discord.ButtonStyle.success if eggs else discord.ButtonStyle.secondary))
    row.add_item(AdventureButton("pets", owner_id, emoji="🐾"))
    if rules.can_advance(state):
        row.add_item(AdventureButton("advance", owner_id, label="Rank up", emoji="⭐", style=discord.ButtonStyle.success))
    done, crates = sum(paid for *_, paid in state["quests"]["daily"]), sum(state["crates"].values())
    active.add_item(AdventureButton("explore", owner_id, emoji="🧭", style=discord.ButtonStyle.primary))
    active.add_item(AdventureButton("boost", owner_id, emoji="📣", style=discord.ButtonStyle.success if state["at"] - state["rallied"] >= rewards.RALLY_WAIT else discord.ButtonStyle.secondary))
    active.add_item(AdventureButton("quests", owner_id, label=f"Quests ({done} of {len(state['quests']['daily'])})", emoji="📜"))
    active.add_item(AdventureButton("crates", owner_id, label=f"Crates ({crates})" if crates else "Crates", emoji="📦", style=discord.ButtonStyle.success if crates else discord.ButtonStyle.secondary))
    if private:
        active.add_item(AdventureButton("show", owner_id, label="Show everyone", emoji="👀"))
    more.add_item(AdventureButton("sell", owner_id, emoji="💰"))
    if state["bag_level"] < rules.MAX_BAG:
        more.add_item(AdventureButton("bag", owner_id, label=f"Bigger backpack ({rules.bag_cost(state):,} 🪙)", emoji="⬆️"))
    if state["porter"] < len(rules.PORTER_PRICES):
        more.add_item(AdventureButton("porter", owner_id, label=f"{'Better porter' if state['porter'] else 'Hire a porter'} ({rules.PORTER_PRICES[state['porter']]:,} 🪙)", emoji="🛒"))
    more.add_item(AdventureButton("guide", owner_id, emoji="❔"))
    more.add_item(AdventureButton("look", owner_id, label="Refresh", emoji="🔄"))
    card.add_item(row)
    card.add_item(active)
    card.add_item(more)
    view = ui.LayoutView(timeout=None)
    view.add_item(card)
    return view

async def draw(state: dict, owner_id: int, private: bool = False) -> tuple[discord.ui.LayoutView, discord.File]:
    team = tuple((key, state["pets"][key][2], rules.stage(state, key)) for key in rules.whole_team(state))
    picture = await asyncio.to_thread(team_picture, state["trip"]["world"], team, rules.feeling(state), state["hat"])
    return build_card(state, owner_id, private), discord.File(io.BytesIO(picture), "team.gif")

async def press(interaction: discord.Interaction, owner_id: int, action: str, arg: str = ""):
    try:
        await interaction.client.get_cog("AdventureCog").press(interaction, owner_id, action, arg)
    except ActionError as e:
        await respond(interaction, str(e))
    except Exception as e:
        log.error("Error with adventure action %s", action, exc_info=e)
        await respond(interaction, explain_error(e))

# Like the pet's buttons, these know whose team it is

class AdventureButton(discord.ui.DynamicItem[discord.ui.Button], template=r"adventure:(?P<action>[a-z]+):(?P<owner>\d+)"):
    def __init__(self, action: str, owner_id: int, *, label: str = None, emoji=None, style=discord.ButtonStyle.secondary):
        super().__init__(discord.ui.Button(label=label or action.title(), emoji=emoji, style=style, custom_id=f"adventure:{action}:{owner_id}"))
        self.action, self.owner_id = action, owner_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["action"], int(match["owner"]))

    async def callback(self, interaction: discord.Interaction):
        await press(interaction, self.owner_id, self.action)

class WorldMenu(discord.ui.DynamicItem[discord.ui.Select], template=r"adventureworld:(?P<owner>\d+)"):
    def __init__(self, owner_id: int, options: list[discord.SelectOption]):
        super().__init__(discord.ui.Select(placeholder="Go to another world...", options=options, custom_id=f"adventureworld:{owner_id}"))
        self.owner_id = owner_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["owner"]), item.options)

    async def callback(self, interaction: discord.Interaction):
        await press(interaction, self.owner_id, "world", interaction.data["values"][0])

# The den was here before the adventures. Its cards are still in people's channels

class OldDenButton(discord.ui.DynamicItem[discord.ui.Button], template=r"serverden:.+"):
    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(item)

    async def callback(self, interaction: discord.Interaction):
        await respond(interaction, pets.OLD_CARD)

class OldDenMenu(discord.ui.DynamicItem[discord.ui.Select], template=r"serverdenmenu:.+"):
    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(item)

    async def callback(self, interaction: discord.Interaction):
        await respond(interaction, pets.OLD_CARD)

# --- Private screens. Only the owner of the team can open them ---

class AdvanceView(SafeView):
    """Asks first, because everybody goes back to level 1."""
    def __init__(self, cog: "AdventureCog"):
        super().__init__(timeout=300)
        self.cog = cog

    @discord.ui.button(label="Rank up", emoji="⭐", style=discord.ButtonStyle.success)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        try:
            text = await self.cog.advance(interaction)
        except ActionError as e:
            text = str(e)
        await interaction.edit_original_response(content=text, view=None)

class SellView(SafeView):
    def __init__(self, cog: "AdventureCog", state: dict, picked: list[int] = ()):
        super().__init__(timeout=600)
        self.cog, self.state, self.picked = cog, state, list(picked)
        have = sorted(int(world) for world, amount in state["materials"].items() if amount)
        self.menu = discord.ui.Select(placeholder="What do you want to sell?", max_values=max(1, len(have)), options=[
            discord.SelectOption(label=f"{state['materials'][str(world)]:,} {rules.WORLDS[world - 1].material}", value=str(world), emoji=rules.WORLDS[world - 1].emoji,
                                 default=world in self.picked, description=f"{rules.worth(state, world, state['materials'][str(world)]):,} coins")
            for world in have
        ])
        self.menu.callback = self.pick
        if have:
            self.add_item(self.menu)
        if self.picked:
            button = discord.ui.Button(label=f"Sell for {sum(rules.worth(state, world, state['materials'].get(str(world), 0)) for world in self.picked):,} 🪙", style=discord.ButtonStyle.success)
            button.callback = self.confirm
            self.add_item(button)

    def message(self, note: str = "") -> dict:
        text = "Materials also level up your pets, and each pet needs the ones from its home world." if self.state["materials"] else "You have no materials yet. Unload the backpack first."
        return {"embed": discord.Embed(title="💰 Sell materials", description=f"{note}\n\n{text}".strip(), color=discord.Color.gold()), "view": self}

    async def pick(self, interaction: discord.Interaction):
        await interaction.response.defer()
        view = SellView(self.cog, await self.cog.current(interaction.user.id), [int(value) for value in self.menu.values])
        await interaction.edit_original_response(**view.message())

    async def confirm(self, interaction: discord.Interaction):
        await interaction.response.defer()

        def work(state, wallet):
            coins = rules.sell(state, self.picked)
            wallet["coins"] += coins
            return coins, wallet["coins"]
        try:
            (coins, total), _ = await self.cog.change(interaction, work)
            note = f"💰 Sold for **{coins:,}** 🪙. You have {total:,} now."
        except ActionError as e:
            note = str(e)
        await interaction.edit_original_response(**SellView(self.cog, await self.cog.current(interaction.user.id)).message(note))

class PetsView(SafeView):
    """All pets someone has: who goes along, who leads, and leveling them up."""
    def __init__(self, cog: "AdventureCog", state: dict, world: int = 0, group: str = "fog", picked: str = None):
        super().__init__(timeout=900)
        self.cog, self.state, self.world, self.group, self.picked = cog, state, world, group, picked
        team = rules.whole_team(state)
        # World 0 is the team, which is on the first page
        self.keys = team if not world else SETS[group, world]
        owned = [key for key in self.keys if key in state["pets"]]

        self.places = discord.ui.Select(options=[
            discord.SelectOption(label="My team", value="0", emoji="🧭", default=not world),
            *(discord.SelectOption(label=place.name, value=str(number), emoji=place.emoji, default=number == world,
                                   description=f"{sum(key in state['pets'] for name in GROUPS for key in SETS[name, number])} of {sum(len(SETS[name, number]) for name in GROUPS)} pets found") for number, place in enumerate(rules.WORLDS, 1))
        ])
        self.places.callback = self.pick_place
        self.add_item(self.places)
        if world:
            self.groups = discord.ui.Select(options=[
                discord.SelectOption(label=name, value=key, emoji=emoji, default=key == group, description=f"{sum(pet in state['pets'] for pet in SETS[key, world])} of {len(SETS[key, world])} found")
                for key, (emoji, name) in GROUPS.items()
            ])
            self.groups.callback = self.pick_group
            self.add_item(self.groups)
        self.pets = discord.ui.Select(placeholder="Pick a pet...", options=[
            discord.SelectOption(label=CREATURES[key].name, value=key, emoji=creature_emojis.get(key), default=key == picked, description=f"Level {state['pets'][key][0]} · {power_text(state, key)}")
            for key in owned
        ])
        self.pets.callback = self.pick_pet
        if owned:
            self.add_item(self.pets)
        if picked:
            level = state["pets"][picked][0]
            for count in (1, 5, 10):
                if level + count <= rules.MAX_LEVEL:
                    cost, have = rules.level_cost(state, picked, count), state["materials"].get(str(rules.home(picked)), 0)
                    self.button(f"+{count} level{'s' * (count > 1)} ({cost:,})", rules.WORLDS[rules.home(picked) - 1].emoji, discord.ButtonStyle.success,
                                lambda state, count=count: self.level(state, count), disabled=have < cost)
            if picked != state["species"]:
                self.button("Send home" if picked in team else "Join the team", "🧭", discord.ButtonStyle.primary, self.join)
                self.button("Make main pet", "👑", discord.ButtonStyle.secondary, self.lead)
            if spare := rules.can_fuse(state, picked):
                self.button(f"Fuse for a star ({spare})", "🧬", discord.ButtonStyle.success, self.fuse)
            elif spare := state["copies"].get(picked, 0):
                self.button(f"Let {spare} extra go (+{spare * rules.SPARE})", rules.WORLDS[rules.home(picked) - 1].emoji, discord.ButtonStyle.secondary, self.release)
        else:
            self.button("Pick my strongest team", "⚔️", discord.ButtonStyle.primary, self.strongest)
            if ready := sum(rules.can_fuse(state, key) for key in state["copies"]):
                self.button(f"Fuse everything ({ready})", "🧬", discord.ButtonStyle.success, self.fuse_all)

    def button(self, label, emoji, style, work, disabled=False):
        async def click(interaction: discord.Interaction):
            await interaction.response.defer()
            try:
                note, news = await self.cog.change(interaction, lambda state, wallet: work(state))
                note += news
            except ActionError as e:
                note = str(e)
            await self.show(interaction, self.world, self.group, self.picked, note)
        item = discord.ui.Button(label=label, emoji=emoji, style=style, disabled=disabled)
        item.callback = click
        self.add_item(item)

    def level(self, state: dict, count: int) -> str:
        name, before = CREATURES[self.picked].name, rules.stage(state, self.picked)
        told = f"⬆️ **{name}** is level {rules.level_up(state, self.picked, count)} now."
        if (grown := rules.stage(state, self.picked)) > before:
            told += f"\n🎉 **It grew up! {name} is {'an' if rules.STAGES[grown][0] == 'Adult' else 'a'} {rules.STAGES[grown][0]} now**, and its strength and power are bigger."
        return told

    def fuse(self, state: dict) -> str:
        return f"🧬 **{CREATURES[self.picked].name}** has {'⭐' * rules.fuse(state, self.picked)} now."

    def fuse_all(self, state: dict) -> str:
        total = rules.fuse_all(state)
        return f"🧬 Your pets got **{total}** {'star' if total == 1 else 'stars'}!"

    def release(self, state: dict) -> str:
        place = rules.WORLDS[rules.home(self.picked) - 1]
        return f"👋 They run off happily and leave you {rules.release(state, self.picked)} {place.emoji} {place.material}."

    def join(self, state: dict) -> str:
        rules.join(state, self.picked)
        return f"🧭 **{CREATURES[self.picked].name}** {'goes along' if self.picked in state['team'] else 'stays home'} now."

    def lead(self, state: dict) -> str:
        rules.lead(state, self.picked)
        return f"👑 **{CREATURES[self.picked].name}** is your main pet now, so it goes by {state['name']}."

    def strongest(self, state: dict) -> str:
        rules.strongest_team(state)
        return "⚔️ Your strongest pets go along now. Their powers can still make another team better."

    async def message(self, note: str = "") -> dict:
        state, files = self.state, []
        embed = discord.Embed(color=discord.Color.teal())
        if self.picked:
            key, creature = self.picked, CREATURES[self.picked]
            place = rules.WORLDS[rules.home(key) - 1]
            embed.title = f"{rules.RARITY[creature.rarity][3]} {creature.name}"
            about = [
                f"{level_text(state, key).capitalize()} {stars(state, key)} · ⚔️ {rules.fight(state, key):,.0f} strength",
                f"**{power_text(state, key)}** · {rules.POWERS[rules.POWER_OF[key]][2]}"
            ]
            if key in rules.SPECIALS:
                about.append(special_text(key))
            if (grown := rules.stage(state, key) + 1) < len(rules.STAGES):
                name, needed = rules.STAGES[grown]
                about.append(f"🌱 Grows into a **{name}** at level {needed}: a new look, more strength and a bigger power.")
            about.append(f"-# Lives in {place.name}. It needs {place.emoji} {place.material} to level up, and you have {state['materials'].get(str(rules.home(key)), 0):,}.")
            if rules.is_shiny(state, key):
                about.append(f"💫 **Shiny!** One in {round(1 / rules.SHINY_CHANCE)} eggs. It's {rules.SHINY_BONUS:.0%} stronger.")
            if extra := state["copies"].get(key, 0):
                about.append(f"🧬 You have **{extra}** extra. " + ("Fuse one for a star, or trade it with `/trade`." if rules.can_fuse(state, key) else "It has all its stars, so trade them with `/trade` or let them go."))
            picture = await asyncio.to_thread(pet_picture, key, state["pets"][key][2], rules.stage(state, key), "happy", None, "meadow")
            files.append(discord.File(io.BytesIO(picture), "pet.gif"))
            embed.set_image(url="attachment://pet.gif")
        else:
            embed.title = "🧭 Your team" if not self.world else f"{GROUPS[self.group][0]} {GROUPS[self.group][1]} · {rules.WORLDS[self.world - 1].name}"
            about = [
                f"{rules.RARITY[CREATURES[key].rarity][3]} {icon(key)} **{CREATURES[key].name}** · {level_text(state, key)} {stars(state, key)} · {power_text(state, key)}"
                if key in state["pets"] else f"{rules.RARITY[CREATURES[key].rarity][3]} ❔ *Not found yet*" for key in self.keys
            ]
            if not self.world:
                about.append(f"\n{len(self.keys)} of {rules.team_size(state)} can go right now · ⚔️ {rules.strength(state):,} strength\n-# Your main pet counts for {rules.LEAD - 1:.0%} more.")
            embed.set_footer(text=f"⚪ common  🔵 rare  🟡 legendary · You have {len(state['pets'])} pets, and {PET_COUNT} can be found")
        embed.description = "\n".join(([note, ""] if note else []) + about)
        return {"embed": embed, "view": self, "attachments": files}

    async def show(self, interaction: discord.Interaction, world: int, group: str, picked: str = None, note: str = ""):
        state = await self.cog.current(interaction.user.id)
        await interaction.edit_original_response(**await PetsView(self.cog, state, world, group, picked).message(note))

    async def pick_place(self, interaction: discord.Interaction):
        await interaction.response.defer()
        await self.show(interaction, int(self.places.values[0]), self.group)

    async def pick_group(self, interaction: discord.Interaction):
        await interaction.response.defer()
        await self.show(interaction, self.world, self.groups.values[0])

    async def pick_pet(self, interaction: discord.Interaction):
        await interaction.response.defer()
        await self.show(interaction, self.world, self.group, self.pets.values[0])

class AdventureCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._locks: weakref.WeakValueDictionary[int, asyncio.Lock] = weakref.WeakValueDictionary()
        self.emoji_task: asyncio.Task | None = None

    async def cog_load(self):
        self.emoji_task = asyncio.create_task(self.prepare_emojis())

    async def cog_unload(self):
        if self.emoji_task:
            self.emoji_task.cancel()

    async def prepare_emojis(self):
        try:
            await self.bot.wait_until_ready()
            await upload_creature_emojis(self.bot)
        except Exception:
            log.exception("Could not prepare the pets' pictures; adventures use paw prints for the rest until the next restart")

    async def current(self, owner_id: int) -> dict:
        state = await self.bot.db.async_get_pet(owner_id)
        pets.catch_up(state, int(time.time()))
        return state

    async def change(self, interaction: discord.Interaction, work) -> tuple:
        """Runs work(state, wallet) on the pets of whoever clicked, as they are now, and saves it. Returns (its result, what else happened)."""
        def visit(state, wallet):
            pets.catch_up(state, int(time.time()))
            result = work(state, wallet)
            return result, opened_text(rules.explore_further(state)) + rewards.settle(state, wallet)
        return await self.bot.db.async_visit_pet(interaction.user.id, visit)

    async def press(self, interaction: discord.Interaction, owner_id: int, action: str, arg: str):
        if owner_id not in self.bot.pet_owners:
            raise ActionError(pets.OLD_CARD)
        if action != "look" and interaction.user.id != owner_id:
            raise ActionError("❌ This is someone else's team. Use `/adventure` for your own.")
        if action == "advance":
            await self.ask_to_advance(interaction)
            return
        if action == "quests":
            await interaction.response.defer(ephemeral=True, thinking=True)
            state, news = await self.change(interaction, lambda state, wallet: state)
            await interaction.edit_original_response(embed=quests_embed(state, news.strip()))
            return
        if action == "guide":
            await self.bot.get_cog("PetBookCog").open_guide(interaction)
            return
        if action in ("pets", "sell", "crates"):
            await interaction.response.defer(ephemeral=True, thinking=True)
            state = await self.current(owner_id)
            await interaction.edit_original_response(**(await PetsView(self, state).message() if action == "pets" else (SellView if action == "sell" else CratesView)(self, state).message()))
            return
        await interaction.response.defer()
        if action == "show":
            await self.post(interaction, private=False)
            return
        lock = self._locks.setdefault(owner_id, asyncio.Lock())
        async with lock:  # So the card is redrawn in the order people clicked
            told = await {"unload": self.unload, "world": self.go_to, "bag": self.bigger_bag, "eggs": self.hatch, "explore": self.explore, "boost": self.boost, "porter": self.hire_porter}[action](interaction, arg) if action != "look" else None
            view, picture = await draw(await self.current(owner_id), owner_id, is_private(interaction))
            await interaction.edit_original_response(view=view, attachments=[picture], allowed_mentions=NO_PINGS)
        if told:
            await (interaction.followup.send(**told, ephemeral=True) if isinstance(told, dict) else interaction.followup.send(told, ephemeral=True))

    async def unload(self, interaction: discord.Interaction, arg: str) -> str:
        (amount, world), news = await self.change(interaction, lambda state, wallet: rules.unload_by_hand(state))
        if not amount:
            return "🎒 The backpack is still empty. Come back in a while."
        return f"🎒 You unloaded **{amount:,}** {rules.WORLDS[world - 1].emoji} {rules.WORLDS[world - 1].material}.{news}"

    async def explore(self, interaction: discord.Interaction, arg: str) -> str | dict:
        (found, state), news = await self.change(interaction, lambda state, wallet: (rewards.explore(state, wallet, int(time.time())), state))
        if found:
            return f"{found}{news}\n-# Explore again <t:{state['explored'] + rewards.EXPLORE_WAIT}:R>"
        event = ExploreView(self, state["event"]).message(state)
        return event | {"content": event["content"] + news}

    async def boost(self, interaction: discord.Interaction, arg: str) -> str:
        until, news = await self.change(interaction, lambda state, wallet: rewards.rally(state, int(time.time())) or state["boosts"]["rally"])
        return f"📣 Your team is 50% faster until <t:{until}:t>. You can do this every {rewards.RALLY_WAIT // 3600} hours.{news}"

    async def go_to(self, interaction: discord.Interaction, arg: str) -> str:
        _, news = await self.change(interaction, lambda state, wallet: rules.go_to(state, int(arg)))
        return f"🗺️ Your team is on its way to **{rules.WORLDS[int(arg) - 1].name}**. What was in the backpack is unloaded.{news}"

    async def bigger_bag(self, interaction: discord.Interaction, arg: str) -> str:
        def work(state, wallet):
            if state["bag_level"] >= rules.MAX_BAG:
                raise ActionError("❌ The backpack can't get any bigger.")
            pets.spend(wallet, rules.bag_cost(state))
            state["bag_level"] += 1
            return rules.capacity(state), wallet["coins"]
        (room, coins), _ = await self.change(interaction, work)
        return f"🎒 The backpack holds **{room:,}** now. You have {coins:,} 🪙 left."

    async def hire_porter(self, interaction: discord.Interaction, arg: str) -> str:
        def work(state, wallet):
            if state["porter"] < len(rules.PORTER_PRICES):
                pets.spend(wallet, rules.PORTER_PRICES[state["porter"]])
            return rules.upgrade_porter(state), wallet["coins"]
        (times, coins), _ = await self.change(interaction, work)
        return f"🛒 When the backpack is full, your porter unloads it by itself, up to **{times}** {'time' if times == 1 else 'times'} until you unload it yourself. You keep it when you rank up. You have {coins:,} 🪙 left."

    async def hatch(self, interaction: discord.Interaction, arg: str) -> str:
        def work(state, wallet):
            came, coins, sets = [], 0, []
            waiting = [world for world, count in state["eggs"].items() for _ in range(count)][:HATCH_AT_ONCE]
            if not waiting:
                raise ActionError(f"🥚 No eggs right now. Your team finds one about every {rules.EGG_HOURS} hours.")
            for world in map(int, waiting):
                key, what, shiny = rules.hatch(state, world)
                came.append((key, what, shiny, rules.can_fuse(state, key)))
                if what == "new":
                    coins += rules.FIND_COINS * world
                    group = CREATURES[key].world
                    if rules.full_set(state, group, world):
                        sets.append((group, world))
                        coins += rules.SET_COINS * world
            wallet["coins"] += coins
            return came, coins, sets
        (came, coins, sets), news = await self.change(interaction, work)
        words = {("new", False): "🆕 New!", ("copy", True): "🧬 An extra one! Fuse it for a star", ("copy", False): "🧬 An extra one to trade"}
        lines = [f"{rules.RARITY[CREATURES[key].rarity][3]} {icon(key)} **{CREATURES[key].name}** · {words[what, fuse > 0]}{' · 💫 **Shiny!**' if shiny else ''}" for key, what, shiny, fuse in came]
        if any(fuse for *_, fuse in came):
            lines.append("-# Fuse them under **Pets**.")
        proud = [f"🟡 {interaction.user.mention} hatched a legendary pet: {icon(key)} **{CREATURES[key].name}**!" for key, what, *_ in came if what == "new" and CREATURES[key].rarity == "legendary"]
        proud += [f"💫 {interaction.user.mention} hatched a **shiny** {icon(key)} **{CREATURES[key].name}**!" for key, _, shiny, _ in came if shiny]
        proud += [f"📖 {interaction.user.mention} found every pet of **{GROUPS[group][1]}** in {rules.WORLDS[world - 1].name}!" for group, world in sets]
        if proud:
            await send_private(interaction, content="\n".join(proud))
        return "\n".join(lines) + (f"\n🪙 You got {coins:,} coins for the new ones." if coins else "") + news

    async def ask_to_advance(self, interaction: discord.Interaction):
        state = await self.current(interaction.user.id)
        if not rules.can_advance(state):
            raise ActionError("🔄 You can't rank up yet. Press Refresh to see what's missing.")
        rank = state["rank"] + 1
        bigger = f" One more pet can go along: {rules.TEAM_SIZES[rank]} in total." if rank in rules.TEAM_SIZES else ""
        prize = " You also get something new for your main pet to wear or a new place for it to live." if rank in rules.REWARDS else ""
        await interaction.response.send_message(
            f"⭐ **Start over as {rules.RANKS[rank]}?**\n**You lose** your materials, backpack upgrades, worlds and every pet's levels.\n**You keep** every pet, how grown up it is, their stars, your porter, your coins, crates, boosters, hats and scenes.\n"
            f"**You get** {rules.RANK_SPEED:.0%} more speed and room in the backpack, {rules.RANK_COINS:.0%} more coins, all of it forever, {rules.ADVANCE_COINS * rank:,} 🪙 and a 🎁 Golden crate.{bigger}{prize}\n-# {state['name']} has to be happy for this.",
            view=AdvanceView(self), ephemeral=True
        )

    async def advance(self, interaction: discord.Interaction) -> str:
        def work(state, wallet):
            rules.advance(state)
            rank = state["rank"]
            wallet["coins"] += rules.ADVANCE_COINS * rank
            rewards.give(state, "golden")
            if (prize := rules.REWARDS.get(rank)) and prize not in state["owned"]:
                state["owned"].append(prize)
            return rank, state["name"]
        (rank, name), news = await self.change(interaction, work)
        prize = f"\n🎁 There's something new in `/shop` for {name}." if rank in rules.REWARDS else ""
        await send_private(interaction, content=f"⭐ **{interaction.user.mention} and {name} reached {rules.RANKS[rank]}!** They start over, faster than before, with a 🎁 Golden crate.{prize}")
        return f"✅ Done. Use `/adventure` to set off again.{news}"

    async def open_adventure(self, interaction: discord.Interaction):
        """Sends the card as a new message that only they can see."""
        await interaction.response.defer(ephemeral=True, thinking=True)
        await self.post(interaction)

    async def post(self, interaction: discord.Interaction, private: bool = True):
        view, picture = await draw(await self.current(interaction.user.id), interaction.user.id, private)
        await interaction.followup.send(view=view, file=picture, ephemeral=private, allowed_mentions=NO_PINGS)

    @app_commands.command(name="adventure", description="Your team of pets collects materials and eggs in 10 worlds, even while you're away.")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def adventure(self, interaction: discord.Interaction):
        if interaction.user.id not in self.bot.pet_owners:
            await interaction.response.send_message(pets.NO_PET, ephemeral=True)
            return
        await self.open_adventure(interaction)

async def setup(bot):
    bot.add_dynamic_items(AdventureButton, WorldMenu, OldDenButton, OldDenMenu)
    await bot.add_cog(AdventureCog(bot))
