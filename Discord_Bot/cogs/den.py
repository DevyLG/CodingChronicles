import asyncio
import io
import logging
import time
import discord
from discord import app_commands
from discord.ext import commands
from cogs import pet as pets
from cogs import pet_den as rules
from cogs.live import ActionError
from cogs.pet_art import pet_picture, portrait
from cogs.pet_creatures import CREATURES, SETS, WORLDS
from cogs.utils import SafeView, explain_error, respond

log = logging.getLogger("bot.den")

REDRAW_SECONDS = 1.5  # Pats count right away, but Discord would refuse a new drawing for each of them
EMOJI_PREFIX = "den1_"
NO_PINGS = discord.AllowedMentions.none()
creature_emojis: dict[str, discord.Emoji] = {}  # Small pictures of the creatures. Fills up while they are uploaded

async def upload_creature_emojis(bot):
    """Finds the creatures' pictures on the bot's Discord application, and uploads any that are missing."""
    found = {emoji.name: emoji for emoji in await bot.fetch_application_emojis()}
    creature_emojis.update({key: found[EMOJI_PREFIX + key] for key in CREATURES if EMOJI_PREFIX + key in found})
    for key in CREATURES:
        if key not in creature_emojis:
            creature_emojis[key] = await bot.create_application_emoji(name=EMOJI_PREFIX + key, image=await asyncio.to_thread(portrait, key))

def icon(species: str) -> str:
    return str(creature_emojis.get(species, "🐾"))

# --- The card ---

def build_card(pet: dict, owner_id: int) -> discord.ui.LayoutView:
    """Call catch_up() first."""
    from cogs.polls import draw_bar  # See build_card() in cogs/pet.py
    ui, den, feeling = discord.ui, pet["den"], pets.mood(pet)
    card = ui.Container(accent_color=discord.Color.purple())
    note = {"happy": f"💛 {pet['name']} is happy, so everything is 50% faster", "okay": f"🙂 {pet['name']} is okay. A happy pet makes this 50% faster",
             "sad": f"💧 {pet['name']} is sad, so everything is half as fast"}[feeling]
    text = ui.TextDisplay(
        f"## 🔮 {pet['name']}'s den\n-# <@{owner_id}> · {rules.RANKS[den['rank']]} · {rules.boost(den):,.2f}× speed · 📖 {len(den['found'])} of {sum(map(len, SETS.values()))} found\n"
        f"# {rules.short(den['essence'])} essence\n"
        f"**{rules.short(rules.speed(den, feeling))}** a second · **{rules.short(rules.pat_value(den, feeling))}** for each pat\n-# {note}"
    )
    if emoji := creature_emojis.get(pet["species"]):
        card.add_item(ui.Section(text, accessory=ui.Thumbnail(emoji.url)))
    else:
        card.add_item(text)
    card.add_item(ui.Separator())

    here = []
    for tier in range(1, rules.TIERS + 1):
        if living := [key for key in den["creatures"] if CREATURES[key].tier == tier]:
            fastest = sorted(living, key=rules.each, reverse=True)[:4]
            speed = sum(rules.each(key) * den["creatures"][key] for key in living) * rules.boost(den) * rules.MOOD_SPEED[feeling]
            here.append(f"{''.join(map(icon, fastest))} **{rules.living(den, tier)}** in tier {tier} · {rules.short(speed)}/s")
    card.add_item(ui.TextDisplay("\n".join(here) or "Nobody lives here yet. Pat the pet to gather essence, then call the first creature."))
    if needed := rules.goal(den):
        essence, finds = needed
        card.add_item(ui.TextDisplay(
            f"⭐ **Next: {rules.RANKS[den['rank'] + 1]}**\n{draw_bar(min(1, den['total'] / essence), 4)}\n-# {rules.short(den['total'])} of {rules.short(essence)} gathered\n"
            f"{draw_bar(min(1, len(den['found']) / finds), 1)}\n-# {len(den['found'])} of {finds} different creatures found"
        ))
    if den["pats"]:
        card.add_item(ui.TextDisplay(f"-# {den['pats']:,} pat{'s' * (den['pats'] != 1)} so far"))

    for count in (1, 10):
        options = []
        for tier in range(rules.known_tiers(den), 0, -1):
            cost = rules.price(den, tier, count)
            if count > 1 and den["essence"] < cost:
                continue
            for world, (emoji, name) in WORLDS.items():
                got = len(set(SETS[world, tier]) & set(den["found"]))
                options.append(discord.SelectOption(
                    label=f"{name} · tier {tier}", value=f"{world}:{tier}", emoji=emoji,
                    description=f"{'✅' if den['essence'] >= cost else '🔒'} {rules.short(cost)} essence · {got} of 10 found"
                ))
        if options:
            menu = ui.ActionRow()
            menu.add_item(DenMenu(count, owner_id, options))
            card.add_item(menu)
    row = ui.ActionRow()
    row.add_item(DenButton("pat", owner_id, label="Pat", emoji="🖐️", style=discord.ButtonStyle.primary))
    if rules.can_advance(den):
        row.add_item(DenButton("advance", owner_id, emoji="⭐", style=discord.ButtonStyle.success))
    row.add_item(DenButton("creatures", owner_id, emoji="📖"))
    row.add_item(DenButton("look", owner_id, label="Refresh", emoji="🔄"))
    card.add_item(row)
    view = ui.LayoutView(timeout=None)
    view.add_item(card)
    return view

async def press(interaction: discord.Interaction, owner_id: int | None, action: str, arg: str = ""):
    try:
        await interaction.client.get_cog("DenCog").press(interaction, owner_id, action, arg)
    except ActionError as e:
        await respond(interaction, str(e))
    except Exception as e:
        log.error("Error with den action %s", action, exc_info=e)
        await respond(interaction, explain_error(e))

# Like the pet's buttons, these know whose den it is

class DenButton(discord.ui.DynamicItem[discord.ui.Button], template=r"serverden:(?P<action>[a-z]+)(?::(?P<owner>\d+))?"):
    def __init__(self, action: str, owner_id: int | None, *, label: str = None, emoji=None, style=discord.ButtonStyle.secondary):
        super().__init__(discord.ui.Button(label=label or action.title(), emoji=emoji, style=style, custom_id=f"serverden:{action}" + (f":{owner_id}" if owner_id else "")))
        self.action, self.owner_id = action, owner_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["action"], int(match["owner"]) if match["owner"] else None)

    async def callback(self, interaction: discord.Interaction):
        await press(interaction, self.owner_id, self.action)

class DenMenu(discord.ui.DynamicItem[discord.ui.Select], template=r"serverdenmenu:(?P<count>1|10)(?::(?P<owner>\d+))?"):
    def __init__(self, count: int, owner_id: int | None, options: list[discord.SelectOption]):
        super().__init__(discord.ui.Select(
            placeholder="Call a creature..." if count == 1 else "Call ten at once...", options=options,
            custom_id=f"serverdenmenu:{count}" + (f":{owner_id}" if owner_id else "")
        ))
        self.count, self.owner_id = count, owner_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["count"]), int(match["owner"]) if match["owner"] else None, item.options)

    async def callback(self, interaction: discord.Interaction):
        await press(interaction, self.owner_id, "call", f"{interaction.data['values'][0]}:{self.count}")

class AdvanceView(SafeView):
    """Asks first, because advancing sends every creature away."""
    def __init__(self, cog: "DenCog"):
        super().__init__(timeout=300)
        self.cog = cog

    @discord.ui.button(label="Advance", emoji="⭐", style=discord.ButtonStyle.success)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        try:
            text = await self.cog.advance(interaction)
        except ActionError as e:
            text = str(e)
        await interaction.edit_original_response(content=text, view=None)

class CreaturesView(SafeView):
    """The private collection: what was found in each set, and the button to turn the pet into one."""
    def __init__(self, cog: "DenCog", pet: dict, world: str, tier: int, picked: str = None):
        super().__init__(timeout=600)
        self.cog, self.pet, self.world, self.tier, self.picked = cog, pet, world, tier, picked
        found = set(pet["den"]["found"])
        self.found = [key for key in SETS[world, tier] if key in found]
        self.sets = discord.ui.Select(options=[
            discord.SelectOption(label=f"{WORLDS[w][1]} · tier {t}", value=f"{w}:{t}", emoji=WORLDS[w][0], default=(w, t) == (world, tier), description=f"{len(found & set(keys))} of 10 found")
            for (w, t), keys in SETS.items()
        ])
        self.sets.callback = self.pick_set
        self.add_item(self.sets)
        self.creatures = discord.ui.Select(placeholder="Look at one...", options=[
            discord.SelectOption(label=CREATURES[key].name, value=key, emoji=creature_emojis.get(key), default=key == picked) for key in self.found
        ])
        self.creatures.callback = self.pick_creature
        if self.found:
            self.add_item(self.creatures)
        if picked:
            button = discord.ui.Button(label=f"Turn {pet['name']} into it", emoji="✨", style=discord.ButtonStyle.success, disabled=pet["species"] == picked)
            button.callback = self.transform
            self.add_item(button)

    async def message(self, note: str = "") -> dict:
        emoji, name = WORLDS[self.world]
        lines = []
        for key in SETS[self.world, self.tier]:
            creature = CREATURES[key]
            dot = rules.RARITY[creature.rarity][2]
            lines.append(f"{dot} {icon(key)} **{creature.name}** · {rules.short(rules.each(key))}/s" if key in self.found else f"{dot} ❔ *Not found yet*")
        embed = discord.Embed(title=f"{emoji} {name} · tier {self.tier}", color=discord.Color.purple(), description=f"{note}\n\n{chr(10).join(lines)}".strip())
        embed.set_footer(text=f"⚪ common  🔵 rare  🟡 legendary · A full set makes the den {rules.SET_SPEED:.0%} faster forever")
        files = []
        if self.picked:
            pet = self.pet
            color = pet["forms"].get(self.picked, CREATURES[self.picked].colors[0])
            picture = await asyncio.to_thread(pet_picture, self.picked, color, pets.stage(pet), "happy", None, pet["scene"])
            files.append(discord.File(io.BytesIO(picture), "creature.gif"))
            embed.set_image(url="attachment://creature.gif")
        return {"embed": embed, "view": self, "attachments": files}

    async def pick_set(self, interaction: discord.Interaction):
        world, tier = self.sets.values[0].split(":")
        await interaction.response.defer()
        await self.cog.show_creatures(interaction, world, int(tier))

    async def pick_creature(self, interaction: discord.Interaction):
        await interaction.response.defer()
        await self.cog.show_creatures(interaction, self.world, self.tier, self.creatures.values[0])

    async def transform(self, interaction: discord.Interaction):
        await interaction.response.defer()
        await self.cog.change(interaction, lambda pet, wallet: pets.change_form(pet, self.picked))
        note = f"✨ {self.pet['name']} turned into **{CREATURES[self.picked].name}**! Press Refresh on its card to see it."
        await self.cog.show_creatures(interaction, self.world, self.tier, self.picked, note)

class DenCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.redrawing: set[int] = set()  # Messages that are about to show the latest state anyway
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
            log.exception("Could not prepare the creatures' pictures; the den uses paw prints for the rest until the next restart")

    async def current(self, guild_id: int, owner_id: int) -> dict:
        pet = await self.bot.db.async_get_pet(guild_id, owner_id)
        pets.catch_up(pet, int(time.time()))
        return pet

    async def change(self, interaction: discord.Interaction, work):
        """Runs work(pet, wallet) on the den of whoever clicked, as it is now, and saves it."""
        def visit(pet, wallet):
            pets.catch_up(pet, int(time.time()))
            return work(pet, wallet)
        return await self.bot.db.async_visit_pet(interaction.guild_id, interaction.user.id, visit)

    async def press(self, interaction: discord.Interaction, owner_id: int | None, action: str, arg: str):
        if (interaction.guild_id, owner_id) not in self.bot.pet_owners:
            raise ActionError(pets.OLD_CARD)
        if action != "look" and interaction.user.id != owner_id:
            raise ActionError("❌ This is someone else's den. Use `/den` for your own.")
        if action == "advance":
            pet = await self.current(interaction.guild_id, owner_id)
            if not rules.can_advance(pet["den"]):
                raise ActionError("🔄 You already advanced. Press Refresh to see it.")
            rank = pet["den"]["rank"] + 1
            opens = f" Tier {rules.FIRST_TIERS + rank} opens." if rules.FIRST_TIERS + rank <= rules.TIERS else ""
            prize = " The pet also gets something new to wear or a new place to live." if rank in rules.REWARDS else ""
            await interaction.response.send_message(
                f"⭐ **Advance to {rules.RANKS[rank]}?**\nAll creatures leave and the essence is used up, but you keep every creature you found. Everything gets {rules.RANK_SPEED}× as fast, "
                f"and you earn {rules.RANK_COINS:.0%} more coins.{opens}\nYou get {rules.ADVANCE_COINS * rank:,} 🪙.{prize}\n-# {pet['name']} has to be happy for this.",
                view=AdvanceView(self), ephemeral=True
            )
            return
        if action == "creatures":
            await interaction.response.defer(ephemeral=True, thinking=True)
            await self.show_creatures(interaction, "fog", 1)
            return
        await interaction.response.defer()
        if action == "pat":
            found = await self.change(interaction, lambda pet, wallet: rules.pat(pet["den"], pets.mood(pet)))
            if found:
                await interaction.followup.send(f"🌠 An omen! {interaction.user.mention} found **{rules.short(found)}** 🔮", allowed_mentions=NO_PINGS)
        elif action == "call":
            await self.call(interaction, *arg.split(":"))
        await self.redraw(interaction, owner_id)

    async def call(self, interaction: discord.Interaction, world: str, tier: str, count: str):
        tier = int(tier)

        def work(pet, wallet):
            full = rules.is_full(pet["den"], world, tier)
            came, new = rules.call(pet["den"], world, tier, int(count))
            for key in new:
                pets.unlock(pet, key)
            filled = not full and rules.is_full(pet["den"], world, tier)
            wallet["coins"] += rules.FIND_COINS * tier * len(new) + (rules.SET_COINS * tier if filled else 0)
            return came, new, filled
        came, new, filled = await self.change(interaction, work)
        if new:
            names = "\n".join(f"{rules.RARITY[CREATURES[key].rarity][2]} {icon(key)} **{CREATURES[key].name}**" for key in new)
            await interaction.followup.send(f"✨ You found something new and got {rules.FIND_COINS * tier * len(new):,} 🪙\n{names}", ephemeral=True)
        else:
            counts = {key: came.count(key) for key in came}
            await interaction.followup.send("Moved in: " + ", ".join(f"{icon(key)} {CREATURES[key].name}{f' ×{n}' if n > 1 else ''}" for key, n in counts.items()), ephemeral=True)
        if filled:
            await interaction.followup.send(
                f"📖 **{interaction.user.mention} completed {WORLDS[world][1]}, tier {tier}!** Their den is {rules.SET_SPEED:.0%} faster forever, and they got {rules.SET_COINS * tier:,} 🪙",
                allowed_mentions=NO_PINGS
            )

    async def show_creatures(self, interaction: discord.Interaction, world: str, tier: int, picked: str = None, note: str = ""):
        view = CreaturesView(self, await self.current(interaction.guild_id, interaction.user.id), world, tier, picked)
        await interaction.edit_original_response(**await view.message(note))

    async def redraw(self, interaction: discord.Interaction, owner_id: int):
        """Shows the latest state. Clicks that come in while waiting are part of the same drawing."""
        message_id = interaction.message.id
        if message_id in self.redrawing:
            return
        self.redrawing.add(message_id)
        try:
            await asyncio.sleep(REDRAW_SECONDS)
        finally:
            self.redrawing.discard(message_id)
        await interaction.edit_original_response(view=build_card(await self.current(interaction.guild_id, owner_id), owner_id), allowed_mentions=NO_PINGS)

    async def advance(self, interaction: discord.Interaction) -> str:
        def work(pet, wallet):
            rules.advance(pet["den"], pets.mood(pet))
            rank = pet["den"]["rank"]
            wallet["coins"] += rules.ADVANCE_COINS * rank
            if (prize := rules.REWARDS.get(rank)) and prize not in pet["owned"]:
                pet["owned"].append(prize)
            return rank, pet["name"]
        rank, name = await self.change(interaction, work)
        prize = f"\n🎁 There's something new in `/shop` for {name}." if rank in rules.REWARDS else ""
        await interaction.followup.send(
            f"⭐ **{interaction.user.mention} and {name} advanced to {rules.RANKS[rank]}!** Their den is {rules.RANK_SPEED}× as fast now, and they got {rules.ADVANCE_COINS * rank:,} 🪙{prize}",
            allowed_mentions=NO_PINGS
        )
        return "✅ Done. Use `/den` to start again."

    async def open_den(self, interaction: discord.Interaction):
        """Posts the card as a new message."""
        await interaction.response.defer(thinking=True)
        owner_id = interaction.user.id
        await interaction.followup.send(view=build_card(await self.current(interaction.guild_id, owner_id), owner_id), allowed_mentions=NO_PINGS)

    @app_commands.command(name="den", description="Your own idle game: pat your pet, find 200 creatures and gather essence, even while you're away.")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    async def den(self, interaction: discord.Interaction):
        if (interaction.guild_id, interaction.user.id) not in self.bot.pet_owners:
            await interaction.response.send_message(pets.NO_PET, ephemeral=True)
            return
        await self.open_den(interaction)

async def setup(bot):
    bot.add_dynamic_items(DenButton, DenMenu)
    await bot.add_cog(DenCog(bot))
