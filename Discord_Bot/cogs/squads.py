import asyncio
import json
import logging
import random
import time
import weakref
import discord
from discord import app_commands
from discord.ext import commands
from cogs.siegeroulette import ATTACK_COLOR, DEFENSE_COLOR, pick_loadout, siege
from cogs.utils import SafeModal, clean_name, explain_error, number_repeats, respond, split_names, truncate

log = logging.getLogger("bot.squads")

MAX_TEAMS = 25
MAX_PLAYERS = 100
NAME_LENGTH = 32
SIEGE_TEAM_SIZE = 5
CLOSE_AFTER_SECONDS = 12 * 3600
REMEMBERED_OPS = 3
REMEMBERED_STRATS = 10

SIDES = {"attack": ("⚔️", "Attack"), "defense": ("🛡️", "Defense")}

# --- State ---
# A squad is a small dict saved as JSON:
#   host (user ID), players ({key: name}), team_count, team_size (or None),
#   teams (lists of keys, or None while everyone is one squad), round (0 before the first roll),
#   sides (one per team in this round), picks ({key: {op, loadout, rerolled}}), strats (one per team),
#   recent_ops ({key: latest operators}), recent_strats
# A player's key is their user ID, or "name:<name>" if the host typed them in.

class ActionError(Exception):
    """A message to show the user instead of applying their action."""

def guest_key(name: str) -> str:
    return f"name:{name}"

def is_guest(key: str) -> bool:
    return key.startswith("name:")

def new_squad(host_id: int, players: dict[str, str], team_count: int = 2, team_size: int | None = None) -> dict:
    return {
        "host": host_id, "players": players, "team_count": team_count, "team_size": team_size,
        "teams": None, "round": 0, "sides": [], "picks": {}, "strats": [], "recent_ops": {}, "recent_strats": []
    }

def groups(state: dict) -> list[list[str]]:
    """The teams, or everyone as a single group if they aren't split."""
    return state["teams"] or [list(state["players"])]

def group_of(state: dict, key: str) -> int | None:
    return next((i for i, group in enumerate(groups(state)) if key in group), None)

def clear_round(state: dict):
    state.update(round=0, sides=[], picks={}, strats=[])

def split(state: dict):
    """Random teams, as even as possible, and different from the current ones if there is any other way to split."""
    players = list(state["players"])
    if len(players) < 2:
        raise ActionError("❌ I need at least 2 players to split. Ask your friends to press **Join**.")
    count = -(-len(players) // state["team_size"]) if state["team_size"] else min(state["team_count"], len(players))
    if count < 2:
        raise ActionError(f"❌ {len(players)} players all fit in one team of {state['team_size']}.")
    if count > MAX_TEAMS:
        raise ActionError(f"❌ That would make {count} teams. The limit is {MAX_TEAMS}.")

    before = {frozenset(team) for team in state["teams"] or ()}
    for _ in range(100):
        random.shuffle(players)
        teams = [players[i::count] for i in range(count)]
        if {frozenset(team) for team in teams} != before:
            break
    random.shuffle(teams)  # Or the extra player would always be on Team 1
    state["teams"] = teams
    clear_round(state)

def add_player(state: dict, key: str, name: str):
    """Latecomers go on the smallest team, and get an operator if a round is being played."""
    if len(state["players"]) >= MAX_PLAYERS:
        raise ActionError(f"❌ This squad is full. The limit is {MAX_PLAYERS} players.")
    state["players"][key] = name
    if state["teams"]:
        min(state["teams"], key=len).append(key)
    index = group_of(state, key)
    if state["round"] and len(groups(state)[index]) <= SIEGE_TEAM_SIZE:
        deal(state, key, index)

def remove_player(state: dict, key: str):
    del state["players"][key]
    state["picks"].pop(key, None)
    for team in state["teams"] or ():
        if key in team:
            team.remove(key)

def set_guests(state: dict, names: list[str]):
    """Replaces the typed-in players, leaving the ones that stay where they are."""
    wanted = {guest_key(name): name for name in names}
    for key in [key for key in state["players"] if is_guest(key) and key not in wanted]:
        remove_player(state, key)
    for key, name in wanted.items():
        if key not in state["players"]:
            add_player(state, key, name)

# --- Siege ---

def deal(state: dict, key: str, index: int):
    """Gives a player an operator nobody else on their team has, and not one they just had."""
    side = state["sides"][index]
    pool = siege.pools[f"{side}_ops"]
    taken = {state["picks"][mate]["op"] for mate in groups(state)[index] if mate in state["picks"]}
    recent = state["recent_ops"].get(key, [])
    free = [op for op in pool if op not in taken]
    operator = random.choice([op for op in free if op not in recent] or free or pool)
    state["picks"][key] = {"op": operator, "loadout": pick_loadout(operator, side), "rerolled": False}
    state["recent_ops"][key] = [*recent, operator][-REMEMBERED_OPS:]

def pick_strat(state: dict, side: str) -> str:
    pool = siege.pools[f"{side}_strats"] + siege.pools["general_strats"]
    if not pool:
        return "No strats to pick from. Play it your way."
    strat = random.choice([strat for strat in pool if strat not in state["recent_strats"]] or pool)
    state["recent_strats"] = [*state["recent_strats"], strat][-REMEMBERED_STRATS:]
    return strat

def roll_problem(state: dict) -> str | None:
    """Why this squad can't play a Siege round, or None if it can."""
    teams = state["teams"]
    if teams and len(teams) != 2:
        return "❌ Siege needs exactly 2 teams."
    if not all(groups(state)):
        return "❌ A team is empty. Press **Split** to make new teams."
    if max(map(len, groups(state))) > SIEGE_TEAM_SIZE:
        return f"❌ Siege teams have at most {SIEGE_TEAM_SIZE} players." + ("" if teams else " Press **Split** to play against each other.")
    return None

def roll(state: dict, side: str | None = None):
    """Starts the next round. One squad plays the given side; two teams swap sides every round."""
    if problem := roll_problem(state):
        raise ActionError(problem)
    if state["teams"]:
        sides = state["sides"][::-1] if state["round"] else ["attack", "defense"]
    else:
        sides = [side or "attack"]
    if not all(siege.pools[f"{s}_ops"] for s in sides):
        raise ActionError("❌ There are no operators to pick from.")
    state.update(round=state["round"] + 1, sides=sides, picks={}, strats=[pick_strat(state, s) for s in sides])
    for index, group in enumerate(groups(state)):
        for key in group:
            deal(state, key, index)

def reroll(state: dict, key: str):
    pick = state["picks"].get(key)
    if not pick:
        raise ActionError("❌ You don't have an operator this round.")
    if pick["rerolled"]:
        raise ActionError("❌ You already used your reroll. You get another one next round.")
    deal(state, key, group_of(state, key))
    state["picks"][key]["rerolled"] = True

def secret_strats(state: dict, user_id: int) -> str:
    """The strat of the user's own team. The host also sees those of teams where nobody could look for themselves."""
    if not state["round"]:
        raise ActionError("ℹ️ Nothing has been rolled yet.")
    own = group_of(state, str(user_id))
    visible = [own] if own is not None else []
    if user_id == state["host"]:
        visible += [i for i, group in enumerate(groups(state)) if i != own and all(map(is_guest, group))]
    if not visible:
        raise ActionError("❌ You aren't on a team. Press **Join** to play.")
    return "\n\n".join(f"{SIDES[state['sides'][i]][0]} **Team {i + 1}**, round {state['round']}\n{state['strats'][i]}" for i in visible)

# --- Display ---

def build_embed(state: dict) -> discord.Embed:
    # Shorten names only as much as Discord's limits require
    for limit in (NAME_LENGTH, 20, 12, 8):
        embed = draw(state, limit)
        if len(embed) <= 6000 and len(embed.description) <= 4096 and all(len(field.value) <= 1024 for field in embed.fields):
            break
    return embed

def draw(state: dict, name_limit: int) -> discord.Embed:
    shown = number_repeats(list(state["players"].values()), NAME_LENGTH)
    names = {key: discord.utils.escape_markdown(truncate(name, name_limit)) for key, name in zip(state["players"], shown)}
    host = f"Started by <@{state['host']}>"

    def line(key: str) -> str:
        pick = state["picks"].get(key)
        if not pick:
            return f"• {names[key]}" + (" (plays next round)" if state["round"] else "")
        gun, sidearm, gadget, challenge = pick["loadout"]
        return f"**{names[key]}**: **{pick['op']}**{' 🔁' if pick['rerolled'] else ''}\n{gun} • {sidearm} • {gadget}\n*{challenge}*"

    if not state["round"]:
        embed = discord.Embed(title="👥 Squad", color=discord.Color.blurple())
        if state["teams"]:
            embed.title = "⚔️ Teams"
            embed.color = discord.Color.gold()
            embed.description = host
            for i, team in enumerate(state["teams"], 1):
                embed.add_field(name=f"Team {i} ({len(team)})", value="\n".join(map(line, team)) or "*Empty*")
        else:
            players = "\n".join(map(line, state["players"])) or "*Nobody has joined yet.*"
            embed.description = f"{host}\nPress **Join** to play.\n\n{players}"
        embed.set_footer(text=f"{len(state['players'])} player(s)")
        return embed

    embed = discord.Embed(title=f"🎯 Squad Roll: Round {state['round']}", description=host)
    if state["teams"]:
        embed.color = discord.Color.purple()
        embed.description += "\n🤫 Press **My Strat** to see your team's strat. The other team can't see it."
    else:
        embed.color = ATTACK_COLOR if state["sides"][0] == "attack" else DEFENSE_COLOR
        embed.description += f"\n\n📋 {state['strats'][0]}"
    for i, group in enumerate(groups(state)):
        emoji, side = SIDES[state["sides"][i]]
        embed.add_field(
            name=f"{emoji} Team {i + 1}: {side}" if state["teams"] else f"{emoji} {side}",
            value="\n".join(map(line, group)) or "*Empty*"
        )
    embed.set_footer(text="Don't own your operator? Everyone gets one Reroll per round.")
    return embed

def closed_embed(reason: str) -> discord.Embed:
    return discord.Embed(title="👥 Squad", description=f"{reason} Start a new one with `/teams`.", color=discord.Color.dark_grey())

def build_view(squad_id: int, state: dict) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    style = discord.ButtonStyle

    def button(action, label, emoji, row, color=style.secondary, arg=""):
        view.add_item(SquadButton(squad_id, action, str(arg), label=label, emoji=emoji, row=row, style=color))

    playing, teams = state["round"] > 0, state["teams"]
    button("join", "Join", "✋", 0, style.success)
    button("leave", "Leave", "🚪", 0)
    if playing:
        button("reroll", "Reroll", "🔁", 0, style.primary, state["round"])
        if teams:
            button("strat", "My Strat", "🤫", 0, style.primary)

    # The round is part of the ID, so a double-click can't skip one
    button("split", "Split Again" if teams else "Split", "🔀", 1, style.primary)
    if not teams:
        button("attack", "Roll Attack", "⚔️", 1, style.primary, state["round"])
        button("defense", "Roll Defense", "🛡️", 1, style.danger, state["round"])
    else:
        if len(teams) == 2:
            button("next", "Next Round" if playing else "Roll Siege", "🎯", 1, style.success, state["round"])
        button("merge", "One Squad", "👥", 1)

    button("names", "Type Names", "✏️", 2)
    button("move", "Move Down", "⬇️", 2)
    button("end", "End", "🛑", 2, style.danger)
    return view

# --- Actions ---

ANYONE = {"join", "leave", "reroll", "strat"}

def apply_action(state: dict, action: str, arg: str, user: discord.abc.User):
    """Updates state in place. Clicks that no longer apply change nothing, so the message just refreshes."""
    key = str(user.id)
    if action == "join":
        if key in state["players"]:
            raise ActionError("✅ You're already in.")
        add_player(state, key, clean_name(user.display_name, NAME_LENGTH) or key)
    elif action == "leave":
        if key not in state["players"]:
            raise ActionError("ℹ️ You aren't in this squad.")
        remove_player(state, key)
    elif action == "split":
        split(state)
    elif action == "merge":
        state["teams"] = None
        clear_round(state)
    elif arg == str(state["round"]):
        if action == "reroll":
            reroll(state, key)
        elif action == "next" and state["teams"]:
            roll(state)
        elif action in SIDES and not state["teams"]:
            roll(state, action)

# One lock per squad, so simultaneous clicks are applied one after another
_locks: weakref.WeakValueDictionary[int, asyncio.Lock] = weakref.WeakValueDictionary()

def lock_for(squad_id: int) -> asyncio.Lock:
    lock = _locks.get(squad_id)
    if lock is None:
        lock = _locks[squad_id] = asyncio.Lock()
    return lock

async def load(interaction: discord.Interaction, squad_id: int, action: str) -> dict | None:
    """The squad, or None after telling the user why they can't do this."""
    db = interaction.client.db
    row = await db.async_get_squad(squad_id)
    if row is None or row[1] < time.time() - CLOSE_AFTER_SECONDS:
        await db.async_delete_squad(squad_id)
        reason = "This squad was closed because nobody used it for a while."
        if interaction.response.is_done():
            await interaction.edit_original_response(embed=closed_embed(reason), view=None)
        else:
            await interaction.response.edit_message(embed=closed_embed(reason), view=None)
        return None
    state = json.loads(row[0])
    if action in ANYONE or interaction.user.id == state["host"] or (action == "end" and interaction.client.is_allowed(interaction)):
        return state
    await respond(interaction, f"❌ Only <@{state['host']}> can do that. You can start your own squad with `/teams`.")
    return None

async def save_and_show(interaction: discord.Interaction, squad_id: int, state: dict):
    await interaction.client.db.async_save_squad(squad_id, json.dumps(state), int(time.time()))
    await interaction.edit_original_response(embed=build_embed(state), view=build_view(squad_id, state))

async def handle_action(interaction: discord.Interaction, squad_id: int, action: str, arg: str):
    if action == "names":
        # Discord only accepts a form as the first reply, so this can't be deferred
        if state := await load(interaction, squad_id, action):
            await interaction.response.send_modal(NamesModal(squad_id, state))
        return

    await interaction.response.defer()
    async with lock_for(squad_id):
        state = await load(interaction, squad_id, action)
        if state is None:
            return
        try:
            if action == "strat":
                await interaction.followup.send(secret_strats(state, interaction.user.id), ephemeral=True)
            elif action == "end":
                await interaction.client.db.async_delete_squad(squad_id)
                await interaction.edit_original_response(embed=closed_embed("This squad has ended."), view=None)
            elif action == "move":
                await repost(interaction, build_embed(state), build_view(squad_id, state))
            else:
                apply_action(state, action, arg, interaction.user)
                await save_and_show(interaction, squad_id, state)
        except ActionError as e:
            await interaction.followup.send(str(e), ephemeral=True)

async def repost(interaction: discord.Interaction, embed: discord.Embed, view: discord.ui.View):
    """Moves the message that was clicked to the bottom of the chat."""
    # Post the new one first, so a failure can't leave people without a message
    await interaction.followup.send(embed=embed, view=view)
    try:
        await interaction.delete_original_response()
    except discord.HTTPException as e:
        log.info("Could not delete an old message after moving it down: %s", e)
        await interaction.edit_original_response(embed=discord.Embed(description="⬇️ This moved down."), view=None)

class NamesModal(SafeModal, title="Players who can't press Join"):
    names = discord.ui.TextInput(
        label="Names, separated by commas", style=discord.TextStyle.paragraph, required=False, max_length=4000,
        placeholder="Delete a name to take them out"
    )

    def __init__(self, squad_id: int, state: dict):
        super().__init__()
        self.squad_id = squad_id
        self.names.default = ", ".join(name for key, name in state["players"].items() if is_guest(key))

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer()
        async with lock_for(self.squad_id):
            state = await load(interaction, self.squad_id, "names")
            if state is None:
                return
            try:
                set_guests(state, [clean_name(name, NAME_LENGTH) for name in split_names(self.names.value)])
            except ActionError as e:
                await interaction.followup.send(str(e), ephemeral=True)
                return
            await save_and_show(interaction, self.squad_id, state)

# Everything needed is in the custom_id and the database, so these keep working after a restart.
class SquadButton(discord.ui.DynamicItem[discord.ui.Button], template=r"squad:(?P<id>\d+):(?P<action>[a-z]+):(?P<arg>\d*)"):
    def __init__(self, squad_id: int, action: str, arg: str = "", *, label: str = None, style=discord.ButtonStyle.secondary, emoji=None, row: int = None):
        super().__init__(discord.ui.Button(
            label=label or action.title(), style=style, emoji=emoji, row=row, custom_id=f"squad:{squad_id}:{action}:{arg}"
        ))
        self.squad_id = squad_id
        self.action = action
        self.arg = arg

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), match["action"], match["arg"])

    async def callback(self, interaction: discord.Interaction):
        try:
            await handle_action(interaction, self.squad_id, self.action, self.arg)
        except Exception as e:
            log.exception("Error with squad button %s", self.action)
            await respond(interaction, explain_error(e))

# --- Commands ---

async def gather_players(interaction: discord.Interaction, typed: str | None, use_voice: bool) -> dict[str, str] | None:
    """The players named in a command, as {key: name}, or None after telling the user what went wrong."""
    roster = {}
    if use_voice:
        if not interaction.guild_id or not interaction.client.get_guild(interaction.guild_id):
            await respond(interaction, "❌ I can only see voice channels in servers I'm in. Leave that option off and let people press **Join**.")
            return None
        member = interaction.guild.get_member(interaction.user.id)
        if not member or not member.voice or not member.voice.channel:
            await respond(interaction, "❌ Join a voice channel in this server first, then try again.")
            return None
        roster = {str(m.id): clean_name(m.display_name, NAME_LENGTH) or str(m.id) for m in member.voice.channel.members if not m.bot}
    # Skip names typed twice and people already added from voice
    in_voice = set(roster.values())
    for name in (clean_name(name, NAME_LENGTH) for name in split_names(typed or "")):
        if name not in in_voice:
            roster[guest_key(name)] = name
    if len(roster) > MAX_PLAYERS:
        await respond(interaction, f"❌ That's too many. The limit is {MAX_PLAYERS} players.")
        return None
    return roster

class SquadsCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def open(self, interaction: discord.Interaction, state: dict):
        """Posts the Join screen."""
        if not interaction.response.is_done():
            await interaction.response.defer()
        now = int(time.time())
        await self.bot.db.async_prune_squads(now - CLOSE_AFTER_SECONDS)
        squad_id = await self.bot.db.async_create_squad(json.dumps(state), now)
        try:
            await interaction.followup.send(embed=build_embed(state), view=build_view(squad_id, state))
        except discord.HTTPException:
            await self.bot.db.async_delete_squad(squad_id)
            raise

    async def open_for(self, interaction: discord.Interaction, team_count: int = 2, team_size: int | None = None):
        """Posts a Join screen that only has the host on it."""
        user = interaction.user
        name = clean_name(user.display_name, NAME_LENGTH) or str(user.id)
        await self.open(interaction, new_squad(user.id, {str(user.id): name}, team_count, team_size))

    async def open_match(self, interaction: discord.Interaction, players: dict[str, str], teams: list[list[str]]):
        """Posts a Squad Roll for teams that were already made, like a tournament match."""
        state = new_squad(interaction.user.id, players)
        state["teams"] = teams
        try:
            roll(state)
        except ActionError as e:
            await respond(interaction, str(e))
            return
        await self.open(interaction, state)

    @app_commands.command(name="teams", description="Splits people into random, even teams for any game. Friends can press Join.")
    @app_commands.describe(
        players="Names separated by commas, to split right away. Leave empty to let people press Join",
        team_count="How many teams to make (2 if left empty)",
        team_size="Most players per team. Used instead of team_count",
        use_voice="Add everyone in your current voice channel and split right away"
    )
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def teams(
        self,
        interaction: discord.Interaction,
        players: str = None,
        team_count: app_commands.Range[int, 2, MAX_TEAMS] = 2,
        team_size: app_commands.Range[int, 1, 100] = None,
        use_voice: bool = False
    ):
        if not players and not use_voice:
            await self.open_for(interaction, team_count, team_size)
            return

        roster = await gather_players(interaction, players, use_voice)
        if roster is None:
            return
        state = new_squad(interaction.user.id, roster, team_count, team_size)
        try:
            split(state)
        except ActionError as e:
            await respond(interaction, str(e))
            return
        await self.open(interaction, state)

async def setup(bot):
    bot.add_dynamic_items(SquadButton)
    await bot.add_cog(SquadsCog(bot))
