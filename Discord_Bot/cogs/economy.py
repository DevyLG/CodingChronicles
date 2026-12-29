import logging
import time
import discord
from discord import app_commands
from discord.ext import commands, tasks
from cogs import pet as pets
from cogs import pet_adventure, pet_rewards
from cogs.live import ActionError
from cogs.logs import log_mod_action
from cogs.utils import SafeView, check_is_allowed, is_self_assignable, respond, role_problem, truncate

log = logging.getLogger("bot.economy")

CHAT_COINS, CHAT_WAIT = 4, 60          # For a message, at most once in this many seconds
VOICE_COINS, VOICE_MINUTES = 8, 5      # For every few minutes in voice with someone else
DAILY_COINS, STREAK_COINS, STREAK_MAX = 100, 10, 7
DAILY_WAIT, STREAK_ENDS = 20 * 3600, 48 * 3600  # 20 hours, so the time of day can shift a little
MAX_ROLES = 25  # What fits in one of Discord's menus
NO_PINGS = discord.AllowedMentions.none()

# --- The shop ---
# Everybody buys hats and scenes for their own pet, and their names match cogs/pet_art.py.
# The ones without a price are earned by ranking up: see REWARDS in cogs/pet_adventure.py.
# key -> (emoji, name, price, what it does)
TREATS = {
    "feast": ("🍗", "Feast", 50, "Fills its food all the way"),
    "bash": ("🎊", "Pet party", 200, "Fills everything, plus 50 XP"),
    "crate": ("📦", "Crate", pet_rewards.CRATE_PRICE, "Coins, materials and maybe more. One a day"),
}
HATS = {
    "party": ("🥳", "Party hat", 200, "Hat"),
    "bow": ("🎀", "Bow", 250, "Hat"),
    "beanie": ("🧶", "Beanie", 300, "Hat"),
    "headset": ("🎧", "Gaming headset", 500, "Hat"),
    "wizard": ("🧙", "Wizard hat", 750, "Hat"),
    "crown": ("👑", "Crown", 2000, "Hat"),
    "tophat": ("🎩", "Magician's top hat", None, "Hat"),
    "halo": ("😇", "Halo", None, "Hat"),
    "eclipse": ("🌘", "Eclipse crown", None, "Hat"),
}
SCENES = {
    "meadow": ("🌼", "Meadow", 0, "Scene"),
    "snow": ("🌲", "Snowy forest", 500, "Scene"),
    "beach": ("🏝️", "Beach", 500, "Scene"),
    "night": ("🌙", "Starry night", 600, "Scene"),
    "space": ("🪐", "Outer space", 1500, "Scene"),
    "fogpalace": ("🏛️", "Palace above the fog", None, "Scene"),
    "shadowrealm": ("🌑", "Shadow realm", None, "Scene"),
    "throne": ("⭐", "Throne of Sequence 0", None, "Scene"),
}
GOODS = TREATS | HATS | SCENES
EARNED_AT = {key: pet_adventure.RANKS[rank] for rank, key in pet_adventure.REWARDS.items()}

def buy(pet: dict, wallet: dict, user_id: int, key: str, now: int) -> tuple[str, str | None]:
    """Buys a treat, or buys, puts on or takes off a hat or scene. Returns (what happened, the new stage if the pet grew)."""
    emoji, name, price, _ = GOODS[key]
    pets.catch_up(pet, now)
    if key == "crate":
        pets.spend(wallet, price)
        pet_rewards.buy_crate(pet, now)
        return "📦 You bought a crate. Open it under **Crates** in `/adventure`!", None
    if key in TREATS:
        if key == "feast" and pet["needs"]["food"] >= pets.FULL:
            raise ActionError(f"❌ {pet['name']} is full. Try again later.")
        pets.spend(wallet, price)
        gained = sum([pets.raise_need(pet, need, 100) for need in (("food",) if key == "feast" else pets.NEEDS)])
        grew = pets.add_xp(pet, user_id, gained + (50 if key == "bash" else 0))
        return f"{emoji} {pet['name']} loved the {name.lower()}!", grew
    if key in HATS and pet["hat"] == key:
        pet["hat"] = None
        return f"{emoji} {pet['name']} took off the {name.lower()}.", None
    if key not in pet["owned"]:
        if price is None:
            raise ActionError(f"🔒 You have to reach {EARNED_AT[key]} in `/adventure` for that.")
        pets.spend(wallet, price)
        pet["owned"].append(key)
    pet["hat" if key in HATS else "scene"] = key
    return f"{emoji} {pet['name']} {'is wearing the' if key in HATS else 'moved to the'} {name.lower()} now.", None

def claim_daily(pet: dict, wallet: dict, now: int) -> int:
    """Returns how many coins they got."""
    if now - wallet["daily_at"] < DAILY_WAIT:
        raise ActionError(f"⏳ You already got your coins. Come back <t:{wallet['daily_at'] + DAILY_WAIT}:R>.")
    pets.catch_up(pet, now)
    wallet["streak"] = wallet["streak"] + 1 if now - wallet["daily_at"] < STREAK_ENDS else 1
    wallet["daily_at"] = now
    coins = pets.with_bonus(pet, DAILY_COINS + STREAK_COINS * (min(wallet["streak"], STREAK_MAX) - 1))
    wallet["coins"] += coins
    return coins

def people_talking(channel: discord.VoiceChannel) -> list[int]:
    """Who earns coins in a voice channel: nobody who is alone or can't hear the others."""
    people = [member.id for member in channel.members if not member.bot and not member.voice.self_deaf and not member.voice.deaf]
    return people if len(people) > 1 else []

class ShopView(SafeView):
    """The private shop. Picking something shows it, and only the button buys it."""

    def __init__(self, cog: "EconomyCog", guild: discord.Guild | None, pet: dict, coins: int, roles: dict[int, int], owned_roles: set[int], picked: str = None):
        super().__init__(timeout=600)
        self.cog, self.pet, self.coins, self.picked = cog, pet, coins, picked
        self.roles = {role: price for role_id, price in roles.items() if (role := guild.get_role(role_id))}
        self.owned_roles = owned_roles
        self.menu = discord.ui.Select(placeholder="What would you like?", options=[
            *(discord.SelectOption(label=name, value=key, emoji=emoji, description=self.price_text(key), default=key == picked) for key, (emoji, name, _, _) in GOODS.items())
        ])
        self.menu.callback = self.pick
        self.add_item(self.menu)
        self.role_menu = discord.ui.Select(placeholder="Or a role for you", options=[
            discord.SelectOption(label=truncate(role.name, 100), value=str(role.id), emoji="🏷️", description=self.price_text(str(role.id)), default=str(role.id) == picked) for role in self.roles
        ])
        self.role_menu.callback = self.pick_role
        if self.roles:
            self.add_item(self.role_menu)
        if picked:
            label, allowed = self.offer(picked)
            button = discord.ui.Button(label=label, style=discord.ButtonStyle.success, disabled=not allowed)
            button.callback = self.confirm
            self.add_item(button)

    def role(self, key: str) -> discord.Role | None:
        return next((role for role in self.roles if str(role.id) == key), None)

    def price_text(self, key: str) -> str:
        if role := self.role(key):
            return "You have this role" if role.id in self.owned_roles else f"{self.roles[role]:,} coins · Role for you"
        _, _, price, what = GOODS[key]
        if key in (self.pet["hat"], self.pet["scene"]):
            return f"{what} · In use"
        if price is None and key not in self.pet["owned"]:
            return f"🔒 {what} · Earned at {EARNED_AT[key]}"
        return f"{what} · Yours" if key in self.pet["owned"] else f"{price:,} coins · {what}"

    def offer(self, key: str) -> tuple[str, bool]:
        """The text on the button, and whether it can be pressed."""
        if role := self.role(key):
            price = self.roles[role]
            if role.id in self.owned_roles:
                return "You have this role", False
        elif key == self.pet["hat"]:
            return "Take it off", True
        elif key == self.pet["scene"]:
            return "In use", False
        elif key in self.pet["owned"]:
            return "Use it", True
        elif key in EARNED_AT:
            return f"Earned at {EARNED_AT[key]}", False
        else:
            price = GOODS[key][2]
        return (f"Buy for {price:,}", True) if self.coins >= price else (f"You need {price - self.coins:,} more", False)

    def embed(self, note: str = None) -> discord.Embed:
        def lines(goods):
            def cost(key, price):
                return "✅" if key in self.pet["owned"] else f"🔒 {EARNED_AT[key]}" if price is None else f"{price:,} 🪙"
            return "\n".join(f"{emoji} **{name}** · {cost(key, price)}" for key, (emoji, name, price, _) in goods.items())
        embed = discord.Embed(title=f"🛍️ {self.pet['name']}'s shop", color=discord.Color.gold(), description=f"{note + chr(10) * 2 if note else ''}You have **{self.coins:,}** 🪙")
        embed.add_field(name="Treats", value="\n".join(f"{emoji} **{name}** · {price:,} 🪙\n-# {what}" for emoji, name, price, what in TREATS.values()), inline=False)
        embed.add_field(name="Hats", value=lines(HATS))
        embed.add_field(name="Scenes", value=lines(SCENES))
        if self.roles:
            embed.add_field(name="Roles for you", value=truncate("\n".join(f"{role.mention} · {'✅' if role.id in self.owned_roles else f'{price:,} 🪙'}" for role, price in self.roles.items()), 1024), inline=False)
        embed.set_footer(text="Hats and scenes are yours to keep. The ones with a lock are earned in /adventure.")
        return embed

    async def pick(self, interaction: discord.Interaction):
        await interaction.response.defer()
        await self.cog.show_shop(interaction, picked=self.menu.values[0])

    async def pick_role(self, interaction: discord.Interaction):
        await interaction.response.defer()
        await self.cog.show_shop(interaction, picked=self.role_menu.values[0])

    async def confirm(self, interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            if role := self.role(self.picked):
                note = await self.cog.buy_role(interaction, role, self.roles[role])
            else:
                note = await self.cog.buy_for_pet(interaction, self.picked, self.offer(self.picked)[0])
        except ActionError as e:
            note = str(e)
        await self.cog.show_shop(interaction, note=note)

class EconomyCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.chatted: dict[int, float] = {}  # {user: when a message last earned coins}

    async def cog_load(self):
        self.voice_loop.start()

    async def cog_unload(self):
        self.voice_loop.cancel()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        """Only what is for a pet needs one."""
        if interaction.command.name not in ("daily", "shop") or interaction.user.id in self.bot.pet_owners:
            return True
        await respond(interaction, pets.NO_PET)
        return False

    async def earn(self, user_id: int, coins: int):
        def work(pet, wallet):
            pets.catch_up(pet, int(time.time()))
            wallet["coins"] += pets.with_bonus(pet, coins)
        await self.bot.db.async_visit_pet(user_id, work)

    # --- Earning ---

    async def earn_from_chat(self, message: discord.Message):
        """Called by the checkpoint for messages that no filter removed."""
        user_id, now = message.author.id, time.monotonic()
        if user_id not in self.bot.pet_owners or message.is_system():
            return
        if now - self.chatted.get(user_id, -CHAT_WAIT) < CHAT_WAIT:
            return
        self.chatted[user_id] = now
        await self.earn(user_id, CHAT_COINS)

    @tasks.loop(minutes=VOICE_MINUTES)
    async def voice_loop(self):
        for guild in self.bot.guilds:
            try:
                await self.earn_from_voice(guild)
            except Exception:
                log.exception("Could not give coins for voice chat in server %s", guild.id)

    async def earn_from_voice(self, guild: discord.Guild):
        people = {user_id for channel in guild.voice_channels if channel != guild.afk_channel for user_id in people_talking(channel)}
        for user_id in people:
            if user_id in self.bot.pet_owners:
                await self.earn(user_id, VOICE_COINS)

    @voice_loop.before_loop
    async def before_voice_loop(self):
        await self.bot.wait_until_ready()

    # --- Commands ---

    def shown_name(self, user_id: int) -> str:
        """For people who may not be in this server, where a mention would only show a number."""
        user = self.bot.get_user(user_id)
        return f"**{discord.utils.escape_markdown(truncate(user.display_name, 32))}**" if user else "Someone"

    @app_commands.command(name="daily", description="Gives you coins once a day, and more for coming back every day.")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def daily(self, interaction: discord.Interaction):
        await interaction.response.defer()

        def work(pet, wallet):
            return claim_daily(pet, wallet, int(time.time())), wallet
        try:
            coins, wallet = await self.bot.db.async_visit_pet(interaction.user.id, work)
        except ActionError as e:
            await interaction.followup.send(str(e), ephemeral=True)
            return
        streak = f" That's {wallet['streak']} days in a row! 🔥" if wallet["streak"] > 1 else ""
        await interaction.followup.send(f"🪙 {interaction.user.mention} got **{coins}** coins and has {wallet['coins']:,} now.{streak}", allowed_mentions=NO_PINGS)

    @app_commands.command(name="wallet", description="Shows your coins and who has the most.")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def wallet(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        mine = await self.bot.db.async_get_wallet(interaction.user.id)
        richest = await self.bot.db.async_get_richest(10)
        ready = mine["daily_at"] + DAILY_WAIT
        embed = discord.Embed(title="👛 Your wallet", color=discord.Color.gold(), description=(
            f"You have **{mine['coins']:,}** 🪙\n`/daily` {'is ready' if ready <= time.time() else f'is ready again <t:{ready}:R>'}"
        ))
        if richest:
            medals = ("🥇", "🥈", "🥉")
            embed.add_field(name="Most coins everywhere", inline=False, value="\n".join(
                f"{medals[place] if place < 3 else f'`{place + 1}.`'} {self.shown_name(user_id)} · {coins:,}" for place, (user_id, coins) in enumerate(richest)
            ))
        embed.add_field(name="How to earn", inline=False, value=(
            f"Chatting: {CHAT_COINS} a minute\nVoice chat with others: {VOICE_COINS} every {VOICE_MINUTES} minutes\n"
            f"Playing with your pet: {pets.FINDS[0]} to {pets.FINDS[1]}\nA happy pet adds {pets.HAPPY_BONUS - 1:.0%}, and each rank in `/adventure` {pet_adventure.RANK_COINS:.0%}"
        ))
        await interaction.followup.send(embed=embed, ephemeral=True)

    @app_commands.command(name="pay", description="Gives some of your coins to someone.")
    @app_commands.describe(member="Who gets them", coins="How many")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def pay(self, interaction: discord.Interaction, member: discord.User, coins: app_commands.Range[int, 1, 1_000_000]):
        if member.bot or member.id == interaction.user.id:
            await interaction.response.send_message("❌ Pick another person. Bots and you yourself don't count.", ephemeral=True)
            return
        await interaction.response.defer()
        if await self.bot.db.async_pay(interaction.user.id, member.id, coins):
            await interaction.followup.send(f"💸 {interaction.user.mention} gave {member.mention} **{coins:,}** 🪙", allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=[member]))
        else:
            await interaction.followup.send("❌ You don't have that many coins. `/wallet` shows how many you have.", ephemeral=True)

    @app_commands.command(name="shop", description="Spend coins on treats, hats and scenes for your pet, or roles for you.")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def shop(self, interaction: discord.Interaction):
        await self.open_shop(interaction)

    async def open_shop(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        await self.show_shop(interaction)

    async def show_shop(self, interaction: discord.Interaction, note: str = None, picked: str = None):
        db = self.bot.db
        # Roles are only sold in servers the bot is in
        guild = self.bot.get_guild(interaction.guild_id) if interaction.guild_id else None
        roles = await db.async_get_shop_roles(guild.id) if guild else {}
        pet = await db.async_get_pet(interaction.user.id)
        coins = (await db.async_get_wallet(interaction.user.id))["coins"]
        view = ShopView(self, guild, pet, coins, roles, {role.id for role in getattr(interaction.user, "roles", ())}, picked)
        await interaction.edit_original_response(embed=view.embed(note), view=view)

    async def buy_for_pet(self, interaction: discord.Interaction, key: str, offered: str) -> str:
        user_id = interaction.user.id

        def work(pet, wallet):
            # It may have been bought or changed in another shop that was open
            using = key in (pet["hat"], pet["scene"])
            if key not in TREATS and (offered == "Take it off") != (key in HATS and using):
                raise ActionError("🔄 You just changed that. Have another look.")
            return *buy(pet, wallet, user_id, key, int(time.time())), pet
        told, grew, pet = await self.bot.db.async_visit_pet(user_id, work)
        if grew:
            await self.bot.get_cog("PetCog").announce_growth(interaction, pet, grew)
        return told if key == "crate" else f"{told}\n-# Press Refresh on its card to see it."

    async def buy_role(self, interaction: discord.Interaction, role: discord.Role, price: int) -> str:
        # The role may have gained staff permissions or a new price since the shop was opened
        if (await self.bot.db.async_get_shop_roles(interaction.guild_id)).get(role.id) != price or not is_self_assignable(role):
            raise ActionError("🔄 That role isn't for sale like this anymore. Have another look.")
        if role in interaction.user.roles:
            raise ActionError(f"❌ You already have **{role.name}**.")
        await self.bot.db.async_visit_pet(interaction.user.id, lambda pet, wallet: pets.spend(wallet, price))
        try:
            await interaction.user.add_roles(role, reason="Bought in the shop")
        except Exception as e:
            log.warning("Could not give %s the role %s, so the coins went back: %s", interaction.user, role.name, e)
            await self.bot.db.async_add_coins([interaction.user.id], price)
            raise ActionError(f"❌ I couldn't give you **{role.name}**, so you got your coins back. Staff may need to move my role above it.")
        return f"🏷️ You have **{role.name}** now!"

    @app_commands.command(name="shoprole", description="Sells a role in the coin shop, or stops selling it.")
    @app_commands.describe(role="The role members can buy", price="What it costs in coins. Use 0 to stop selling it")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def shoprole(self, interaction: discord.Interaction, role: discord.Role, price: app_commands.Range[int, 0, 1_000_000]):
        if price and (problem := role_problem(interaction, role)):
            await interaction.response.send_message(problem, ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        if not price:
            removed = await self.bot.db.async_remove_shop_role(interaction.guild_id, role.id)
            reply = f"✅ **{role.name}** isn't sold anymore. Whoever bought it keeps it." if removed else f"❌ **{role.name}** wasn't for sale."
        elif await self.bot.db.async_set_shop_role(interaction.guild_id, role.id, price, MAX_ROLES):
            reply = f"✅ **{role.name}** is in the shop for {price:,} 🪙"
            await log_mod_action(interaction, "🏷️ Role Added to Shop", Role=role.mention, Price=f"{price:,} coins")
        else:
            reply = f"❌ The shop can sell at most {MAX_ROLES} roles."
        await interaction.followup.send(reply, ephemeral=True)

async def setup(bot):
    await bot.add_cog(EconomyCog(bot))
