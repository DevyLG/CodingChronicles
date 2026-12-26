import asyncio
import collections
import json
import logging
import os
import secrets
import tempfile
import discord
from discord import app_commands
from discord.ext import commands
from cogs.utils import SafeModal, SafeView, check_is_dev, truncate

log = logging.getLogger("bot.siege")
rng = secrets.SystemRandom()

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIEGE_FILE = os.path.join(BASE_DIR, "siege_data.json")
LOADOUTS_FILE = os.path.join(BASE_DIR, "r6_loadouts.json")

SIEGE_POOLS = ("attack_strats", "defense_strats", "general_strats", "attack_ops", "defense_ops")

ATTACK_COLOR = 0x1A5276
DEFENSE_COLOR = 0xE67E22

ATTACKER_GADGETS = ["Frag Grenade", "Stun Grenade", "Smoke Grenade", "Claymore", "Hard Breach Charge", "Impact EMP Grenade"]
DEFENDER_GADGETS = ["Barbed Wire", "Deployable Shield", "Nitro Cell", "Bulletproof Camera", "Proximity Alarm", "Impact Grenade"]
CHALLENGES = [
    "Suppressor Only (Silent Assassin)",
    "Iron Sights Only (Old School)",
    "Angled / Horizontal Grip (Run 'n Gun)",
    "Hipfire Only (No Scope)",
    "Pistol / Secondary Only (Secondary Challenge)",
    "No Attachments (Recruit Mode)",
    "Magnified / ACOG Sight Only",
    "Full Auto Spray (No burst firing)"
]

def load_loadouts() -> dict:
    try:
        with open(LOADOUTS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        log.warning("Could not read %s, using generic weapons: %s", LOADOUTS_FILE, e)
        return {}

OPERATOR_LOADOUTS = load_loadouts()

class SiegeList:
    """The strats and operators to pick from, kept in siege_data.json."""

    def __init__(self):
        self.pools: dict[str, list[str]] = {pool: [] for pool in SIEGE_POOLS}
        self.loaded = False  # A list that couldn't be read is never saved, or it would replace the real one
        self.lock = asyncio.Lock()

    async def load(self):
        def read():
            with open(SIEGE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            return {pool: list(data.get(pool, [])) for pool in SIEGE_POOLS}
        self.__init__()
        try:
            self.pools = await asyncio.to_thread(read)
            self.loaded = True
        except (OSError, ValueError, AttributeError, TypeError):
            log.exception("Could not read %s; Siege Roulette has nothing to pick from", SIEGE_FILE)

    async def add_operator(self, side: str, name: str) -> bool:
        """Returns False if the operator is already there."""
        async with self.lock:
            operators = self.pools[f"{side}_ops"]
            if name.casefold() in (op.casefold() for op in operators):
                return False
            await self._save(f"{side}_ops", sorted([*operators, name]))
            return True

    async def remove_operator(self, side: str, name: str) -> bool:
        """Returns False if there is no such operator."""
        async with self.lock:
            operators = self.pools[f"{side}_ops"]
            kept = [op for op in operators if op.casefold() != name.casefold()]
            if len(kept) == len(operators):
                return False
            await self._save(f"{side}_ops", kept)
            return True

    async def _save(self, pool: str, names: list[str]):
        """Writes the file atomically first, so neither a crash nor an error leaves half a change behind."""
        changed = {**self.pools, pool: names}

        def write():
            with tempfile.NamedTemporaryFile("w", dir=os.path.dirname(SIEGE_FILE), delete=False, encoding="utf-8") as f:
                json.dump(changed, f, indent=4)
            os.replace(f.name, SIEGE_FILE)
        await asyncio.to_thread(write)
        self.pools = changed

siege = SiegeList()

NOT_LOADED = "❌ I couldn't read `siege_data.json` when I started, so I won't change it. Repair the file, then restart me."

def pick_loadout(op_name: str, side: str) -> tuple[str, str, str, str]:
    """Picks random weapons this operator really has, a gadget and a challenge."""
    loadout = OPERATOR_LOADOUTS.get(op_name)
    default_gadgets = ATTACKER_GADGETS if side == "attack" else DEFENDER_GADGETS
    if loadout is None:
        # Added with /siegeroulette add_op, so its real weapons aren't known
        loadout = {"primaries": ["Assault Rifle", "Shotgun", "Marksman Rifle", "SMG"], "secondaries": ["Handgun", "Machine Pistol"]}
    sidearms = loadout.get("secondaries", ["Standard Secondary"])
    challenges = CHALLENGES if sidearms else [c for c in CHALLENGES if "Secondary" not in c]
    return (
        rng.choice(loadout.get("primaries") or ["Standard Primary"]),
        rng.choice(sidearms or ["No secondary"]),  # Like Blackbeard, whose shield takes that slot
        rng.choice(loadout.get("gadgets") or default_gadgets),
        rng.choice(challenges)
    )

def generate_loadout(op_name: str, side: str) -> str:
    primary, secondary, gadget, challenge = pick_loadout(op_name, side)
    return (
        f"👤 **Operator**: **{op_name}**\n"
        f"🔫 **Primary Weapon**: **{primary}**\n"
        f"🔫 **Secondary Weapon**: **{secondary}**\n"
        f"🎒 **Gadget**: **{gadget}**\n"
        f"⚠️ **Challenge**: {challenge}"
    )

# --- Short-term memory, shared by every dashboard and lost on restart ---

MEMORY_SIZE = 1000
recent_picks: dict[tuple[int, str], list[str]] = {}      # {(user, kind): latest picks}
last_results: dict[int, discord.Embed] = {}               # {user: latest result}
posted_messages: dict[int, collections.deque[int]] = {}   # {channel: shared result messages}

def remember(memory: dict, key, value):
    """Stores a value, forgetting the oldest once the memory is full."""
    memory.pop(key, None)
    memory[key] = value
    if len(memory) > MEMORY_SIZE:
        del memory[next(iter(memory))]

def pick_fresh(user_id: int, kind: str, pool: list[str], avoid: int) -> str:
    """A random pick that isn't one of the user's last few of this kind."""
    recent = recent_picks.get((user_id, kind), [])
    choice = rng.choice([option for option in pool if option not in recent] or pool)
    remember(recent_picks, (user_id, kind), [*recent, choice][-avoid:])
    return choice

async def show_result(interaction: discord.Interaction, title: str, description: str, color):
    embed = discord.Embed(title=title, description=description, color=color)
    embed.set_footer(text=f"Rolled by {interaction.user.display_name}")
    remember(last_results, interaction.user.id, embed)
    await interaction.response.send_message(embed=embed, view=PostToSquadView(embed), ephemeral=True)

async def post_to_channel(interaction: discord.Interaction, embed: discord.Embed) -> str | None:
    """Shares a result in the channel, after the interaction was deferred. Returns what went wrong, if anything."""
    try:
        # As a reply to the click, because that also works in servers and group chats the bot isn't in
        message = await interaction.followup.send(embed=embed, wait=True)
    except discord.HTTPException as e:
        log.warning("Could not share a roll: %s", e)
        return "❌ I couldn't post here. Try again in a moment."
    posted_messages.setdefault(interaction.channel_id, collections.deque(maxlen=50)).append(message.id)
    return None

# --- Interface ---

class PostToSquadView(SafeView):
    """Attached to private rolls so people can share them if they want."""
    def __init__(self, embed: discord.Embed):
        super().__init__(timeout=300)
        self.embed = embed

    @discord.ui.button(label="Post to Squad", style=discord.ButtonStyle.success, emoji="📢")
    async def post_to_squad(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        if error := await post_to_channel(interaction, self.embed):
            await interaction.followup.send(error, ephemeral=True)
            return
        button.disabled = True
        button.label = "Posted to Squad"
        await interaction.edit_original_response(view=self)

class MultiOpModal(SafeModal, title="Roll Several Operators"):
    count_input = discord.ui.TextInput(label="How many operators? (1 - 10)", default="5", max_length=2)
    side_input = discord.ui.TextInput(label="Side (Attack, Defense or Any)", default="Any", max_length=10, required=False)

    async def on_submit(self, interaction: discord.Interaction):
        text = self.count_input.value.strip()
        if text not in {str(n) for n in range(1, 11)}:
            await interaction.response.send_message("❌ Enter a number from 1 to 10.", ephemeral=True)
            return

        side = self.side_input.value.strip().lower()
        attackers = {op: "⚔️" for op in siege.pools["attack_ops"]}
        defenders = {op: "🛡️" for op in siege.pools["defense_ops"]}
        if side.startswith("at"):
            pool, label, color = attackers, "Attackers", ATTACK_COLOR
        elif side.startswith("d"):
            pool, label, color = defenders, "Defenders", DEFENSE_COLOR
        else:
            pool, label, color = defenders | attackers, "Operators", discord.Color.purple()
        if not pool:
            await interaction.response.send_message("❌ There are no operators to pick from.", ephemeral=True)
            return

        picked = rng.sample(list(pool.items()), min(int(text), len(pool)))
        lines = [f"**{i}.** {badge} **{op}**" for i, (op, badge) in enumerate(picked, 1)]
        await show_result(interaction, f"🎯 {len(picked)} Random {label}", "\n".join(lines), color)

class SiegeRouletteView(SafeView):
    """The dashboard. The custom IDs must stay the same for old dashboards to keep working."""
    def __init__(self, bot):
        super().__init__(timeout=None)
        self.bot = bot

    def build_embed(self) -> discord.Embed:
        embed = discord.Embed(
            title="🎯 Siege Roulette",
            description=(
                "Let the bot pick your strat or operator.\n\n"
                "🔒 Only you see what you roll.\n"
                "📢 Use **Post to Squad** to share your latest roll in chat.\n"
                "🤝 Use **Squad Roll** to roll together with your friends."
            ),
            color=0x202225
        )
        embed.set_footer(text="Rainbow Six Siege")
        return embed

    async def roll_strat(self, interaction: discord.Interaction, kind: str, pool: list[str], title: str, color):
        if not pool:
            await interaction.response.send_message("❌ There are no strats to pick from.", ephemeral=True)
            return
        await show_result(interaction, title, pick_fresh(interaction.user.id, f"{kind} strat", pool, avoid=5), color)

    async def roll_operator(self, interaction: discord.Interaction, side: str, pool: list[str], title: str, color):
        if not pool:
            await interaction.response.send_message("❌ There are no operators to pick from.", ephemeral=True)
            return
        operator = pick_fresh(interaction.user.id, f"{side} operator", pool, avoid=5)
        await show_result(interaction, title, generate_loadout(operator, side), color)

    @discord.ui.button(label="Attack Strat", style=discord.ButtonStyle.primary, emoji="⚔️", row=0, custom_id="siege_btn_attack_strat")
    async def btn_attack_strat(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.roll_strat(interaction, "attack", siege.pools["attack_strats"], "⚔️ Attack Strat", ATTACK_COLOR)

    @discord.ui.button(label="Defense Strat", style=discord.ButtonStyle.danger, emoji="🛡️", row=0, custom_id="siege_btn_defense_strat")
    async def btn_defense_strat(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.roll_strat(interaction, "defense", siege.pools["defense_strats"], "🛡️ Defense Strat", DEFENSE_COLOR)

    @discord.ui.button(label="Chaotic Strat", style=discord.ButtonStyle.secondary, emoji="🎲", row=0, custom_id="siege_btn_chaotic_strat")
    async def btn_chaotic_strat(self, interaction: discord.Interaction, button: discord.ui.Button):
        pool = siege.pools["attack_strats"] + siege.pools["defense_strats"] + siege.pools["general_strats"]
        await self.roll_strat(interaction, "chaotic", pool, "🎲 Chaotic Strat", discord.Color.dark_grey())

    @discord.ui.button(label="Roll Attack Op", style=discord.ButtonStyle.primary, emoji="👥", row=1, custom_id="siege_btn_attack_ops")
    async def btn_attack_ops(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.roll_operator(interaction, "attack", siege.pools["attack_ops"], "⚔️ Your Attacker", ATTACK_COLOR)

    @discord.ui.button(label="Roll Defense Op", style=discord.ButtonStyle.danger, emoji="👥", row=1, custom_id="siege_btn_defense_ops")
    async def btn_defense_ops(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.roll_operator(interaction, "defense", siege.pools["defense_ops"], "🛡️ Your Defender", DEFENSE_COLOR)

    @discord.ui.button(label="Roll Multiple (1-10)", style=discord.ButtonStyle.success, emoji="🎯", row=1, custom_id="siege_btn_multi_ops")
    async def btn_multi_ops(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(MultiOpModal())

    @discord.ui.button(label="Post to Squad", style=discord.ButtonStyle.secondary, emoji="📢", row=2, custom_id="siege_btn_post_squad")
    async def btn_post_squad(self, interaction: discord.Interaction, button: discord.ui.Button):
        embed = last_results.get(interaction.user.id)
        if not embed:
            await interaction.response.send_message("❌ Roll something first, then you can share it.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        error = await post_to_channel(interaction, embed)
        if not error and last_results.get(interaction.user.id) is embed:
            del last_results[interaction.user.id]  # Each roll is shared once
        await interaction.followup.send(error or "📢 Posted your latest roll.", ephemeral=True)

    @discord.ui.button(label="Squad Roll", style=discord.ButtonStyle.success, emoji="🤝", row=2, custom_id="siege_btn_squad_roll")
    async def btn_squad_roll(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.client.get_cog("SquadsCog").open_for(interaction)

    @discord.ui.button(label="Clear Rolls", style=discord.ButtonStyle.secondary, emoji="🧹", row=2, custom_id="siege_btn_clear_spam")
    async def btn_clear_spam(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.bot.is_allowed(interaction):
            await interaction.response.send_message("❌ Only staff can clear shared rolls.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        cleared = 0
        for message_id in posted_messages.pop(interaction.channel_id, ()):
            try:
                await interaction.channel.get_partial_message(message_id).delete()
                cleared += 1
            except discord.HTTPException:
                pass  # Already gone
        await interaction.followup.send(f"🧹 Deleted {cleared} shared roll(s) from this channel.", ephemeral=True)

class SiegeRouletteCog(commands.Cog):
    siegeroulette_group = app_commands.Group(
        name="siegeroulette",
        description="Random strats and operators for Rainbow Six Siege.",
        allowed_installs=app_commands.AppInstallationType(guild=True, user=True),
        allowed_contexts=app_commands.AppCommandContext(guild=True, dm_channel=True, private_channel=True)
    )

    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        await siege.load()

    @siegeroulette_group.command(name="dashboard", description="Opens the buttons for rolling strats and operators.")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def dashboard(self, interaction: discord.Interaction):
        view = SiegeRouletteView(self.bot)
        await interaction.response.send_message(embed=view.build_embed(), view=view)

    @siegeroulette_group.command(name="add_op", description="Adds an operator to the roulette.")
    @app_commands.describe(side="Attack or defense", name="The operator's name")
    @app_commands.choices(side=[
        app_commands.Choice(name="Attack", value="attack"),
        app_commands.Choice(name="Defense", value="defense")
    ])
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_dev()
    async def add_op(self, interaction: discord.Interaction, side: str, name: app_commands.Range[str, 1, 50]):
        name = name.strip()
        if not siege.loaded:
            await interaction.response.send_message(NOT_LOADED, ephemeral=True)
            return
        if not name or not await siege.add_operator(side, name):
            await interaction.response.send_message(f"❌ **{name}** is already in the {side} pool." if name else "❌ Enter a name.", ephemeral=True)
            return
        note = "" if name in OPERATOR_LOADOUTS else "\nℹ️ It isn't in `r6_loadouts.json`, so it will get generic weapons."
        await interaction.response.send_message(f"✅ Added **{name}** to the {side} pool.{note}", ephemeral=True)

    @siegeroulette_group.command(name="remove_op", description="Removes an operator from the roulette.")
    @app_commands.describe(side="Attack or defense", name="The operator's name")
    @app_commands.choices(side=[
        app_commands.Choice(name="Attack", value="attack"),
        app_commands.Choice(name="Defense", value="defense")
    ])
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_dev()
    async def remove_op(self, interaction: discord.Interaction, side: str, name: str):
        if not siege.loaded:
            await interaction.response.send_message(NOT_LOADED, ephemeral=True)
            return
        if not await siege.remove_operator(side, name.strip()):
            await interaction.response.send_message(f"❌ **{truncate(name, 50)}** isn't in the {side} pool.", ephemeral=True)
            return
        await interaction.response.send_message(f"✅ Removed **{name.strip()}** from the {side} pool.", ephemeral=True)

    @siegeroulette_group.command(name="ops_list", description="Shows every operator in the roulette.")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def ops_list(self, interaction: discord.Interaction):
        embed = discord.Embed(title="🎯 Siege Roulette Operators", color=discord.Color.orange())
        for title, pool in (("⚔️ Attackers", siege.pools["attack_ops"]), ("🛡️ Defenders", siege.pools["defense_ops"])):
            embed.add_field(name=f"{title} ({len(pool)})", value=truncate(", ".join(sorted(pool)) or "None", 1024), inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)

async def setup(bot):
    await bot.add_cog(SiegeRouletteCog(bot))
