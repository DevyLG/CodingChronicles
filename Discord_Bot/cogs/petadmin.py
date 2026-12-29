import time
import discord
from discord import app_commands
from discord.ext import commands
from cogs import pet as pets
from cogs import pet_adventure as rules
from cogs.economy import HATS, SCENES
from cogs.live import ActionError
from cogs.logs import log_mod_action
from cogs.pet_creatures import CREATURES
from cogs.utils import SafeView, check_is_dev

NO_PINGS = discord.AllowedMentions.none()
NOBODY = "nothing"  # Takes a hat off
Level = app_commands.Range[int, 1, rules.MAX_LEVEL]
Stars = app_commands.Range[int, 0, rules.MAX_STARS]

def find_creature(text: str) -> str:
    """Discord sends the key of what was picked from the list, but people can also type a name themselves."""
    wanted = text.strip().lower()
    for key, creature in CREATURES.items():
        if wanted in (key, creature.name.lower()):
            return key
    raise ActionError("❌ I don't know that pet. Pick one from the list that shows up while you type.")

def check_color(key: str, color: str | None):
    if color and color not in CREATURES[key].colors:
        raise ActionError(f"❌ {CREATURES[key].name} comes in {', '.join(CREATURES[key].colors)}.")

def describe(state: dict, key: str) -> str:
    level, stars, _ = state["pets"][key]
    return f"**{CREATURES[key].name}** (level {level} {rules.STAGES[rules.stage(state, key)][0]}{', ' + '⭐' * stars if stars else ''})"

class ResetView(SafeView):
    def __init__(self, cog: "PetAdminCog", member: discord.abc.User):
        super().__init__(timeout=300)
        self.cog, self.member = cog, member

    @discord.ui.button(label="Yes, remove all their pets", emoji="🗑️", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        if self.member.id in self.cog.bot.pet_owners:  # Not for a second click
            await self.cog.bot.remove_pets(self.member.id)
            await self.cog.note(interaction, "🗑️ Pets Reset", self.member)
        await interaction.edit_original_response(content=f"✅ {self.member.mention} starts over with a random pet when they use `/pet`.", view=None, allowed_mentions=NO_PINGS)

class PetAdminCog(commands.Cog):
    """Only for the developer: pets are the same in every server, so a change in one counts in all of them."""
    petadmin = app_commands.Group(
        name="petadmin", description="Give, edit and take away pets. Only for the bot's developer.",
        allowed_installs=app_commands.AppInstallationType(guild=True, user=True),
        allowed_contexts=app_commands.AppCommandContext(guild=True, dm_channel=True, private_channel=True)
    )

    def __init__(self, bot):
        self.bot = bot

    async def note(self, interaction: discord.Interaction, title: str, member: discord.abc.User, **fields):
        """In the log channel, if this is one of the bot's servers."""
        if interaction.guild_id and self.bot.get_guild(interaction.guild_id):
            await log_mod_action(interaction, title, Member=member.mention, **fields)

    async def change(self, member: discord.abc.User, work):
        """Runs work(state) on someone's pets as they are now, and saves it."""
        if member.id not in self.bot.pet_owners:
            raise ActionError(f"🥚 {member.mention} doesn't have a pet yet.")

        def visit(state, wallet):
            pets.catch_up(state, int(time.time()))
            return work(state)
        return await self.bot.db.async_visit_pet(member.id, visit)

    # --- What shows up while typing ---

    async def every_pet(self, interaction: discord.Interaction, current: str):
        return [app_commands.Choice(name=f"{rules.RARITY[creature.rarity][3]} {creature.name}", value=key) for key, creature in CREATURES.items() if current.lower() in creature.name.lower()][:25]

    async def their_pets(self, interaction: discord.Interaction, current: str):
        member = getattr(interaction.namespace, "member", None)
        state = await self.bot.db.async_get_pet(member.id) if member and interaction.user.id == self.bot.dev_id else None
        return [app_commands.Choice(name=f"{CREATURES[key].name} · level {level}", value=key) for key, (level, *_) in (state or {"pets": {}})["pets"].items() if current.lower() in CREATURES[key].name.lower()][:25]

    async def its_colors(self, interaction: discord.Interaction, current: str):
        member, chosen = getattr(interaction.namespace, "member", None), getattr(interaction.namespace, "pet", None)
        if not chosen and member and interaction.user.id == self.bot.dev_id:
            chosen = (await self.bot.db.async_get_pet(member.id) or {}).get("species")
        colors = CREATURES[chosen].colors if chosen in CREATURES else ()
        return [app_commands.Choice(name=color.title(), value=color) for color in colors if current.lower() in color]

    # --- Commands ---

    @petadmin.command(name="give", description="Gives someone a pet. If they have none yet, it becomes their first one.")
    @app_commands.describe(member="Who gets it", pet="Type a part of its name", level="Its level, 1 if you leave it out", stars="Its stars, 0 if you leave it out", color="Its color, random if you leave it out")
    @app_commands.autocomplete(pet=every_pet, color=its_colors)
    @check_is_dev()
    async def give(self, interaction: discord.Interaction, member: discord.User, pet: str, level: Level = 1, stars: Stars = 0, color: str = None):
        key = find_creature(pet)
        check_color(key, color)
        if member.bot:
            raise ActionError("❌ Bots can't have pets.")
        await interaction.response.defer()

        def work(state):
            if key in state["pets"]:
                raise ActionError(f"❌ {member.mention} already has {describe(state, key)}. Change it with `/petadmin edit`.")
            rules.receive(state, key, level, stars, color)
            return describe(state, key)
        first = pets.new_pet(CREATURES[key].name[:pets.NAME_LENGTH], int(time.time()), key)
        rules.receive(first, key, level, stars, color)
        if member.id not in self.bot.pet_owners and await self.bot.hatch_pet(member.id, first):
            given, where = describe(first, key), "It's their first pet! See it with `/pet`."
        else:
            given, where = await self.change(member, work), "Find it under **Pets** in `/adventure`."
        await self.note(interaction, "🐾 Pet Given", member, Pet=given)
        await interaction.followup.send(f"🎉 {member.mention} got {given}! {where}", allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=[member]))

    @petadmin.command(name="edit", description="Changes someone's pet: its level, stars, color and more.")
    @app_commands.describe(
        member="Whose pet", pet="Which one. Their main pet if you leave it out", level="Its new level. Its stage follows", stars="Its new stars", color="Its new color",
        main="Makes it their main pet", name="A new name for their main pet", hat="What their main pet wears", scene="Where their main pet lives"
    )
    @app_commands.autocomplete(pet=their_pets, color=its_colors)
    @app_commands.choices(
        hat=[app_commands.Choice(name="No hat", value=NOBODY), *(app_commands.Choice(name=name, value=key) for key, (_, name, *_) in HATS.items())],
        scene=[app_commands.Choice(name=name, value=key) for key, (_, name, *_) in SCENES.items()]
    )
    @check_is_dev()
    async def edit(self, interaction: discord.Interaction, member: discord.User, pet: str = None, level: Level = None, stars: Stars = None, color: str = None,
                   main: bool = False, name: app_commands.Range[str, 1, pets.NAME_LENGTH] = None, hat: str = None, scene: str = None):
        if (level, stars, color, name, hat, scene) == (None,) * 6 and not main:
            raise ActionError("❌ Pick what to change too, like `level` or `stars`.")
        chosen = find_creature(pet) if pet else None
        if name:
            name = self.bot.get_cog("PetCog").allowed_name(interaction, name)
        await interaction.response.defer(ephemeral=True)

        def work(state):
            key = chosen or state["species"]
            if key not in state["pets"]:
                raise ActionError(f"❌ {member.mention} doesn't have {CREATURES[key].name}. Give it with `/petadmin give`.")
            check_color(key, color)
            rules.edit(state, key, level, stars, color)
            if main:
                rules.lead(state, key)
            if name:
                state["name"] = name
            if hat:
                state["hat"] = None if hat == NOBODY else hat
            if scene:
                state["scene"] = scene
            state["owned"] += [thing for thing in (state["hat"], state["scene"]) if thing and thing not in state["owned"]]
            extras = [text for wanted, text in (
                (main, "It's their main pet now."), (name, f"Their main pet is called **{state['name']}** now."), (hat, "Their main pet's hat changed."), (scene, "Their main pet lives somewhere else now.")
            ) if wanted]
            rules.explore_further(state)
            return " ".join([f"{describe(state, key)}.", *extras])
        changed = await self.change(member, work)
        await self.note(interaction, "✏️ Pet Edited", member, Pet=changed)
        await interaction.followup.send(f"✅ {member.mention} has {changed}", ephemeral=True, allowed_mentions=NO_PINGS)

    @petadmin.command(name="take", description="Takes one pet away from someone.")
    @app_commands.describe(member="Whose pet", pet="Which one")
    @app_commands.autocomplete(pet=their_pets)
    @check_is_dev()
    async def take(self, interaction: discord.Interaction, member: discord.User, pet: str):
        key = find_creature(pet)
        await interaction.response.defer(ephemeral=True)

        def work(state):
            rules.take_away(state, key)
            return CREATURES[state["species"]].name
        leader = await self.change(member, work)
        await self.note(interaction, "🐾 Pet Taken Away", member, Pet=CREATURES[key].name)
        await interaction.followup.send(f"✅ {member.mention} doesn't have **{CREATURES[key].name}** anymore. Their main pet is {leader}.", ephemeral=True, allowed_mentions=NO_PINGS)

    @petadmin.command(name="coins", description="Gives someone coins, or takes some away.")
    @app_commands.describe(member="Whose coins", amount="How many. A minus takes them away")
    @check_is_dev()
    async def coins(self, interaction: discord.Interaction, member: discord.User, amount: app_commands.Range[int, -1_000_000, 1_000_000]):
        if member.id not in self.bot.pet_owners:
            raise ActionError(f"🥚 {member.mention} doesn't have a pet yet.")
        await interaction.response.defer(ephemeral=True)

        def work(state, wallet):
            wallet["coins"] = max(0, wallet["coins"] + amount)
            return wallet["coins"]
        left = await self.bot.db.async_visit_pet(member.id, work)
        await self.note(interaction, "🪙 Coins Changed", member, Change=f"{amount:+,}", Now=f"{left:,}")
        await interaction.followup.send(f"✅ {member.mention} has {left:,} 🪙 now.", ephemeral=True, allowed_mentions=NO_PINGS)

    @petadmin.command(name="reset", description="Removes all of someone's pets, so they start over with a random one.")
    @app_commands.describe(member="Who starts over")
    @check_is_dev()
    async def reset(self, interaction: discord.Interaction, member: discord.User):
        if member.id not in self.bot.pet_owners:
            raise ActionError(f"🥚 {member.mention} doesn't have a pet yet.")
        await interaction.response.send_message(
            f"Remove **every pet** of {member.mention}, with their levels, rank, materials, crates, hats and scenes? They keep their coins and their guild. This can't be undone.",
            view=ResetView(self, member), ephemeral=True, allowed_mentions=NO_PINGS
        )

async def setup(bot):
    await bot.add_cog(PetAdminCog(bot))
