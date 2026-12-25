import asyncio
import json
import random
import time
import weakref
import discord
from discord import app_commands
from discord.ext import commands

MAX_TEAMS = 32
MAX_TEAM_SIZE = 10
MAX_PLAYERS = 100
NAME_LENGTH = 32
KEEP_SECONDS = 30 * 86400

BYE = -1
ROUND_NAMES = {1: "🏆 Final", 2: "Semifinals", 4: "Quarterfinals"}


class Bracket:
    """Single-elimination bracket, rebuilt from the number of teams and the list of results.

    Teams are indexes in seed order. A match is [team_a, team_b, winner]; None means not known yet.
    Byes go to the top seeds and only ever appear in round one.
    """
    def __init__(self, team_count: int, results: list):
        order = [1]
        while len(order) < team_count:
            mirror = 2 * len(order) + 1
            order = [seed for s in order for seed in (s, mirror - s)]
        slots = [s - 1 if s <= team_count else BYE for s in order]

        self.rounds = [[[slots[i], slots[i + 1], None] for i in range(0, len(slots), 2)]]
        while len(self.rounds[-1]) > 1:
            self.rounds.append([[None, None, None] for _ in range(len(self.rounds[-1]) // 2)])

        # Number the matches that are actually played
        self.numbers = {}
        for r, matches in enumerate(self.rounds):
            for m, match in enumerate(matches):
                if BYE in match:
                    self._advance(r, m, match[0] if match[1] == BYE else match[1])
                else:
                    self.numbers[(r, m)] = len(self.numbers) + 1

        for r, m, side in results:
            self._advance(r, m, self.rounds[r][m][side])

    def _advance(self, r: int, m: int, team: int):
        self.rounds[r][m][2] = team
        if r + 1 < len(self.rounds):
            self.rounds[r + 1][m // 2][m % 2] = team

    def is_ready(self, r: int, m: int) -> bool:
        a, b, winner = self.rounds[r][m]
        return a is not None and b is not None and BYE not in (a, b) and winner is None

    def ready_matches(self) -> list[tuple[int, int]]:
        return [key for key in self.numbers if self.is_ready(*key)]

    @property
    def champion(self) -> int | None:
        return self.rounds[-1][0][2]

    @property
    def runner_up(self) -> int | None:
        a, b, winner = self.rounds[-1][0]
        return None if winner is None else (b if winner == a else a)


# --- State helpers ---
# A tournament's state is a small dict saved as JSON:
#   title, team_size, shuffle, players (names), signups ({user_id: name} or None), teams (lists of names),
#   results ([round, match, side]), selected ([round, match] or None), cancelled

def clean_name(name: str) -> str:
    return " ".join(name.split())[:NAME_LENGTH]

def number_repeats(names: list[str]) -> list[str]:
    """Two people can share a display name; adds a number so both can be told apart."""
    seen, result = {}, []
    for name in names:
        seen[name] = seen.get(name, 0) + 1
        result.append(name if seen[name] == 1 else f"{name[:NAME_LENGTH - 5]} ({seen[name]})")
    return result

def make_teams(players: list[str], team_size: int, shuffle: bool) -> list[list[str]]:
    """Splits players into the fewest teams that respect team_size, keeping sizes as even as possible."""
    players = list(players)
    if shuffle:
        random.shuffle(players)
    count = -(-len(players) // team_size)
    if team_size == 1:
        return [[p] for p in players]
    return [players[i::count] for i in range(count)]

def player_error(count: int, team_size: int) -> str | None:
    teams = -(-count // team_size)
    if teams < 2:
        return f"❌ You need at least {team_size + 1} players for 2 teams of up to {team_size}; there are {count}."
    if teams > MAX_TEAMS or count > MAX_PLAYERS:
        return f"❌ That's too many. The limit is {MAX_TEAMS} teams and {MAX_PLAYERS} players."
    return None

def team_name(state: dict, index: int) -> str:
    team = state["teams"][index]
    return team[0] if state["team_size"] == 1 else f"Team {index + 1}"

def roster_lines(state: dict) -> list[str]:
    return [
        f"**Team {i + 1}**: {discord.utils.escape_markdown(', '.join(team))}"
        for i, team in enumerate(state["teams"])
    ]

def current_match(state: dict, bracket: Bracket) -> tuple[int, int] | None:
    """The match the winner buttons apply to: the host's pick, or else the next one to play."""
    ready = bracket.ready_matches()
    if state["selected"] and tuple(state["selected"]) in ready:
        return tuple(state["selected"])
    return ready[0] if ready else None


# --- Display ---

def render_bracket(state: dict, bracket: Bracket, name_limit: int, current) -> str:
    def show(index):
        if index is None:
            return "*TBD*"
        name = team_name(state, index)
        if len(name) > name_limit:
            name = name[:name_limit - 1] + "…"
        return f"**{discord.utils.escape_markdown(name)}**"

    sections = []
    for r, matches in enumerate(bracket.rounds):
        lines = [f"__{ROUND_NAMES.get(len(matches), f'Round {r + 1}')}__"]
        for m, (a, b, winner) in enumerate(matches):
            if BYE in (a, b):
                lines.append(f"💤 {show(winner)} skips this round")
                continue
            number = f"`{bracket.numbers[(r, m)]:>2}`"
            if winner is not None:
                lines.append(f"✅ {number} {show(winner)} beat {show(b if winner == a else a)}")
            elif (r, m) == current:
                lines.append(f"▶️ {number} {show(a)} vs {show(b)}")
            elif bracket.is_ready(r, m):
                lines.append(f"⚔️ {number} {show(a)} vs {show(b)}")
            else:
                lines.append(f"⏳ {number} {show(a)} vs {show(b)}")
        sections.append("\n".join(lines))
    return "\n\n".join(sections)

def build_embed(state: dict, host_id: int) -> discord.Embed:
    title = f"🏆 {state['title']}"

    if state["cancelled"]:
        return discord.Embed(
            title=title,
            description="🛑 This tournament was cancelled. The host can press **Resume** to bring it back.",
            color=discord.Color.dark_grey()
        )

    if state["teams"] is None:
        names = list(state["signups"].values())
        size = state["team_size"]
        listing = "\n".join(f"{i}. {discord.utils.escape_markdown(n)}" for i, n in enumerate(names, 1))
        if len(listing) > 3500:
            listing = listing[:3500].rsplit("\n", 1)[0] + "\n…"
        embed = discord.Embed(
            title=title,
            description=f"**Sign-ups are open!** Press **Join** to play.\nHosted by <@{host_id}>\n\n" + (listing or "*Nobody has joined yet.*"),
            color=discord.Color.blurple()
        )
        embed.set_footer(text=f"{len(names)} signed up • " + ("Solo players" if size == 1 else f"Teams of up to {size}"))
        return embed

    bracket = Bracket(len(state["teams"]), state["results"])
    current = current_match(state, bracket)
    header = f"Hosted by <@{host_id}>"
    if bracket.champion is not None:
        champion = discord.utils.escape_markdown(team_name(state, bracket.champion))
        runner_up = discord.utils.escape_markdown(team_name(state, bracket.runner_up))
        header = f"🥇 **{champion}** wins the tournament!\n🥈 Runner-up: **{runner_up}**"
        if state["team_size"] > 1:
            header += "\n🎉 " + discord.utils.escape_markdown(", ".join(state["teams"][bracket.champion]))

    # Shorten names only as much as Discord's length limit requires
    for limit in (NAME_LENGTH, 24, 16, 10):
        description = f"{header}\n\n{render_bracket(state, bracket, limit, current)}"
        if len(description) <= 4000:
            break

    embed = discord.Embed(
        title=title,
        description=description,
        color=discord.Color.gold() if bracket.champion is not None else discord.Color.blue()
    )
    if state["team_size"] > 1:
        rosters = "\n".join(roster_lines(state))
        embed.add_field(name="👥 Teams", value=rosters if len(rosters) <= 1024 else "Press **Teams** below to see who's on each team.", inline=False)
    embed.set_footer(text=f"{len(state['teams'])} teams • {len(state['results'])} of {len(bracket.numbers)} matches played")
    return embed

def build_view(tournament_id: int, state: dict) -> discord.ui.View:
    view = discord.ui.View(timeout=None)

    def button(action, label, style=discord.ButtonStyle.secondary, emoji=None, row=0, arg=""):
        view.add_item(TournamentButton(tournament_id, action, arg, label=label, style=style, emoji=emoji, row=row))

    if state["cancelled"]:
        button("resume", "Resume", discord.ButtonStyle.success, "↩️")
        return view

    if state["teams"] is None:
        button("join", "Join", discord.ButtonStyle.success, "✋")
        button("leave", "Leave", emoji="🚪")
        button("start", "Start", discord.ButtonStyle.primary, "🚀")
        button("cancel", "Cancel", discord.ButtonStyle.danger, "🛑")
        return view

    bracket = Bracket(len(state["teams"]), state["results"])
    current = current_match(state, bracket)
    if current:
        r, m = current
        for side in (0, 1):
            name = team_name(state, bracket.rounds[r][m][side])
            # The match is part of the ID, so a late double-click can't decide the next match
            button("win", f"{name} won", discord.ButtonStyle.success, row=0, arg=f"{r}-{m}-{side}")

        ready = bracket.ready_matches()
        if len(ready) > 1:
            options = []
            for key in ready:
                a, b, _ = bracket.rounds[key[0]][key[1]]
                options.append(discord.SelectOption(
                    label=f"Match {bracket.numbers[key]}: {team_name(state, a)} vs {team_name(state, b)}"[:100],
                    value=f"{key[0]}-{key[1]}",
                    default=key == current
                ))
            view.add_item(TournamentSelect(tournament_id, options))

    if state["results"]:
        button("undo", "Undo", emoji="↩️", row=2)
    elif state["shuffle"]:
        button("reshuffle", "Reshuffle", emoji="🔀", row=2)
    if state["team_size"] > 1:
        button("teams", "Teams", emoji="👥", row=2)
    if bracket.champion is None:
        button("cancel", "Cancel", discord.ButtonStyle.danger, "🛑", row=2)
    return view


# --- Actions ---

class ActionError(Exception):
    """A message to show the user instead of applying their action."""

PUBLIC_ACTIONS = {"join", "leave", "teams"}

def apply_action(state: dict, action: str, arg: str, user: discord.abc.User):
    """Updates state in place. Clicks that no longer apply change nothing, so the message just refreshes."""
    if action == "resume":
        state["cancelled"] = False
        return
    if state["cancelled"]:
        return
    if action == "cancel":
        state["cancelled"] = True
        return

    if state["teams"] is None:
        signups = state["signups"]
        if action == "join":
            if str(user.id) in signups:
                raise ActionError("✅ You're already signed up.")
            if player_error(len(signups) + 1, state["team_size"]) and len(signups) + 1 > state["team_size"]:
                raise ActionError("❌ This tournament is full.")
            signups[str(user.id)] = clean_name(user.display_name) or str(user.id)
        elif action == "leave":
            if signups.pop(str(user.id), None) is None:
                raise ActionError("ℹ️ You aren't signed up.")
        elif action == "start":
            players = number_repeats(list(signups.values()))
            if error := player_error(len(players), state["team_size"]):
                raise ActionError(error)
            state["players"] = players
            state["teams"] = make_teams(players, state["team_size"], state["shuffle"])
        return

    bracket = Bracket(len(state["teams"]), state["results"])
    if action == "win":
        r, m, side = map(int, arg.split("-"))
        if (r, m) in bracket.numbers and bracket.is_ready(r, m):
            state["results"].append([r, m, side])
            state["selected"] = None
    elif action == "select":
        state["selected"] = [int(x) for x in arg.split("-")]
    elif action == "undo" and state["results"]:
        r, m, _ = state["results"].pop()
        state["selected"] = [r, m]
    elif action == "reshuffle" and not state["results"] and state["shuffle"]:
        state["teams"] = make_teams(state["players"], state["team_size"], True)
        state["selected"] = None

# One lock per tournament, so simultaneous clicks are applied one after another
_locks: weakref.WeakValueDictionary[int, asyncio.Lock] = weakref.WeakValueDictionary()

async def handle_action(interaction: discord.Interaction, tournament_id: int, action: str, arg: str = ""):
    db = interaction.client.db
    await interaction.response.defer()

    lock = _locks.get(tournament_id)
    if lock is None:
        lock = _locks[tournament_id] = asyncio.Lock()

    async with lock:
        row = await db.async_get_tournament(tournament_id)
        if row is None:
            await interaction.followup.send("❌ This tournament has expired.", ephemeral=True)
            return
        host_id, state = row[0], json.loads(row[1])

        if action not in PUBLIC_ACTIONS and interaction.user.id != host_id and not interaction.client.is_allowed(interaction):
            await interaction.followup.send("❌ Only the tournament host or server staff can do that.", ephemeral=True)
            return

        if action == "teams":
            if state["teams"]:
                embed = discord.Embed(title="👥 Teams", description="\n".join(roster_lines(state))[:4096], color=discord.Color.blue())
                await interaction.followup.send(embed=embed, ephemeral=True)
            return

        try:
            apply_action(state, action, arg, interaction.user)
        except ActionError as e:
            await interaction.followup.send(str(e), ephemeral=True)
            return

        await db.async_save_tournament(tournament_id, json.dumps(state), int(time.time()))
        await interaction.edit_original_response(embed=build_embed(state, host_id), view=build_view(tournament_id, state))


# --- Persistent controls ---
# Everything needed is in the custom_id and the database, so these keep working after a restart.

class TournamentButton(discord.ui.DynamicItem[discord.ui.Button], template=r"tourney:(?P<id>\d+):(?P<action>[a-z]+):(?P<arg>[\d-]*)"):
    def __init__(self, tournament_id: int, action: str, arg: str = "", *, label: str = None, style=discord.ButtonStyle.secondary, emoji=None, row: int = None):
        super().__init__(discord.ui.Button(
            label=label[:80] if label else action.title(), style=style, emoji=emoji, row=row,
            custom_id=f"tourney:{tournament_id}:{action}:{arg}"
        ))
        self.tournament_id = tournament_id
        self.action = action
        self.arg = arg

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), match["action"], match["arg"])

    async def callback(self, interaction: discord.Interaction):
        await handle_action(interaction, self.tournament_id, self.action, self.arg)

class TournamentSelect(discord.ui.DynamicItem[discord.ui.Select], template=r"tourneypick:(?P<id>\d+)"):
    def __init__(self, tournament_id: int, options: list[discord.SelectOption]):
        super().__init__(discord.ui.Select(
            placeholder="Choose which match to report", options=options, row=1, custom_id=f"tourneypick:{tournament_id}"
        ))
        self.tournament_id = tournament_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), item.options)

    async def callback(self, interaction: discord.Interaction):
        await handle_action(interaction, self.tournament_id, "select", interaction.data["values"][0])


class TournamentCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="tournament", description="Runs a knockout tournament. Leave players empty to let people sign up.")
    @app_commands.describe(
        players="Player names separated by commas. Leave empty to let people sign up with a button",
        team_size="Players per team (defaults to 1)",
        use_voice="Add everyone in your current voice channel",
        name="A name for the tournament",
        shuffle="Randomize the matchups (default). Turn off to seed players in the order given, best first"
    )
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def tournament(
        self,
        interaction: discord.Interaction,
        players: str = None,
        team_size: app_commands.Range[int, 1, MAX_TEAM_SIZE] = 1,
        use_voice: bool = False,
        name: app_commands.Range[str, 1, 100] = "Tournament",
        shuffle: bool = True
    ):
        roster = []
        if use_voice:
            member = interaction.guild.get_member(interaction.user.id) if interaction.guild else None
            if not member or not member.voice or not member.voice.channel:
                await interaction.response.send_message("❌ Join a voice channel in this server first, then try again.", ephemeral=True)
                return
            roster = [clean_name(m.display_name) or str(m.id) for m in member.voice.channel.members if not m.bot]

        if players:
            typed = [clean_name(p) for p in players.replace(";", ",").replace("\n", ",").split(",")]
            # Skip repeats, including people already added from voice
            for player in typed:
                if player and player not in roster:
                    roster.append(player)

        roster = number_repeats(roster)

        open_signups = not players and not use_voice
        if not open_signups and (error := player_error(len(roster), team_size)):
            await interaction.response.send_message(error, ephemeral=True)
            return

        state = {
            "title": name,
            "team_size": team_size,
            "shuffle": shuffle,
            "signups": {} if open_signups else None,
            "players": roster,
            "teams": None if open_signups else make_teams(roster, team_size, shuffle),
            "results": [],
            "selected": None,
            "cancelled": False
        }

        await interaction.response.defer()
        now = int(time.time())
        await self.bot.db.async_prune_tournaments(now - KEEP_SECONDS)
        tournament_id = await self.bot.db.async_create_tournament(interaction.guild_id, interaction.user.id, json.dumps(state), now)
        try:
            await interaction.followup.send(embed=build_embed(state, interaction.user.id), view=build_view(tournament_id, state))
        except discord.HTTPException:
            await self.bot.db.async_delete_tournament(tournament_id)
            raise

async def setup(bot):
    await bot.add_cog(TournamentCog(bot))
