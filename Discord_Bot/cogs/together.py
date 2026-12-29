"""What two people do with their pets: trading, friendly battles and trips together."""
import asyncio
import io
import time
import discord
from discord import app_commands
from discord.ext import commands
from cogs import pet as pets
from cogs import pet_adventure as rules
from cogs import pet_play as play
from cogs.adventure import icon
from cogs.live import ActionError, ActionView
from cogs.pet_art import battle_picture
from cogs.pet_creatures import CREATURES, WORLDS as GROUPS
from cogs.pet_play import find_creature

NO_PINGS = discord.AllowedMentions.none()
ASK_LASTS = 900  # How long someone can say yes

class AskView(ActionView):
    """A question for one person. Either of the two can call it off."""
    def __init__(self, asker: discord.abc.User, asked: discord.abc.User, yes: str, emoji: str, work):
        super().__init__(timeout=ASK_LASTS)
        self.asker, self.asked, self.work = asker, asked, work
        self.accept.label, self.accept.emoji = yes, emoji

    @discord.ui.button(style=discord.ButtonStyle.success, label="Yes")
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.asked.id:
            raise ActionError(f"❌ This is for {self.asked.mention}.")
        await interaction.response.defer()
        work, self.work = self.work, None
        if not work:
            return
        try:
            message = await work()
        except ActionError as e:
            self.work = work  # They can try again, for example after they opened their backpack
            raise e
        self.stop()
        await interaction.edit_original_response(**({"view": None, "allowed_mentions": NO_PINGS} | message))

    @discord.ui.button(style=discord.ButtonStyle.secondary, label="No thanks")
    async def refuse(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id not in (self.asker.id, self.asked.id):
            raise ActionError(f"❌ This is for {self.asked.mention}.")
        if not self.work:
            return await interaction.response.defer()
        self.work = None
        self.stop()
        await interaction.response.edit_message(content=f"❌ {interaction.user.mention} called it off.", embed=None, view=None, allowed_mentions=NO_PINGS)

class CollectView(ActionView):
    def __init__(self, cog: "TogetherCog"):
        super().__init__(timeout=900)
        self.cog = cog

    @discord.ui.button(label="Collect", emoji="🎁", style=discord.ButtonStyle.success)
    async def collect(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        found, news = await self.cog.bot.get_cog("AdventureCog").change(interaction, lambda state, wallet: play.coop_collect(state, wallet, int(time.time())))
        await interaction.edit_original_response(content="🎉 Your team is back from the trip with:\n" + "\n".join(found) + news, view=None)

class TogetherCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def check_friend(self, interaction: discord.Interaction, member: discord.abc.User):
        if interaction.user.id not in self.bot.pet_owners:
            raise ActionError(pets.NO_PET)
        if member.id == interaction.user.id:
            raise ActionError("❌ Pick a friend, not yourself.")
        if member.id not in self.bot.pet_owners:
            raise ActionError(f"🥚 {member.mention} doesn't have a pet yet.")

    async def visit_both(self, one: int, two: int, work, payer_id: int = None):
        """Runs work(both pets as they are now, the payer's wallet) and saves it."""
        def visit(states, wallet):
            if len(states) < 2:
                raise ActionError("❌ One of you doesn't have pets anymore.")
            for state in states.values():
                pets.catch_up(state, int(time.time()))
            return work(states, wallet)
        return await self.bot.db.async_visit_pets([one, two], visit, payer_id)

    async def ask(self, interaction: discord.Interaction, member: discord.abc.User, text: str, view: AskView):
        await interaction.followup.send(text, view=view, allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=[member]))

    # --- Trading ---

    async def extras_of(self, user_id: int, current: str) -> list[app_commands.Choice]:
        state = await self.bot.db.async_get_pet(user_id) or {}
        return [
            app_commands.Choice(name=f"{rules.RARITY[CREATURES[key].rarity][3]} {CREATURES[key].name} · {count} extra", value=key)
            for key, count in state.get("copies", {}).items() if current.lower() in CREATURES[key].name.lower()
        ][:25]

    async def my_extras(self, interaction: discord.Interaction, current: str):
        return await self.extras_of(interaction.user.id, current)

    async def their_extras(self, interaction: discord.Interaction, current: str):
        member = getattr(interaction.namespace, "member", None)
        return await self.extras_of(member.id, current) if member else []

    @app_commands.command(name="trade", description="Offer a friend one of your extra pets, for one of theirs, for coins or as a gift.")
    @app_commands.describe(member="Who to trade with", give="One of your extra pets", want="One of their extra pets", coins="How many coins you want for it")
    @app_commands.autocomplete(give=my_extras, want=their_extras)
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def trade(self, interaction: discord.Interaction, member: discord.User, give: str, want: str = None, coins: app_commands.Range[int, 0, 100_000] = 0):
        self.check_friend(interaction, member)
        give, want = find_creature(give), find_creature(want) if want else None
        await interaction.response.defer()
        user, names = interaction.user, (interaction.user.mention, member.mention)
        mine, theirs = await self.bot.db.async_get_pet(user.id), await self.bot.db.async_get_pet(member.id)
        for state in (mine, theirs):
            pets.catch_up(state, int(time.time()))
        if problem := play.trade_problem(mine, theirs, give, *names) or (want and play.trade_problem(theirs, mine, want, *names[::-1])):
            raise ActionError(problem)

        async def work() -> dict:
            def swap(states, wallet):
                if coins:
                    pets.spend(wallet, coins)
                play.trade(states[user.id], states[member.id], give, want, names, int(time.time()))
            await self.visit_both(user.id, member.id, swap, member.id)
            if coins:
                await self.bot.db.async_add_coins([user.id], coins)
            return {"content": f"🤝 **Traded!** {member.mention} got {shown(give)}{f', and {user.mention} got {price}' if price else ' as a gift'}."}
        price = " and ".join([*([shown(want)] if want else []), *([f"{coins:,} 🪙"] if coins else [])])
        text = f"🤝 {member.mention}, {user.mention} offers you {shown(give)}" + (f" for {price}." if price else " as a gift! 🎁")
        await self.ask(interaction, member, text, AskView(user, member, "Trade" if price else "Take it", "🤝", work))

    # --- Battles ---

    @app_commands.command(name="battle", description="Challenge a friend's team to a friendly fight. Nobody loses anything.")
    @app_commands.describe(member="Who to fight")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def battle(self, interaction: discord.Interaction, member: discord.User):
        self.check_friend(interaction, member)
        await interaction.response.defer()
        user = interaction.user

        async def work() -> dict:
            def fight(states, wallet):
                one, two = states[user.id], states[member.id]
                won, story = play.battle(one, two)
                return won, story, [play.battle_result(state, won == place, int(time.time())) for place, state in enumerate((one, two))], [
                    (state["name"], state["species"], state["pets"][state["species"]][2], rules.stage(state, state["species"])) for state in (one, two)
                ]
            won, story, coins, leads = await self.visit_both(user.id, member.id, fight)
            people = (user, member)
            for person, amount in zip(people, coins):
                if amount:
                    await self.bot.db.async_add_coins([person.id], amount)
            picture = await asyncio.to_thread(battle_picture, leads[0][1:], leads[1][1:], 1 + int(time.time()) % len(rules.WORLDS))
            shown_story = story if len(story) <= 14 else [*story[:5], f"-# ... {len(story) - 12} more hits ...", *story[-7:]]
            embed = discord.Embed(title=f"⚔️ {leads[0][0]} against {leads[1][0]}", color=discord.Color.red(), description="\n".join(shown_story))
            embed.add_field(name="🏆 Winner", value=f"{people[won].mention} and **{leads[won][0]}**!" + (f" +{coins[won]} 🪙" if coins[won] else "") + (f"\n-# {people[1 - won].mention} gets {coins[1 - won]} 🪙 for trying." if coins[1 - won] else ""))
            embed.set_footer(text=f"🔵 {user.display_name} · 🔴 {member.display_name} · The first {play.PAID_BATTLES} battles a day give coins")
            embed.set_image(url="attachment://battle.gif")
            return {"content": None, "embed": embed, "attachments": [discord.File(io.BytesIO(picture), "battle.gif")]}
        groups = ", ".join(f"{GROUPS[one][0]} beats {GROUPS[other][0]}" for one, other in play.BEATS.items())
        await self.ask(interaction, member, f"⚔️ {member.mention}, {user.mention} challenges your team to a battle!\n-# {groups}. Nobody loses anything.", AskView(user, member, "Fight", "⚔️", work))

    # --- Trips together ---

    @app_commands.command(name="coop", description="Go on a trip with a friend's team, or collect what you found together.")
    @app_commands.describe(member="Who to go with. Leave it empty to see your trip")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def coop(self, interaction: discord.Interaction, member: discord.User = None):
        now, user = int(time.time()), interaction.user
        if not member:
            if user.id not in self.bot.pet_owners:
                raise ActionError(pets.NO_PET)
            await interaction.response.defer(ephemeral=True)
            trip = (await self.bot.db.async_get_pet(user.id)).get("coop")
            if not trip or trip["done"]:
                raise ActionError("🧭 You have no trip right now. Pick a friend with `/coop member:` to start one.")
            ready = trip["ends"] <= now
            text = f"🎉 Your trip with <@{trip['with']}> is over!" if ready else f"🧭 You're on a trip with <@{trip['with']}>. Your teams are back <t:{trip['ends']}:R>."
            await interaction.followup.send(text, **({"view": CollectView(self)} if ready else {}), ephemeral=True, allowed_mentions=NO_PINGS)
            return
        self.check_friend(interaction, member)
        await interaction.response.defer()

        def check(states):
            for person in (user, member):
                if problem := play.coop_problem(states[person.id], int(time.time()), person.mention):
                    raise ActionError(problem)
        await self.visit_both(user.id, member.id, lambda states, wallet: check(states))

        async def work() -> dict:
            def start(states, wallet):
                check(states)
                play.coop_start(states, user.id, member.id, int(time.time()))
                return states[user.id]["coop"]
            trip = await self.visit_both(user.id, member.id, start)
            return {"content": f"🧭 {user.mention} and {member.mention} sent their teams on a trip together!{' Their main pets are from different groups, so they find 25% more.' if trip['mixed'] else ''}\nThey're back <t:{trip['ends']}:R>. Both of you can collect with `/coop` then."}
        await self.ask(
            interaction, member, f"🧭 {member.mention}, {user.mention} wants to go on a trip with your team! It takes {play.COOP_LASTS // 3600} hours, and both of you get materials, an egg and maybe a crate.\n-# Your normal adventure keeps going.",
            AskView(user, member, "Let's go", "🧭", work)
        )

def shown(key: str) -> str:
    return f"{rules.RARITY[CREATURES[key].rarity][3]} {icon(key)} **{CREATURES[key].name}**"

async def setup(bot):
    await bot.add_cog(TogetherCog(bot))
