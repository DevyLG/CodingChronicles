import asyncio
import json
import logging
import random
import time
import weakref
from collections import Counter
from itertools import combinations
import discord
from discord import app_commands
from discord.ext import commands
from cogs.squads import MAX_PLAYERS, NAME_LENGTH, SIEGE_TEAM_SIZE, gather_players, guest_key, is_guest, repost
from cogs.utils import SafeModal, clean_name, explain_error, number_repeats, respond, split_names

log = logging.getLogger("bot.tournament")

MAX_TEAMS = 32
TEAM_SIZES = (1, 2, 3, 4, 5, 6, 8, 10)
KEEP_SECONDS = 30 * 86400
SCOREBOARD_LINES = 12

BYE = -1
ROUND_NAMES = {1: "🏆 Final", 2: "Semifinals", 4: "Quarterfinals"}
SIDES = (("🔵", "Blue"), ("🟠", "Orange"))

# What the host can pick on the Join screen: label, short description, explanation, settings
FORMATS = {
    "mix3": (
        "Mix-Up: first to 3", "New random teams every match. A shorter night.",
        "You get **new random teams every match**. Everyone on the winning team scores a point, and the first player to **3** wins.",
        {"mode": "mixup", "target": 3}
    ),
    "mix5": (
        "Mix-Up: first to 5", "New random teams every match. A longer night.",
        "You get **new random teams every match**. Everyone on the winning team scores a point, and the first player to **5** wins.",
        {"mode": "mixup", "target": 5}
    ),
    "knockout": (
        "Knockout", "Same teams all night. Lose and you're out.",
        "You keep **the same team all night**. Lose and you're out, until the final, which is best of 3.",
        {"mode": "knockout", "final_wins": 2}
    ),
}


class Bracket:
    """Single-elimination bracket, rebuilt from the number of teams and the list of results.

    The final can take several wins, and every other match takes one.

    Teams are indexes in seed order. A match is [team_a, team_b, winner]; None means not known yet.
    Byes go to the top seeds and only ever appear in round one.
    """
    def __init__(self, team_count: int, results: list, final_wins: int = 1):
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

        self.final_score = [0, 0]
        for r, m, side in results:
            if r + 1 == len(self.rounds):
                self.final_score[side] += 1
                if self.final_score[side] < final_wins:
                    continue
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


# --- State ---
# A tournament's state is a small dict saved as JSON:
#   title, mode ("mixup" or "knockout"), team_size, signups ({key: name}), cancelled, rematch (Play Again was used)
#   A player's key is their user ID, or "name:<name>" if the host typed them in.
# Mix-Up:
#   target (points to win), started, match ({teams: two lists of keys, bench: keys}, or None if nobody can play),
#   history (finished matches, with the winning side), champion (key or None)
# Knockout:
#   final_wins, players (names), keys ({name: key}), teams (lists of names, or None before the start), shuffle,
#   results ([round, match, side] for every win), selected ([round, match] or None)
# Tournaments from before Mix-Up existed have no mode, final_wins or keys, and signups can be None.

class ActionError(Exception):
    """A message to show the user instead of applying their action."""

def new_tournament(title: str, signups: dict[str, str], team_size: int = SIEGE_TEAM_SIZE, choice: str = "mix3") -> dict:
    return {
        "title": title, "team_size": team_size, "signups": signups, "cancelled": False, "rematch": False,
        "target": 3, "started": False, "match": None, "history": [], "champion": None,
        "final_wins": 2, "players": [], "keys": {}, "teams": None, "shuffle": True, "results": [], "selected": None,
        **FORMATS[choice][3]
    }

def is_mixup(state: dict) -> bool:
    return state.get("mode") == "mixup"

def has_started(state: dict) -> bool:
    return state["started"] if is_mixup(state) else state["teams"] is not None

def current_format(state: dict) -> str:
    return f"mix{state['target']}" if is_mixup(state) else "knockout"

def shown_names(state: dict, limit: int = NAME_LENGTH) -> dict[str, str]:
    """What to call each player, keeping people with the same name apart."""
    return dict(zip(state["signups"], number_repeats([name[:limit] for name in state["signups"].values()], NAME_LENGTH)))

# --- Mix-Up ---

def scores(state: dict) -> Counter:
    return Counter(key for match in state["history"] for key in match["teams"][match["winner"]])

def leaders(state: dict) -> list[str]:
    """The players in front, once at least one of them has enough points to win. More than one means a tiebreaker."""
    points = scores(state)
    top = max((points[key] for key in state["signups"]), default=0)
    return [key for key in state["signups"] if points[key] == top] if top >= state["target"] else []

def draw_match(state: dict, avoid: list[list[str]] | None = None) -> dict | None:
    """Two random, even teams, favoring people who haven't been teammates yet.

    With too many players for one match, those who have played least go first. Tied leaders always face each other.
    """
    if len(state["signups"]) < 2:
        return None
    tied = leaders(state)
    played = Counter(key for match in state["history"] for team in match["teams"] for key in team)
    order = random.sample(list(state["signups"]), len(state["signups"]))
    order.sort(key=lambda key: (key not in tied, played[key]))
    spots = 2 * state["team_size"]
    playing, bench = order[:spots], order[spots:]

    together = Counter(frozenset(pair) for match in state["history"] for team in match["teams"] for pair in combinations(team, 2))
    if avoid is None and state["history"]:
        avoid = state["history"][-1]["teams"]
    old = {frozenset(team) for team in avoid or ()}

    def repeats(teams):
        return {frozenset(team) for team in teams} == old, sum(together[frozenset(pair)] for team in teams for pair in combinations(team, 2))

    options = []
    for _ in range(100):
        random.shuffle(playing)
        playing.sort(key=lambda key: key not in tied)  # Dealt out in turns, so tied leaders end up on both teams
        options.append([playing[::2], playing[1::2]])
    teams = min(options, key=repeats)
    random.shuffle(teams)  # Or the extra player would always be on Blue
    return {"teams": teams, "bench": bench}

def settle(state: dict):
    """Crowns the champion, or draws the next match if there isn't one yet."""
    ahead = leaders(state)
    state["champion"] = ahead[0] if len(ahead) == 1 else None
    state["match"] = None if state["champion"] else draw_match(state)

def add_player(state: dict, key: str, name: str):
    """Latecomers start on 0 points and fill up the smaller team, or wait for the next match."""
    if len(state["signups"]) >= MAX_PLAYERS:
        raise ActionError(f"❌ This tournament is full. The limit is {MAX_PLAYERS} players.")
    state["signups"][key] = name
    if not has_started(state):
        return
    if not state["match"]:
        settle(state)
        return
    smaller = min(state["match"]["teams"], key=len)
    (smaller if len(smaller) < state["team_size"] else state["match"]["bench"]).append(key)

def remove_player(state: dict, key: str):
    """The match goes on without them, unless that leaves a team empty or settles a tiebreaker."""
    tiebreaker = has_started(state) and len(leaders(state)) > 1
    del state["signups"][key]
    if not has_started(state) or not state["match"]:
        return
    for group in (*state["match"]["teams"], state["match"]["bench"]):
        if key in group:
            group.remove(key)
    if tiebreaker or not all(state["match"]["teams"]):
        settle(state)

def undo_match(state: dict):
    """Goes back to the last match, with only the people who are still here."""
    last = state["history"].pop()
    here = state["signups"]
    teams = [[key for key in team if key in here] for team in last["teams"]]
    state["champion"] = None
    if all(teams):
        state["match"] = {"teams": teams, "bench": [key for key in here if key not in teams[0] + teams[1]]}
    else:
        settle(state)

# --- Knockout ---

def make_teams(players: list[str], team_size: int, shuffle: bool) -> list[list[str]]:
    """Splits players into the fewest teams that respect team_size, but at least 2, as even as possible."""
    players = list(players)
    if shuffle:
        random.shuffle(players)
    count = max(2, -(-len(players) // team_size))
    return [players[i::count] for i in range(count)]

def bracket_of(state: dict) -> Bracket:
    return Bracket(len(state["teams"]), state["results"], state.get("final_wins", 1))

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

def teams_playing(state: dict) -> tuple[dict[str, str], list[list[str]]] | None:
    """The players ({key: name}) and two teams of the match being played, or None between matches."""
    if is_mixup(state):
        if not state["match"]:
            return None
        names, teams = shown_names(state), state["match"]["teams"]
    else:
        bracket = bracket_of(state)
        if not (current := current_match(state, bracket)):
            return None
        rosters = [state["teams"][index] for index in bracket.rounds[current[0]][current[1]][:2]]
        keys = state.get("keys") or {}
        names = {keys.get(name, guest_key(name)): name for team in rosters for name in team}
        teams = [[keys.get(name, guest_key(name)) for name in team] for team in rosters]
    return {key: names[key] for team in teams for key in team}, [list(team) for team in teams]

# --- Display ---

def bold(name: str) -> str:
    return f"**{discord.utils.escape_markdown(name)}**"

def render_bracket(state: dict, bracket: Bracket, name_limit: int, current) -> str:
    def show(index):
        if index is None:
            return "*TBD*"
        name = team_name(state, index)
        if len(name) > name_limit:
            name = name[:name_limit - 1] + "…"
        return bold(name)

    sections = []
    for r, matches in enumerate(bracket.rounds):
        best_of_3 = r + 1 == len(bracket.rounds) and state.get("final_wins", 1) > 1
        lines = [f"__{ROUND_NAMES.get(len(matches), f'Round {r + 1}')}__" + (" (best of 3)" if best_of_3 else "")]
        for m, (a, b, winner) in enumerate(matches):
            if BYE in (a, b):
                lines.append(f"💤 {show(winner)} skips this round")
                continue
            number = f"`{bracket.numbers[(r, m)]:>2}`"
            score = f" ({max(bracket.final_score)}-{min(bracket.final_score)})" if best_of_3 else ""
            if winner is not None:
                lines.append(f"✅ {number} {show(winner)} beat {show(b if winner == a else a)}{score}")
            elif (r, m) == current:
                lines.append(f"▶️ {number} {show(a)} vs {show(b)}")
            elif bracket.is_ready(r, m):
                lines.append(f"⚔️ {number} {show(a)} vs {show(b)}")
            else:
                lines.append(f"⏳ {number} {show(a)} vs {show(b)}")
        sections.append("\n".join(lines))
    return "\n\n".join(sections)

def scoreboard(state: dict, names: dict[str, str]) -> str:
    points = scores(state)
    ranking = sorted(names, key=lambda key: -points[key])
    lines = []
    for key in ranking[:SCOREBOARD_LINES]:
        rank = sum(points[other] > points[key] for other in names)
        medal = "🥇🥈🥉"[rank] if rank < 3 and points[key] else "▫️"
        dots = "●" * points[key] + "○" * (state["target"] - points[key])
        lines.append(f"{medal} `{dots}` {bold(names[key])}")
    if len(ranking) > SCOREBOARD_LINES:
        lines.append(f"…and {len(ranking) - SCOREBOARD_LINES} more")
    return "\n".join(lines)

def build_embed(state: dict, host_id: int) -> discord.Embed:
    if state["cancelled"]:
        return discord.Embed(
            title=f"🏆 {state['title']}",
            description="🛑 This tournament was cancelled. The host can press **Resume** to bring it back.",
            color=discord.Color.dark_grey()
        )
    draw = draw_signups if not has_started(state) else draw_mixup if is_mixup(state) else draw_knockout
    # Shorten names only as much as Discord's limits require
    for limit in (NAME_LENGTH, 24, 16, 10):
        embed = draw(state, host_id, limit)
        if len(embed) <= 6000 and len(embed.description) <= 4096 and all(len(field.value) <= 1024 for field in embed.fields):
            break
    return embed

def draw_signups(state: dict, host_id: int, name_limit: int) -> discord.Embed:
    listing = "\n".join(f"• {discord.utils.escape_markdown(name)}" for name in shown_names(state, name_limit).values())
    embed = discord.Embed(
        title=f"🏆 {state['title']}",
        description=f"Hosted by <@{host_id}>\nPress **Join** to play.\n\n{FORMATS[current_format(state)][2]}",
        color=discord.Color.blurple()
    )
    if len(listing) > 1024:
        listing = listing[:1020].rsplit("\n", 1)[0] + "\n…"
    embed.add_field(name=f"👥 Players ({len(state['signups'])})", value=listing or "*Nobody has joined yet.*")
    size = state["team_size"]
    embed.set_footer(text=f"Up to {size}v{size}. The host presses Start when everyone is in.")
    return embed

def draw_mixup(state: dict, host_id: int, name_limit: int) -> discord.Embed:
    names = shown_names(state, name_limit)
    number = len(state["history"]) + 1

    if state["champion"]:
        champion = names[state["champion"]]
        wins = scores(state)[state["champion"]]
        played = sum(state["champion"] in team for match in state["history"] for team in match["teams"])
        embed = discord.Embed(
            title=f"🏆 {state['title']}",
            description=f"# 👑 {discord.utils.escape_markdown(champion)} wins!\nThey won {wins} of the {played} matches they played.",
            color=discord.Color.gold()
        )
        embed.add_field(name="📊 Final scores", value=scoreboard(state, names), inline=False)
        embed.set_footer(text=f"{len(state['history'])} matches played")
        return embed

    embed = discord.Embed(title=f"🏆 {state['title']}: Match {number}", color=discord.Color.blue())
    lines = [f"Hosted by <@{host_id}>. First to **{state['target']}** points wins."]
    if state["history"]:
        emoji, side = SIDES[state["history"][-1]["winner"]]
        lines.append(f"Last match: {emoji} {side} won.")
    if not state["match"]:
        lines.append("\n⏳ **Waiting for at least 2 players.** Press **Join** to play.")
        embed.description = "\n".join(lines)
        if names:
            embed.add_field(name="📊 Scoreboard", value=scoreboard(state, names), inline=False)
        return embed

    if len(leaders(state)) > 1:
        embed.color = discord.Color.red()
        lines.append("\n🔥 **Tiebreaker!** The leaders are on opposite teams.")
    embed.description = "\n".join(lines)
    for (emoji, side), team in zip(SIDES, state["match"]["teams"]):
        embed.add_field(name=f"{emoji} {side}", value="\n".join(bold(names[key]) for key in team))
    if bench := state["match"]["bench"]:
        text = ", ".join(discord.utils.escape_markdown(names[key]) for key in bench)
        embed.add_field(name="🪑 Up next", value=text if len(text) <= 1024 else f"{len(bench)} players", inline=False)
    embed.add_field(name="📊 Scoreboard", value=scoreboard(state, names), inline=False)
    embed.set_footer(text="Everyone on the winning team gets a point. Then the teams change.")
    return embed

def draw_knockout(state: dict, host_id: int, name_limit: int) -> discord.Embed:
    bracket = bracket_of(state)
    current = current_match(state, bracket)
    embed = discord.Embed(title=f"🏆 {state['title']}", color=discord.Color.blue())
    header = f"Hosted by <@{host_id}>"
    if bracket.champion is not None:
        embed.color = discord.Color.gold()
        header = f"# 👑 {discord.utils.escape_markdown(team_name(state, bracket.champion))} wins!"
        if state["team_size"] > 1:
            header += "\n🎉 " + discord.utils.escape_markdown(", ".join(state["teams"][bracket.champion]))
        header += f"\n🥈 Runner-up: {bold(team_name(state, bracket.runner_up))}"
    embed.description = f"{header}\n\n{render_bracket(state, bracket, name_limit, current)}"

    if current:
        is_final = current[0] + 1 == len(bracket.rounds)
        for side, index in enumerate(bracket.rounds[current[0]][current[1]][:2]):
            wins = f" ({bracket.final_score[side]} won)" if is_final and state.get("final_wins", 1) > 1 else ""
            players = "\n".join(bold(name) for name in state["teams"][index])
            embed.add_field(name=f"{SIDES[side][0]} {team_name(state, index)}{wins}", value=players)
    done = sum(bracket.rounds[r][m][2] is not None for r, m in bracket.numbers)
    embed.set_footer(text=f"{len(state['teams'])} teams • {done} of {len(bracket.numbers)} matches decided")
    return embed

def build_view(tournament_id: int, state: dict) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    style = discord.ButtonStyle

    def button(action, label, emoji, row, color=style.secondary, arg=""):
        view.add_item(TournamentButton(tournament_id, action, arg, label=label, style=color, emoji=emoji, row=row))

    if state["cancelled"]:
        button("resume", "Resume", "↩️", 0, style.success)
        return view

    if not has_started(state):
        button("join", "Join", "✋", 0, style.success)
        button("leave", "Leave", "🚪", 0)
        button("start", "Start", "🚀", 0, style.primary)
        chosen = current_format(state)
        view.add_item(TournamentSetup(tournament_id, "format", [
            discord.SelectOption(label=label, value=key, description=short, default=key == chosen)
            for key, (label, short, _, _) in FORMATS.items()
        ], row=1))
        # Tournaments from before this menu existed can have a size that isn't in it
        view.add_item(TournamentSetup(tournament_id, "size", [
            discord.SelectOption(label=f"Teams of up to {size} ({size}v{size})", value=str(size), default=size == state["team_size"])
            for size in sorted({*TEAM_SIZES, state["team_size"]})
        ], row=2))
        button("edit", "Edit Players", "✏️", 3)
        button("move", "Move Down", "⬇️", 3)
        button("cancel", "Cancel", "🛑", 3, style.danger)
        return view

    playing = teams_playing(state)
    can_roll = playing and max(map(len, playing[1])) <= SIEGE_TEAM_SIZE
    if is_mixup(state):
        finished = state["champion"] is not None
        if playing:
            # The match is part of the ID, so a late double-click can't decide the next one
            for side, (emoji, name) in enumerate(SIDES):
                button("win", f"{name} Won", emoji, 0, style.success, f"{len(state['history'])}-{side}")
        if not finished:
            button("join", "Join", "✋", 1)
            button("leave", "Leave", "🚪", 1)
            button("edit", "Edit Players", "✏️", 1)
        if playing:
            button("reshuffle", "Reshuffle", "🔀", 1)
        undoable, undo_row = bool(state["history"]), 1
    else:
        bracket = bracket_of(state)
        finished = bracket.champion is not None
        if current := current_match(state, bracket):
            r, m = current
            for side in (0, 1):
                name = team_name(state, bracket.rounds[r][m][side])
                button("win", f"{name} Won", SIDES[side][0], 0, style.success, f"{r}-{m}-{side}-{len(state['results'])}")
            ready = bracket.ready_matches()
            if len(ready) > 1:
                view.add_item(TournamentSelect(tournament_id, [
                    discord.SelectOption(
                        label=f"Match {bracket.numbers[key]}: " + " vs ".join(team_name(state, i) for i in bracket.rounds[key[0]][key[1]][:2]),
                        value=f"{key[0]}-{key[1]}",
                        default=key == current
                    ) for key in ready
                ]))
        undoable, undo_row = bool(state["results"]), 2
        if not undoable and state["shuffle"]:
            button("reshuffle", "Reshuffle", "🔀", 2)
        if state["team_size"] > 1:
            button("teams", "All Teams", "👥", 2)

    if can_roll:
        button("siege", "Roll Siege", "🎯", 0, style.primary)
    if finished and not state.get("rematch"):
        button("again", "Play Again", "🔁", 0, style.success)
    if undoable:
        button("undo", "Undo", "↩️", undo_row)
    button("move", "Move Down", "⬇️", 2)
    if not finished:
        button("cancel", "Cancel", "🛑", 2, style.danger)
    return view

# --- Actions ---

PUBLIC_ACTIONS = {"join", "leave", "teams"}

def apply_action(state: dict, action: str, arg: str, user: discord.abc.User):
    """Updates state in place. Clicks that no longer apply change nothing, so the message just refreshes."""
    if action == "resume":
        state["cancelled"] = False
    elif state["cancelled"]:
        return
    elif action == "cancel":
        state["cancelled"] = True
    elif action in ("join", "leave"):
        join_or_leave(state, action, user)
    elif not has_started(state):
        set_up(state, action, arg)
    elif is_mixup(state):
        play_mixup(state, action, arg)
    else:
        play_knockout(state, action, arg)

def join_or_leave(state: dict, action: str, user: discord.abc.User):
    if has_started(state) and (not is_mixup(state) or state["champion"]):
        return
    key = str(user.id)
    if action == "join":
        if key in state["signups"]:
            raise ActionError("✅ You're already in.")
        add_player(state, key, clean_name(user.display_name, NAME_LENGTH) or key)
    else:
        if key not in state["signups"]:
            raise ActionError("ℹ️ You aren't in this tournament.")
        remove_player(state, key)

def set_up(state: dict, action: str, arg: str):
    if action == "format" and arg in FORMATS:
        state.update(FORMATS[arg][3])
    elif action == "size":
        state["team_size"] = int(arg)
    elif action == "start":
        count = len(state["signups"])
        if count < 2:
            raise ActionError("❌ You need at least 2 players. Ask your friends to press **Join**.")
        if is_mixup(state):
            state.update(started=True, history=[])
            settle(state)
            return
        teams = -(-count // state["team_size"])
        if teams > MAX_TEAMS:
            raise ActionError(f"❌ That would make {teams} teams, and the limit is {MAX_TEAMS}. Pick a bigger team size.")
        names = shown_names(state)
        state["keys"] = {name: key for key, name in names.items()}
        state["players"] = list(names.values())
        state["teams"] = make_teams(state["players"], state["team_size"], state["shuffle"])

def play_mixup(state: dict, action: str, arg: str):
    if action == "win" and state["match"]:
        number, side = map(int, arg.split("-"))
        if number == len(state["history"]):
            state["history"].append({**state["match"], "winner": side})
            settle(state)
    elif action == "undo" and state["history"]:
        undo_match(state)
    elif action == "reshuffle" and state["match"]:
        state["match"] = draw_match(state, avoid=state["match"]["teams"])

def play_knockout(state: dict, action: str, arg: str):
    bracket = bracket_of(state)
    if action == "win":
        # Messages from before best of 3 don't have the number of results at the end
        r, m, side, *count = map(int, arg.split("-"))
        if (r, m) in bracket.numbers and bracket.is_ready(r, m) and count in ([], [len(state["results"])]):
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

def lock_for(tournament_id: int) -> asyncio.Lock:
    lock = _locks.get(tournament_id)
    if lock is None:
        lock = _locks[tournament_id] = asyncio.Lock()
    return lock

async def load(interaction: discord.Interaction, tournament_id: int, action: str) -> tuple[int, dict] | None:
    """The host's ID and the state, or None after telling the user why they can't do this."""
    row = await interaction.client.db.async_get_tournament(tournament_id)
    if row is None:
        await respond(interaction, "❌ This tournament has expired. Start a new one with `/tournament`.")
        return None
    if action not in PUBLIC_ACTIONS and interaction.user.id != row[0] and not interaction.client.is_allowed(interaction):
        await respond(interaction, "❌ Only the tournament host or server staff can do that.")
        return None
    return row[0], json.loads(row[1])

async def save_and_show(interaction: discord.Interaction, tournament_id: int, host_id: int, state: dict):
    await interaction.client.db.async_save_tournament(tournament_id, json.dumps(state), int(time.time()))
    await interaction.edit_original_response(embed=build_embed(state, host_id), view=build_view(tournament_id, state))

async def post(interaction: discord.Interaction, host_id: int, state: dict):
    """Saves a new tournament and posts its Join screen."""
    db, now = interaction.client.db, int(time.time())
    await db.async_prune_tournaments(now - KEEP_SECONDS)
    tournament_id = await db.async_create_tournament(interaction.guild_id, host_id, json.dumps(state), now)
    try:
        await interaction.followup.send(embed=build_embed(state, host_id), view=build_view(tournament_id, state))
    except discord.HTTPException:
        await db.async_delete_tournament(tournament_id)
        raise

async def play_again(interaction: discord.Interaction, tournament_id: int, host_id: int, state: dict):
    """Opens a new Join screen with the same people, and leaves the result where it is."""
    if state.get("rematch"):
        return
    signups = state["signups"] or {guest_key(name): name for name in state["players"]}
    await post(interaction, host_id, new_tournament(state["title"], signups, state["team_size"], current_format(state)))
    state["rematch"] = True
    await save_and_show(interaction, tournament_id, host_id, state)

async def handle_action(interaction: discord.Interaction, tournament_id: int, action: str, arg: str = ""):
    if action == "edit":
        # Discord only accepts a form as the first reply, so this can't be deferred
        if loaded := await load(interaction, tournament_id, action):
            await interaction.response.send_modal(PlayersModal(tournament_id, loaded[1]))
        return

    await interaction.response.defer()
    async with lock_for(tournament_id):
        loaded = await load(interaction, tournament_id, action)
        if loaded is None:
            return
        host_id, state = loaded
        if action == "teams":
            if state["teams"]:
                embed = discord.Embed(title="👥 Teams", description="\n".join(roster_lines(state))[:4096], color=discord.Color.blue())
                await interaction.followup.send(embed=embed, ephemeral=True)
        elif action == "move":
            await repost(interaction, build_embed(state, host_id), build_view(tournament_id, state))
        elif action == "again":
            await play_again(interaction, tournament_id, host_id, state)
        elif action == "siege":
            squads = interaction.client.get_cog("SquadsCog")
            if squads and has_started(state) and (playing := teams_playing(state)):
                await squads.open_match(interaction, *playing)
        else:
            try:
                apply_action(state, action, arg, interaction.user)
            except ActionError as e:
                await interaction.followup.send(str(e), ephemeral=True)
                return
            await save_and_show(interaction, tournament_id, host_id, state)

def edit_players(state: dict, typed: list[str], removed: list[str]):
    """Takes out the picked players, and makes the typed-in ones match the list."""
    if state["cancelled"] or (has_started(state) and (not is_mixup(state) or state["champion"])):
        raise ActionError("❌ The players can't be changed anymore.")
    wanted = {guest_key(name): name for name in typed}
    for key in [key for key in state["signups"] if key in removed or (is_guest(key) and key not in wanted)]:
        # Taking someone out can end a tiebreaker, and then the rest stays as it was
        if not state["champion"]:
            remove_player(state, key)
    for key, name in wanted.items():
        if key not in state["signups"] and not state["champion"]:
            add_player(state, key, name)

class PlayersModal(SafeModal, title="Edit players"):
    def __init__(self, tournament_id: int, state: dict):
        super().__init__()
        self.tournament_id = tournament_id
        self.names = discord.ui.TextInput(
            style=discord.TextStyle.paragraph, required=False, max_length=4000, placeholder="Ann, Bob, Cat",
            default=", ".join(name for key, name in state["signups"].items() if is_guest(key))
        )
        self.add_item(discord.ui.Label(
            text="Players who can't press Join", description="Names, separated by commas. Delete a name to take them out.",
            component=self.names
        ))
        # A menu holds 25 people at most
        options = [discord.SelectOption(label=name, value=key) for key, name in shown_names(state).items() if not is_guest(key)][:25]
        self.removed = None
        if options:
            self.removed = discord.ui.Select(options=options, required=False, min_values=0, max_values=len(options), placeholder="Nobody")
            self.add_item(discord.ui.Label(text="Take out", description="For someone who left without pressing Leave.", component=self.removed))

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer()
        async with lock_for(self.tournament_id):
            loaded = await load(interaction, self.tournament_id, "edit")
            if loaded is None:
                return
            host_id, state = loaded
            try:
                names = [clean_name(name, NAME_LENGTH) for name in split_names(self.names.value)]
                edit_players(state, names, self.removed.values if self.removed else [])
            except ActionError as e:
                await interaction.followup.send(str(e), ephemeral=True)
                return
            await save_and_show(interaction, self.tournament_id, host_id, state)

# --- Persistent controls ---
# Everything needed is in the custom_id and the database, so these keep working after a restart.

async def run_action(interaction: discord.Interaction, tournament_id: int, action: str, arg: str):
    try:
        await handle_action(interaction, tournament_id, action, arg)
    except Exception as e:
        log.exception("Error with tournament action %s", action)
        await respond(interaction, explain_error(e))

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
        await run_action(interaction, self.tournament_id, self.action, self.arg)

class TournamentSelect(discord.ui.DynamicItem[discord.ui.Select], template=r"tourneypick:(?P<id>\d+)"):
    """Which knockout match the winner buttons are for."""
    def __init__(self, tournament_id: int, options: list[discord.SelectOption]):
        super().__init__(discord.ui.Select(
            placeholder="Choose which match to report", options=options, row=1, custom_id=f"tourneypick:{tournament_id}"
        ))
        self.tournament_id = tournament_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), item.options)

    async def callback(self, interaction: discord.Interaction):
        await run_action(interaction, self.tournament_id, "select", interaction.data["values"][0])

class TournamentSetup(discord.ui.DynamicItem[discord.ui.Select], template=r"tourneyset:(?P<id>\d+):(?P<setting>format|size)"):
    """The menus on the Join screen."""
    def __init__(self, tournament_id: int, setting: str, options: list[discord.SelectOption], row: int = None):
        super().__init__(discord.ui.Select(options=options, row=row, custom_id=f"tourneyset:{tournament_id}:{setting}"))
        self.tournament_id = tournament_id
        self.setting = setting

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), match["setting"], item.options)

    async def callback(self, interaction: discord.Interaction):
        await run_action(interaction, self.tournament_id, self.setting, interaction.data["values"][0])

# --- Command ---

class TournamentCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="tournament", description="Runs a tournament for any game. Friends press Join, and the bot makes the teams and keeps score.")
    @app_commands.describe(
        name="A name for the tournament",
        players="Names separated by commas, for people who can't press Join",
        use_voice="Add everyone in your current voice channel"
    )
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def tournament(
        self,
        interaction: discord.Interaction,
        name: app_commands.Range[str, 1, 100] = "Tournament",
        players: str = None,
        use_voice: bool = False
    ):
        signups = await gather_players(interaction, players, use_voice)
        if signups is None:
            return
        if not signups:
            user = interaction.user
            signups = {str(user.id): clean_name(user.display_name, NAME_LENGTH) or str(user.id)}
        await interaction.response.defer()
        await post(interaction, interaction.user.id, new_tournament(name, signups))

async def setup(bot):
    await bot.add_cog(TournamentCog(bot))
