import asyncio
import logging
import time
import discord
from discord import app_commands
from discord.ext import commands
from cogs import pet as pets
from cogs import pet_den as rules
from cogs.live import ActionError
from cogs.pet_art import portrait
from cogs.utils import SafeView, explain_error, respond

log = logging.getLogger("bot.den")

REDRAW_SECONDS = 1.5  # Pats count right away, but Discord would refuse a new drawing for each of them
EMOJI_PREFIX = "den1_"
NO_PINGS = discord.AllowedMentions.none()
creature_emojis: dict[str, discord.Emoji] = {}  # Small pictures of the creatures. Stays empty until every one is uploaded

async def upload_creature_emojis(bot):
    """Finds the creatures' pictures on the bot's Discord application, and uploads any that are missing."""
    found = {emoji.name: emoji for emoji in await bot.fetch_application_emojis()}
    for species in rules.CREATURES:
        name = EMOJI_PREFIX + species
        if name not in found:
            found[name] = await bot.create_application_emoji(name=name, image=portrait(species))
    creature_emojis.update({species: found[EMOJI_PREFIX + species] for species in rules.CREATURES})

def icon(species: str) -> str:
    return str(creature_emojis.get(species, "🐾"))

# --- The card ---

def build_card(pet: dict) -> discord.ui.LayoutView:
    """Call catch_up() first."""
    from cogs.polls import draw_bar  # See build_card() in cogs/pet.py
    ui, den, feeling = discord.ui, pet["den"], pets.mood(pet)
    card = ui.Container(accent_color=discord.Color.purple())
    speed = {"happy": f"💛 {pet['name']} is happy, so everything is 50% faster", "okay": f"🙂 {pet['name']} is okay. A happy pet makes this 50% faster",
             "sad": f"💧 {pet['name']} is sad, so everything is half as fast"}[feeling]
    text = ui.TextDisplay(
        f"## 🔮 {pet['name']}'s den\n-# {rules.RANKS[den['rank']]}{f' · {rules.boost(den):,}× faster' if den['rank'] else ''}\n"
        f"# {rules.short(den['essence'])} essence\n"
        f"**{rules.short(rules.speed(den, feeling))}** a second · **{rules.short(rules.pat_value(den, feeling))}** for each pat\n-# {speed}"
    )
    if emoji := creature_emojis.get(pet["species"]):
        card.add_item(ui.Section(text, accessory=ui.Thumbnail(emoji.url)))
    else:
        card.add_item(text)
    card.add_item(ui.Separator())

    here = [
        f"{icon(species)} **{count}** {name} · {rules.short(each * count * rules.boost(den) * rules.MOOD_SPEED[feeling])}/s"
        for species, (name, _, each) in rules.CREATURES.items() if (count := den["creatures"].get(species))
    ]
    card.add_item(ui.TextDisplay("\n".join(here) or "Nobody lives here yet. Pat the pet to gather essence, then invite the first creature."))
    needed = rules.goal(den)
    if needed:
        share = min(1, den["total"] / needed)
        card.add_item(ui.TextDisplay(f"⭐ **{rules.short(den['total'])} / {rules.short(needed)}** until {rules.RANKS[den['rank'] + 1]}\n{draw_bar(share, 4)}"))
    if den["pats"]:
        best = sorted(den["pats"].items(), key=lambda item: -item[1])[:3]
        card.add_item(ui.TextDisplay("-# Most pats: " + " · ".join(f"<@{user_id}> {count:,}" for user_id, count in best)))

    options = []
    for species in rules.known(den):
        name, _, each = rules.CREATURES[species]
        new = " · New form for the pet" if species not in pet["forms"] else ""
        for count in (1, 10):
            cost = rules.price(den, species, count)
            if count == 1 or den["essence"] >= cost:
                options.append(discord.SelectOption(
                    label=f"{name} ×{count}" if count > 1 else name, value=f"{species}:{count}", emoji=creature_emojis.get(species),
                    description=f"{'✅' if den['essence'] >= cost else '🔒'} {rules.short(cost)} essence · {rules.short(each * count * rules.boost(den))}/s{new}"
                ))
    menu = ui.ActionRow()
    menu.add_item(DenMenu(options))
    card.add_item(menu)
    row = ui.ActionRow()
    row.add_item(DenButton("pat", label="Pat", emoji="🖐️", style=discord.ButtonStyle.primary))
    if needed and den["total"] >= needed:
        row.add_item(DenButton("advance", emoji="⭐", style=discord.ButtonStyle.success))
    row.add_item(DenButton("look", label="Refresh", emoji="🔄"))
    card.add_item(row)
    view = ui.LayoutView(timeout=None)
    view.add_item(card)
    return view

async def press(interaction: discord.Interaction, action: str, arg: str = ""):
    try:
        await interaction.client.get_cog("DenCog").press(interaction, action, arg)
    except ActionError as e:
        await respond(interaction, str(e))
    except Exception as e:
        log.error("Error with den action %s", action, exc_info=e)
        await respond(interaction, explain_error(e))

# Like the pet's buttons, these belong to the server they are pressed in

class DenButton(discord.ui.DynamicItem[discord.ui.Button], template=r"serverden:(?P<action>[a-z]+)"):
    def __init__(self, action: str, *, label: str = None, emoji=None, style=discord.ButtonStyle.secondary):
        super().__init__(discord.ui.Button(label=label or action.title(), emoji=emoji, style=style, custom_id=f"serverden:{action}"))
        self.action = action

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["action"])

    async def callback(self, interaction: discord.Interaction):
        await press(interaction, self.action)

class DenMenu(discord.ui.DynamicItem[discord.ui.Select], template=r"serverdenmenu"):
    def __init__(self, options: list[discord.SelectOption]):
        super().__init__(discord.ui.Select(placeholder="Invite a creature...", options=options, custom_id="serverdenmenu"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(item.options)

    async def callback(self, interaction: discord.Interaction):
        await press(interaction, "invite", interaction.data["values"][0])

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
            log.exception("Could not prepare the creatures' pictures; the den uses paw prints until the next restart")

    async def current(self, guild_id: int) -> dict:
        pet = await self.bot.db.async_get_pet(guild_id)
        pets.catch_up(pet, int(time.time()))
        return pet

    async def change(self, interaction: discord.Interaction, work):
        """Runs work(pet) on the den as it is now, and saves it."""
        def visit(pet, wallet):
            pets.catch_up(pet, int(time.time()))
            return work(pet)
        return await self.bot.db.async_visit_pet(interaction.guild_id, interaction.user.id, visit)

    async def press(self, interaction: discord.Interaction, action: str, arg: str):
        if interaction.guild_id not in self.bot.pet_guilds:
            raise ActionError(pets.NO_PET)
        if action == "advance":
            pet = await self.current(interaction.guild_id)
            if (rules.goal(pet["den"]) or float("inf")) > pet["den"]["total"]:
                raise ActionError("🔄 Someone already advanced. Press Refresh to see it.")
            rank = pet["den"]["rank"] + 1
            await interaction.response.send_message(
                f"⭐ **Advance to {rules.RANKS[rank]}?**\nAll creatures leave and the essence is used up. From then on everything is {rules.RANK_SPEED}× as fast, "
                f"and everyone earns {rules.RANK_COINS:.0%} more coins.\nEveryone who patted the pet gets {rules.ADVANCE_COINS} 🪙, and it keeps all its forms.",
                view=AdvanceView(self), ephemeral=True
            )
            return
        await interaction.response.defer()
        if action == "pat":
            found = await self.change(interaction, lambda pet: rules.pat(pet["den"], pets.mood(pet), interaction.user.id))
            if found:
                await interaction.followup.send(f"🌠 An omen! {interaction.user.mention} found **{rules.short(found)}** 🔮", allowed_mentions=NO_PINGS)
        elif action == "invite":
            await self.invite(interaction, *arg.split(":"))
        await self.redraw(interaction)

    async def invite(self, interaction: discord.Interaction, species: str, count: str):
        def work(pet):
            rules.invite(pet["den"], species, int(count))
            return pets.unlock(pet, species), pet["name"]
        new, name = await self.change(interaction, work)
        if new:
            await interaction.followup.send(
                f"{icon(species)} {interaction.user.mention} invited the first **{rules.CREATURES[species][0]}**! {name} can turn into one now, in `/shop`.",
                allowed_mentions=NO_PINGS
            )

    async def redraw(self, interaction: discord.Interaction):
        """Shows the latest state. Clicks that come in while waiting are part of the same drawing."""
        message_id = interaction.message.id
        if message_id in self.redrawing:
            return
        self.redrawing.add(message_id)
        try:
            await asyncio.sleep(REDRAW_SECONDS)
        finally:
            self.redrawing.discard(message_id)
        await interaction.edit_original_response(view=build_card(await self.current(interaction.guild_id)), allowed_mentions=NO_PINGS)

    async def advance(self, interaction: discord.Interaction) -> str:
        helpers, rank, name = await self.change(interaction, lambda pet: (rules.advance(pet["den"]), pet["den"]["rank"], pet["name"]))
        await self.bot.db.async_add_coins(interaction.guild_id, helpers, rules.ADVANCE_COINS)
        await interaction.followup.send(
            f"⭐ **{name}'s den advanced to {rules.RANKS[rank]}!** Everything is {rules.RANK_SPEED}× as fast now, and everyone who helped got {rules.ADVANCE_COINS} 🪙",
            allowed_mentions=NO_PINGS
        )
        return "✅ Done. Use `/den` to start again."

    async def open_den(self, interaction: discord.Interaction):
        """Posts the card as a new message."""
        await interaction.response.defer(thinking=True)
        await interaction.followup.send(view=build_card(await self.current(interaction.guild_id)), allowed_mentions=NO_PINGS)

    @app_commands.command(name="den", description="An idle game: pat the pet, invite creatures and gather essence together, even while you're away.")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    async def den(self, interaction: discord.Interaction):
        if interaction.guild_id not in self.bot.pet_guilds:
            await interaction.response.send_message(pets.NO_PET, ephemeral=True)
            return
        await self.open_den(interaction)

async def setup(bot):
    bot.add_dynamic_items(DenButton, DenMenu)
    await bot.add_cog(DenCog(bot))
