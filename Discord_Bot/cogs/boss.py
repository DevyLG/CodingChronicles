import asyncio
import io
import logging
import time
import discord
from discord import app_commands
from discord.ext import commands, tasks
from cogs import pet as pets
from cogs import pet_boss as rules
from cogs.live import ActionError, is_private
from cogs.logs import log_mod_action
from cogs.pet_art import boss_picture
from cogs.utils import check_is_allowed, explain_error, respond, shown_name, try_send

log = logging.getLogger("bot.boss")

NO_PINGS = discord.AllowedMentions.none()
MEDALS = ("🥇", "🥈", "🥉")

def build_card(bot, boss: dict, guilds: dict[int, str], private: bool = False) -> discord.ui.LayoutView:
    """boss: see async_get_boss in db_manager.py. guilds: {pet guild: name}. A private card can be shown to everyone"""
    from cogs.polls import draw_bar  # See build_card() in cogs/pet.py
    ui, hits, name = discord.ui, boss["hits"], rules.boss_name(boss["species"])
    left = max(0, boss["health"] - sum(amount for amount, *_ in hits.values()))
    card = ui.Container(accent_color=discord.Color.dark_purple())
    card.add_item(ui.TextDisplay(f"## 🌑 {name}\n-# A legendary pet that lost itself. Everybody fights it together, in every server"))
    card.add_item(ui.MediaGallery(discord.MediaGalleryItem("attachment://boss.gif", description=name)))
    people = f"{len(hits)} {'person' if len(hits) == 1 else 'people'} helped"
    when = f"until <t:{boss['ends']}:R>" if not boss["ended"] else "**beaten!** 🎉" if not left else "it got away"
    card.add_item(ui.TextDisplay(f"❤️ **{left:,}** of {boss['health']:,} · {when}\n{draw_bar(left / boss['health'], 0)}\n-# {people}"))
    best = [(guilds[guild], amount) for guild, amount in rules.by_guild(hits) if guild in guilds][:3]
    if best:
        card.add_item(ui.TextDisplay("**Best guilds**\n" + "\n".join(f"{MEDALS[place]} **{discord.utils.escape_markdown(guild)}** · {amount:,}" for place, (guild, amount) in enumerate(best))))
    if hits:
        top = sorted(hits.items(), key=lambda item: -item[1][0])[:5]
        card.add_item(ui.TextDisplay("**Hardest hitters**\n" + "\n".join(f"{place}. {shown_name(bot, user_id)} · {amount:,}" for place, (user_id, (amount, *_)) in enumerate(top, 1))))
    view = ui.LayoutView(timeout=None)
    row = ui.ActionRow()
    if not boss["ended"]:
        card.add_item(ui.TextDisplay(f"-# Everybody who helps gets a 📦 Crate, and {rules.WIN_COINS} 🪙 if you beat it. The best guild gets a 🎁 Golden crate instead, if two or more of its people help."))
        row.add_item(BossButton("hit", label="Attack", emoji="⚔️", style=discord.ButtonStyle.danger))
        row.add_item(BossButton("look", label="Refresh", emoji="🔄"))
    if private:
        row.add_item(BossButton("show", label="Show everyone", emoji="👀"))
    if row.children:
        card.add_item(row)
    view.add_item(card)
    return view

class BossButton(discord.ui.DynamicItem[discord.ui.Button], template=r"petboss:(?P<action>hit|look|show)"):
    def __init__(self, action: str, *, label: str = None, emoji=None, style=discord.ButtonStyle.secondary):
        super().__init__(discord.ui.Button(label=label or action.title(), emoji=emoji, style=style, custom_id=f"petboss:{action}"))
        self.action = action

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["action"])

    async def callback(self, interaction: discord.Interaction):
        try:
            await interaction.client.get_cog("BossCog").press(interaction, self.action)
        except ActionError as e:
            await respond(interaction, str(e))
        except Exception as e:
            log.error("Error with boss action %s", self.action, exc_info=e)
            await respond(interaction, explain_error(e))

class BossCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.boss_loop.start()

    async def cog_unload(self):
        self.boss_loop.cancel()

    # --- Coming and going ---

    @tasks.loop(minutes=5)
    async def boss_loop(self):
        try:
            await self.check(int(time.time()))
        except Exception:
            log.exception("Could not check on the weekend boss")

    @boss_loop.before_loop
    async def before_boss_loop(self):
        await self.bot.wait_until_ready()

    async def check(self, now: int):
        """Ends the boss when its time is over, and brings a new one when the weekend starts."""
        db = self.bot.db
        for boss in await db.async_get_open_bosses():
            if boss["ends"] <= now or sum(amount for amount, *_ in boss["hits"].values()) >= boss["health"]:
                await self.finish(boss["weekend"])
        weekend, start, end = rules.weekend(now)
        if start <= now and not await db.async_get_boss(weekend):
            states = (await db.async_get_all_pets()).values()
            if states and await db.async_start_boss(weekend, rules.pick_boss(weekend), rules.health(states, now), end):
                await self.announce(weekend, "🌑 **A new boss is here!** Everybody with a pet can attack it.")

    async def finish(self, weekend: str):
        """Hands out the crates. Only the first call for a boss does something."""
        if await self.bot.db.async_end_boss(weekend, rules.reward):
            await self.announce(weekend, "The boss fight is over! Your crates are in `/adventure`.")

    async def announce(self, weekend: str, text: str):
        """In the channels that staff picked with /bosschannel."""
        for guild_id, channel_id in list(self.bot.boss_channels.items()):
            guild = self.bot.get_guild(guild_id)
            if channel := guild and guild.get_channel(channel_id):
                await try_send(channel, text, allowed_mentions=NO_PINGS)
                view, picture = await self.draw(await self.bot.db.async_get_boss(weekend))
                await try_send(channel, view=view, file=picture, allowed_mentions=NO_PINGS)

    async def draw(self, boss: dict, private: bool = False) -> tuple[discord.ui.LayoutView, discord.File]:
        picture = await asyncio.to_thread(boss_picture, boss["species"])
        return build_card(self.bot, boss, await self.bot.db.async_get_pet_guild_names(), private), discord.File(io.BytesIO(picture), "boss.gif")

    # --- Fighting ---

    async def latest(self) -> dict | None:
        """The boss that is here, or else the last one."""
        return await self.bot.db.async_get_boss()

    async def press(self, interaction: discord.Interaction, action: str):
        user_id, now, told = interaction.user.id, int(time.time()), None
        if action == "hit" and user_id not in self.bot.pet_owners:
            raise ActionError(pets.NO_PET)
        await interaction.response.defer()
        if action == "hit":
            told = await self.attack(user_id, now)
        if action == "show":
            view, picture = await self.draw(await self.latest())
            await interaction.followup.send(view=view, file=picture, allowed_mentions=NO_PINGS)
            return
        view, picture = await self.draw(await self.latest(), is_private(interaction))
        await interaction.edit_original_response(view=view, attachments=[picture], allowed_mentions=NO_PINGS)
        if told:
            await interaction.followup.send(told, ephemeral=True)

    async def attack(self, user_id: int, now: int) -> str:
        db, boss = self.bot.db, await self.latest()
        state = await db.async_get_pet(user_id)
        pets.catch_up(state, now)
        amount = rules.damage(state)
        result, value = await db.async_hit_boss(boss["weekend"], user_id, amount, now, rules.HIT_WAIT) if boss else ("over", 0)
        if result == "over":
            return "🌑 This fight is over. `/boss` shows when the next one starts."
        if result == "rest":
            return f"⏳ Your team is resting. Attack again <t:{value + rules.HIT_WAIT}:R>."
        if value >= boss["health"]:
            await self.finish(boss["weekend"])
            return f"⚔️ {state['name']}'s team hit for **{amount:,}**, and that was the last one! The boss is beaten. Your crate is in `/adventure`. 🎉"
        return f"⚔️ {state['name']}'s team hit for **{amount:,}**! Attack again <t:{now + rules.HIT_WAIT}:R>."

    @app_commands.command(name="boss", description="Fight the weekend boss together with everybody who has a pet.")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def boss(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        boss, (_, start, _) = await self.latest(), rules.weekend(time.time())
        if boss:
            view, picture = await self.draw(boss, private=True)
            await interaction.followup.send(view=view, file=picture, ephemeral=True, allowed_mentions=NO_PINGS)
        if not boss or boss["ended"]:
            # A boss that was beaten early leaves the rest of the weekend free
            start = start if start > time.time() else rules.weekend(boss["ends"] if boss else time.time())[1]
            await interaction.followup.send(f"🌑 The next boss comes <t:{start}:F>, <t:{start}:R>.", ephemeral=True)

    @app_commands.command(name="bosschannel", description="Tells a channel when a weekend boss comes and how it ended.")
    @app_commands.describe(channel="Where to post it. Leave it empty to stop")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def bosschannel(self, interaction: discord.Interaction, channel: discord.TextChannel = None):
        await interaction.response.defer(ephemeral=True)
        if channel:
            permissions = channel.permissions_for(interaction.guild.me)
            if not (permissions.view_channel and permissions.send_messages and permissions.attach_files):
                await interaction.followup.send(f"❌ I need to be able to see {channel.mention}, write there and attach files.", ephemeral=True)
                return
            await self.bot.set_value("boss_channels", interaction.guild_id, channel.id)
            reply = f"✅ I'll post in {channel.mention} when a boss comes and when it's over."
        else:
            reply = "✅ I won't post about bosses here anymore." if await self.bot.clear_value("boss_channels", interaction.guild_id) else "❌ There was no channel for bosses."
        await log_mod_action(interaction, "🌑 Boss Channel Changed", Channel=channel.mention if channel else "None")
        await interaction.followup.send(reply, ephemeral=True)

async def setup(bot):
    bot.add_dynamic_items(BossButton)
    await bot.add_cog(BossCog(bot))
