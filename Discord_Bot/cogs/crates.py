import logging
import time
import discord
from discord import app_commands
from discord.ext import commands
from cogs import pet as pets
from cogs import pet_adventure as rules
from cogs import pet_rewards as rewards
from cogs.live import ActionError
from cogs.logs import log_mod_action
from cogs.utils import SafeView, check_is_dev

log = logging.getLogger("bot.crates")

NO_PINGS = discord.AllowedMentions.none()

# --- Private screens. The first argument is the AdventureCog, which changes the pets of whoever clicked ---

class ExploreView(SafeView):
    """An event with a choice. It waits in the saved state too, so Explore shows it again if this message is gone."""
    def __init__(self, cog, event: str):
        super().__init__(timeout=900)
        self.cog, self.event = cog, event
        for index, (label, _) in enumerate(rewards.EVENTS[event][2]):
            price = rewards.EVENT_PRICES.get((event, index))
            button = discord.ui.Button(label=label + (f" ({price})" if price else ""), style=discord.ButtonStyle.secondary if index else discord.ButtonStyle.primary)
            button.callback = lambda interaction, index=index: self.choose(interaction, index)
            self.add_item(button)

    def message(self, state: dict) -> dict:
        emoji, story, _ = rewards.EVENTS[self.event]
        return {"content": f"{emoji} {rewards.tell(state, story)}\n**What do you do?**", "view": self}

    async def choose(self, interaction: discord.Interaction, index: int):
        await interaction.response.defer()
        try:
            text, news = await self.cog.change(interaction, lambda state, wallet: rewards.choose(state, wallet, self.event, index))
        except ActionError as e:
            await interaction.followup.send(str(e), ephemeral=True)
            return
        await interaction.edit_original_response(content=text + news, view=None)

class CratesView(SafeView):
    """Crates to open and boosters to use."""
    def __init__(self, cog, state: dict):
        super().__init__(timeout=900)
        self.cog, self.state = cog, state
        for kind, (emoji, name, *_) in rewards.CRATES.items():
            if count := state["crates"].get(kind):
                self.button(f"Open {name.lower()} ({count})", emoji, discord.ButtonStyle.success, lambda state, wallet, kind=kind: "You opened a " + rewards.open_crate(state, wallet, kind))
        for kind, (emoji, name, what) in rewards.BOOSTERS.items():
            if count := state["boosters"].get(kind):
                self.button(f"Use {name.lower()} ({count})", emoji, discord.ButtonStyle.primary, lambda state, wallet, kind=kind: self.use(state, kind))

    def button(self, label: str, emoji: str, style: discord.ButtonStyle, work):
        async def click(interaction: discord.Interaction):
            await interaction.response.defer()
            try:
                note, news = await self.cog.change(interaction, work)
                note += news
            except ActionError as e:
                note = str(e)
            state = await self.cog.current(interaction.user.id)
            await interaction.edit_original_response(**CratesView(self.cog, state).message(note))
        item = discord.ui.Button(label=label, emoji=emoji, style=style)
        item.callback = click
        self.add_item(item)

    def use(self, state: dict, kind: str) -> str:
        until = rewards.use_booster(state, kind, int(time.time()))
        return f"{rewards.name_of(kind)} works until <t:{until}:t>."

    def message(self, note: str = "") -> dict:
        embed = discord.Embed(title="📦 Crates and boosters", color=discord.Color.gold(), description=note or None)
        embed.add_field(name="Crates", inline=False, value="\n".join(
            f"{rewards.name_of(kind)} · you have {self.state['crates'].get(kind, 0)}" for kind in rewards.CRATES
        ) + "\n-# Coins and materials, and with some luck eggs and boosters.")
        embed.add_field(name="Boosters", inline=False, value="\n".join(
            f"{rewards.name_of(kind)} · you have {self.state['boosters'].get(kind, 0)}" + (f" · works until <t:{until}:t>" if (until := self.state["boosts"].get(kind, 0)) > self.state["at"] else "") + f"\n-# {what}"
            for kind, (_, _, what) in rewards.BOOSTERS.items()
        ))
        embed.set_footer(text="Crates come from quests, ranking up and /shop.")
        return {"embed": embed, "view": self}

def quests_embed(state: dict, note: str = "") -> discord.Embed:
    def line(quest):
        _, goal, done, paid = quest
        return f"{'✅' if paid else '▫️'} {rewards.quest_text(quest)} · **{min(done, goal):,}** of {goal:,}"
    quests, now = state["quests"], int(state["at"])
    embed = discord.Embed(title="📜 Quests", color=discord.Color.gold(), description=note or None)
    embed.add_field(name="Today", inline=False, value="\n".join(map(line, quests["daily"])) + (
        f"\n-# {rewards.coins_for(state, rewards.DAILY_REWARD)} 🪙 each, and a 📦 Crate for all three · new ones <t:{rewards.next_day(now)}:R>"
    ))
    embed.add_field(name="This week", inline=False, value=line(quests["weekly"]) + (
        f"\n-# {rewards.coins_for(state, rewards.WEEKLY_REWARD)} 🪙 and a 🎁 Golden crate · a new one <t:{rewards.next_week(now)}:R>"
    ))
    embed.set_footer(text="You get the rewards by yourself as soon as a quest is done.")
    return embed

class ConfirmView(SafeView):
    """Asks before something goes to many people at once."""
    def __init__(self, work):
        super().__init__(timeout=300)
        self.work = work

    @discord.ui.button(label="Yes, give them out", emoji="🎁", style=discord.ButtonStyle.success)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        work, self.work = self.work, None  # A second click finds nothing to do
        if not work:
            return
        try:
            text = await work(interaction)
        except ActionError as e:
            await interaction.edit_original_response(content=str(e), view=None)
            return
        await interaction.edit_original_response(content="✅ Done.", view=None)
        await interaction.followup.send(text, allowed_mentions=NO_PINGS)

# --- Giving them out ---

WHAT = [app_commands.Choice(name=name, value=key) for key, (_, name, *_) in (rewards.CRATES | rewards.BOOSTERS).items()]

class CratesCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def note_gift(self, interaction: discord.Interaction, title: str, **fields):
        """In the log channel, if this is one of the bot's servers."""
        if interaction.guild_id and self.bot.get_guild(interaction.guild_id):
            await log_mod_action(interaction, title, **fields)

    @app_commands.command(name="givecrate", description="Gives out free crates or boosters, to one person or to everybody with a pet.")
    @app_commands.describe(what="What they get", member="Who gets it", everybody="Give it to everybody with a pet, in all servers", amount="How many each")
    @app_commands.choices(what=WHAT)
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @check_is_dev()
    async def givecrate(self, interaction: discord.Interaction, what: str, member: discord.User = None, everybody: bool = False, amount: app_commands.Range[int, 1, 10] = 1):
        """Only for the developer: pets are the same in every server, so free crates from one would count in all of them."""
        if bool(member) == everybody:
            await interaction.response.send_message("❌ Pick a member, or set `everybody` to True.", ephemeral=True)
            return
        gift = f"{amount} {rewards.name_of(what)}"
        if member and member.id not in self.bot.pet_owners:
            await interaction.response.send_message(f"🥚 {member.mention} doesn't have a pet yet.", ephemeral=True, allowed_mentions=NO_PINGS)
            return

        async def work(interaction: discord.Interaction) -> str:
            def hand_out(states, wallet):
                for state in states.values():
                    rewards.give(state, what, amount)
                return len(states)
            count = await self.bot.db.async_visit_pets([member.id] if member else None, hand_out)
            await self.note_gift(interaction, "🎁 Crates Given Out", To=member.mention if member else f"Everybody with a pet ({count})", What=gift)
            return f"🎉 {member.mention if member else 'Everybody with a pet'} got {gift}! Find it under **Crates** in `/adventure`."
        if everybody:
            await interaction.response.send_message(f"Give {gift} to all **{len(self.bot.pet_owners)}** people with a pet, in every server?", view=ConfirmView(work), ephemeral=True)
            return
        await interaction.response.defer()
        await interaction.followup.send(await work(interaction), allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=[member]))

    @app_commands.command(name="giftcrate", description=f"Buys crates with your own coins as a gift. They cost {rewards.CRATE_PRICE} each.")
    @app_commands.describe(member="Who gets it", everybody="Give one to everybody with a pet in this server", amount="How many, if it's for one person")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def giftcrate(self, interaction: discord.Interaction, member: discord.User = None, everybody: bool = False, amount: app_commands.Range[int, 1, rewards.MAX_GIFTS] = 1):
        try:
            if bool(member) == everybody:
                raise ActionError("❌ Pick a member, or set `everybody` to True.")
            if everybody:
                await self.gift_everybody(interaction)
                return
            if member.id == interaction.user.id:
                raise ActionError("❌ Gifts are for someone else. You can buy your own in `/shop`.")
            if member.id not in self.bot.pet_owners:
                raise ActionError(f"🥚 {member.mention} doesn't have a pet yet.")
        except ActionError as e:
            await interaction.response.send_message(str(e), ephemeral=True, allowed_mentions=NO_PINGS)
            return
        await interaction.response.defer()
        now = int(time.time())

        def work(state, wallet):
            pets.spend(wallet, rewards.CRATE_PRICE * amount)
            rewards.receive_gift(state, amount, now)
        try:
            await self.bot.db.async_visit_pet(member.id, work, interaction.user.id)
        except ActionError as e:
            await interaction.followup.send(str(e), ephemeral=True)
            return
        await interaction.followup.send(
            f"🎁 {interaction.user.mention} gave {member.mention} {amount} {rewards.name_of('crate')}! Find it under **Crates** in `/adventure`.",
            allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=[member])
        )

    async def gift_everybody(self, interaction: discord.Interaction):
        guild = self.bot.get_guild(interaction.guild_id) if interaction.guild_id else None
        if not guild:
            raise ActionError("❌ That only works in servers with the bot. You can still pick one member.")
        people = [user_id for user_id in self.bot.pet_owners if user_id != interaction.user.id and guild.get_member(user_id)]
        if not people:
            raise ActionError("🥚 Nobody else here has a pet yet.")
        price = rewards.CRATE_PRICE * len(people)

        async def work(interaction: discord.Interaction) -> str:
            now = int(time.time())

            def hand_out(states, wallet):
                lucky = [state for state in states.values() if rewards.gifts_left(state, now)]
                if not lucky:
                    raise ActionError(f"❌ Everybody here already got {rewards.MAX_GIFTS} gifts today.")
                pets.spend(wallet, rewards.CRATE_PRICE * len(lucky))
                for state in lucky:
                    rewards.receive_gift(state, 1, now)
                return len(lucky)
            count = await self.bot.db.async_visit_pets(people, hand_out, interaction.user.id)
            await self.note_gift(interaction, "🎁 Crates Gifted to Everybody", People=count, Price=f"{rewards.CRATE_PRICE * count:,} coins")
            return f"🎉 {interaction.user.mention} bought a {rewards.name_of('crate')} for **{count}** {'person' if count == 1 else 'people'} here! Find it under **Crates** in `/adventure`."
        await interaction.response.send_message(
            f"Give a {rewards.name_of('crate')} to the **{len(people)}** other people with a pet here? That costs you up to **{price:,}** 🪙.\n-# You don't pay for people who already got {rewards.MAX_GIFTS} gifts today.",
            view=ConfirmView(work), ephemeral=True
        )

async def setup(bot):
    await bot.add_cog(CratesCog(bot))
