"""Checks the bot against made-up servers. Never uses the real token, database or Discord.

Run with: python -m pytest   (needs: pip install pytest)
"""
import asyncio
import copy
import datetime
import importlib
import json
import os
import random
import re
import sqlite3
import time
from contextlib import asynccontextmanager
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, MagicMock

os.environ["DISCORD_TOKEN"] = "not-a-real-token"  # Set first, so .env can't replace it

import discord
import pytest

import main
from cogs import adventure, announcements, antispam, autoroles, boss, checkpoint, crates, economy, giveaways, leaderboard, luck, pet, pet_adventure, pet_art, pet_boss, pet_creatures, pet_play, pet_rewards, players, polls, siegeroulette, squads, tempvoice, tournament, utility
from cogs.filter import find_blocked_words
from db_manager import DatabaseManager

GUILD, CHANNEL, USER, BOT = 1, 2, 3, 99


def discord_error(kind=discord.HTTPException, status=400, text="Bad Request"):
    return kind(Obj(status=status, reason=text), text)

def make_interaction(bot=None, user_id=USER):
    interaction = MagicMock()
    interaction.client = bot
    interaction.guild_id = GUILD
    interaction.user.id = user_id
    interaction.response = AsyncMock()
    interaction.followup = AsyncMock()
    return interaction

def pings_everyone(call) -> bool:
    """Whether Discord would act on @everyone in this message. Without allowed_mentions it does."""
    allowed = call.kwargs.get("allowed_mentions")
    return allowed is None or "everyone" in allowed.to_dict()["parse"]

@pytest.fixture
def db(tmp_path):
    database = DatabaseManager(str(tmp_path / "test.db"))
    asyncio.run(database.init_db())
    return database

@asynccontextmanager
async def running_bot(tmp_path):
    """The whole bot with every feature loaded and an empty database, but never connected to Discord."""
    bot = main.MyBot(command_prefix="!", intents=discord.Intents.all())
    await bot._async_setup_hook()
    bot._connection.user = MagicMock(id=BOT, mention="<@99>")
    bot.db = DatabaseManager(str(tmp_path / "bot.db"))
    await bot.db.init_db()
    await bot.load_data()
    await bot.load_cogs()
    assert not bot.failed_extensions
    # Loading a feature makes a fresh copy of its module, so point that copy away from the real file
    module = bot.extensions["cogs.siegeroulette"]
    module.SIEGE_FILE = str(tmp_path / "siege_data.json")
    if os.path.exists(module.SIEGE_FILE):
        await module.siege.load()
    try:
        yield bot
    finally:
        for name in list(bot.cogs):
            await bot.remove_cog(name)

def log_text(channel) -> str:
    """Everything that was posted in a log channel."""
    return " ".join(str(call.kwargs["embed"].to_dict()) for call in channel.send.call_args_list)

async def happens(bot, event, *args):
    """Tells every feature about something that happened on Discord, all at once like discord.py does."""
    await asyncio.gather(*(listener(*args) for cog in bot.cogs.values() for name, listener in cog.get_listeners() if name == event))

def make_channel(channel_id=CHANNEL):
    return MagicMock(id=channel_id, parent_id=None, mention=f"<#{channel_id}>", send=AsyncMock(), delete_messages=AsyncMock())

def make_guild(*channels):
    guild = MagicMock(
        id=GUILD, owner_id=0, unavailable=False, ban=AsyncMock(), member_count=5, members_here=set(),
        me=MagicMock(id=BOT, top_role=Role("bot", 50))
    )
    guild.name = "Test Server"
    guild.get_channel = {channel.id: channel for channel in channels}.get
    guild.get_member = lambda user_id: next((m for m in guild.members_here if m.id == user_id), None)
    return guild

def make_member(guild, user_id=USER, permissions=None):
    member = MagicMock(
        spec=discord.Member, id=user_id, bot=False, guild=guild, roles=[], top_role=Role("member", 0), display_name="Sam",
        mention=f"<@{user_id}>", guild_permissions=permissions or discord.Permissions.none(), created_at=discord.utils.utcnow(),
        send=AsyncMock(), timeout=AsyncMock(), kick=AsyncMock(), edit=AsyncMock(), add_roles=AsyncMock(), voice=None, timed_out_until=None
    )
    member.name = "sam"
    member.is_timed_out.return_value = False
    guild.members_here.add(member)
    return member

def make_message(author, channel, content, **extra):
    message = MagicMock(
        guild=author.guild, author=author, channel=channel, content=content, attachments=[], mentions=[], role_mentions=[],
        delete=AsyncMock(), add_reaction=AsyncMock(), **extra
    )
    message.is_system.return_value = False
    return message

def was_deleted(message) -> bool:
    bulk = [m for call in message.channel.delete_messages.call_args_list for m in call.args[0]]
    return message.delete.called or message in bulk

async def warnings_of(bot, member) -> list[str]:
    return [reason for _, reason, _ in await bot.db.async_get_warnings(member.guild.id, member.id)]


# --- Commands on Discord ---

def test_command_groups_appear_only_where_they_work():
    """Discord ignores these settings on subcommands, so the group itself must have them."""
    async def contexts():
        bot = main.MyBot(command_prefix="!", intents=discord.Intents.all())
        for name in ("autoroles", "filter", "name_enforcement", "tempvoice", "tickets", "welcome", "siegeroulette", "petguilds", "petadmin"):
            module = importlib.import_module(f"cogs.{name}")
            bot.db = MagicMock(async_get_all_temp_voices=AsyncMock(return_value=[]))
            await module.setup(bot)
        payloads = [command.to_dict(bot.tree) for command in bot.tree.get_commands()]
        for cog in list(bot.cogs):
            await bot.remove_cog(cog)
        return {p["name"]: (p["contexts"], p["integration_types"]) for p in payloads if p["options"] and p["options"][0]["type"] == 1}

    server_only, everywhere = ([0], [0]), ([0, 1, 2], [0, 1])
    assert asyncio.run(contexts()) == {
        "autorole": server_only, "filter": server_only, "name": server_only, "tempvoice": server_only,
        "ticket": server_only, "welcome": server_only, "siegeroulette": everywhere, "guild": everywhere, "petadmin": everywhere,
    }


# --- Word filter ---

@pytest.mark.parametrize("blocked, harmless", [("c++", "vitamin c is good"), ("<3", "there are 3 of us"), (":3", "see you at 3")])
def test_blocking_a_symbol_does_not_block_its_letter_or_number(blocked, harmless):
    assert find_blocked_words(f"hey {blocked}", {blocked}) == [blocked]
    assert find_blocked_words(harmless, {blocked}) == []

@pytest.mark.parametrize("text, caught", [
    ("b4d", True), ("b a d", True), ("b.a.d", True), ("BÄD!", True), ("||bad||", True), ("badge", False), ("a bd", False)
])
def test_disguised_words_are_still_caught(text, caught):
    assert bool(find_blocked_words(text, {"bad"})) is caught


# --- Announcements ---

def test_announcement_text_comes_back_when_the_image_link_is_bad():
    def refuse_bad_image(*args, embed=None, **kwargs):
        if embed is not None and embed.image.url and " " in embed.image.url:
            raise discord_error(text="Not a well formed URL.")

    async def submit():
        channel = MagicMock()
        channel.send = AsyncMock(side_effect=refuse_bad_image)
        interaction = make_interaction()
        interaction.followup.send.side_effect = refuse_bad_image
        form = announcements.AnnouncementModal(channel, None)
        for field, value in ((form.announce_title, "News"), (form.announce_body, "A long text"), (form.image_url, "https://my cat.png")):
            field._value = value
        await form.on_submit(interaction)
        return interaction.followup.send.call_args

    assert asyncio.run(submit()).kwargs["embed"].description == "A long text"


# --- Auto-roles ---

class Role:
    managed = False
    permissions = discord.Permissions.none()

    def __init__(self, name, position):
        self.id = self.position = position
        self.name = name
        self.mention = f"<@&{position}>"

    def is_default(self):
        return False

    def __lt__(self, other):
        return self.position < other.position

    def __ge__(self, other):
        return not self < other

def test_one_role_above_the_bot_does_not_stop_the_other_auto_roles():
    roles = {position: Role(f"role {position}", position) for position in (1, 2, 8)}
    given = []

    async def add_roles(*wanted, reason=None):
        # Like discord.py: one request per role, stopping at the first refusal
        for role in wanted:
            if role.position > 5:
                raise discord_error(discord.Forbidden, 403, "Missing Permissions")
            given.append(role.position)

    guild = MagicMock(id=GUILD, me=Obj(top_role=Role("bot", 5)), get_role=roles.get)
    member = MagicMock(guild=guild, add_roles=add_roles)
    asyncio.run(autoroles.AutoRolesCog(Obj(autoroles={GUILD: [8, 1, 2]})).give_roles(member))
    assert sorted(given) == [1, 2]


# --- Dice ---

@pytest.mark.parametrize("expression, result", [
    ("1d20", 10), ("2d6+3", 23), ("1d20-4", 6), ("1d20 + 5", 15),
    ("d20", 10), ("1d20+2+3", 15), ("1d20+5-2", 13), ("1d20-1+4", 13),
])
def test_roll_adds_everything_that_was_typed(monkeypatch, expression, result):
    monkeypatch.setattr(utility.random, "randint", lambda low, high: 10)
    interaction = make_interaction()
    cog = utility.UtilityCog(Obj(dev_id=0))
    asyncio.run(cog.roll.callback(cog, interaction, expression))
    assert interaction.response.send_message.call_args.kwargs["embed"].fields[0].value == f"**{result}**"

@pytest.mark.parametrize("expression", ["", "20", "dice", "1d", "1d1", "0d6", "101d6", "1d1001", "1d6+", "1d6+x", "1d6+" + "9" * 3000])
def test_roll_refuses_what_it_cannot_roll(expression):
    interaction = make_interaction()
    cog = utility.UtilityCog(Obj(dev_id=0))
    asyncio.run(cog.roll.callback(cog, interaction, expression))
    call = interaction.response.send_message.call_args
    assert call.kwargs.get("ephemeral") and "embed" not in call.kwargs


# --- Giveaways ---

def test_entry_count_shows_people_who_join_while_it_updates(monkeypatch):
    monkeypatch.setattr(giveaways, "FOOTER_UPDATE_SECONDS", 0)

    async def join_during_update():
        cog = giveaways.GiveawaysCog(None)
        shown = []
        message = MagicMock(embeds=[discord.Embed()])

        async def edit(embed):
            shown.append(embed.footer.text)
            if len(shown) == 1:
                cog.schedule_footer_update(7, message, 2)  # Someone clicks while Discord handles the first edit
        message.edit = edit
        cog.schedule_footer_update(7, message, 1)
        for _ in range(20):
            await asyncio.sleep(0)
        return shown, cog.footer_tasks

    shown, still_running = asyncio.run(join_during_update())
    assert shown[-1] == "Entries: 2"
    assert not still_running

async def end_giveaway(db, prize, entrants, still_here):
    giveaway_id = await db.async_create_giveaway(GUILD, CHANNEL, 5, prize, 1, 1000)
    for user_id in entrants:
        await db.async_toggle_giveaway_entry(giveaway_id, user_id)
    message = MagicMock(embeds=[discord.Embed()], edit=AsyncMock())
    channel = MagicMock(send=AsyncMock(), fetch_message=AsyncMock(return_value=message))
    guild = MagicMock(id=GUILD, unavailable=False, chunked=True)
    guild.get_member = lambda user_id: user_id in still_here or None
    guild.get_channel_or_thread.return_value = channel
    cog = giveaways.GiveawaysCog(MagicMock(db=db, get_guild=lambda _: guild))
    assert await cog.finish_giveaway((await db.async_load_active_giveaways())[0], 1000)
    return cog, guild, channel, giveaway_id

def test_a_prize_name_cannot_ping_everyone(db):
    async def run():
        cog, guild, channel, giveaway_id = await end_giveaway(db, "@everyone Nitro", [10, 11], {10, 11})
        interaction = make_interaction(cog.bot)
        interaction.guild = guild
        guild.get_channel.return_value = None
        await cog.giveaway_reroll.callback(cog, interaction, giveaway_id, 1)
        return channel.send.call_args_list

    calls = asyncio.run(run())
    assert len(calls) == 2  # The winners, and the reroll
    assert not any(pings_everyone(call) for call in calls)
    assert all("users" in call.kwargs["allowed_mentions"].to_dict()["parse"] for call in calls)  # Winners still get pinged

def test_a_giveaway_whose_entrants_all_left_does_not_say_nobody_entered(db):
    _, _, channel, _ = asyncio.run(end_giveaway(db, "Nitro", [10], set()))
    assert "nobody entered" not in channel.send.call_args.args[0]


# --- Invite links ---

@pytest.mark.parametrize("before, after, deleted", [
    ("hi", "join discord.gg/other", True), ("hi", "hello", False), ("join discord.gg/other", "join discord.gg/other", False)
])
def test_invites_edited_into_a_message_are_deleted(before, after, deleted):
    async def run():
        bot = MagicMock(antispam_guilds={GUILD}, invite_block_guilds={GUILD}, honeypot_channels={}, filter_exempt_channels={}, filter_exempt_roles={}, dev_id=0)
        bot.is_muted.return_value = bot.has.return_value = bot.is_staff.return_value = False
        bot.fetch_invite = AsyncMock(return_value=Obj(guild=Obj(id=555)))
        bot.mod_log_channels = {}
        author = MagicMock(spec=discord.Member, id=USER, bot=False, roles=[], guild_permissions=discord.Permissions.none(), send=AsyncMock())
        channel = MagicMock(id=CHANNEL, parent_id=None, delete_messages=AsyncMock())
        guild = MagicMock(id=GUILD, owner_id=0)
        message = MagicMock(guild=guild, author=author, channel=channel, content=after, edited_at=discord.utils.utcnow())
        message.is_system.return_value = False
        cog = antispam.AntiSpamCog(bot)
        bot.get_cog = {"AntiSpamCog": cog}.get
        await checkpoint.CheckpointCog(bot).on_raw_message_edit(Obj(message=message, cached_message=Obj(content=before)))
        return channel.delete_messages.called

    assert asyncio.run(run()) is deleted


# --- Tournaments ---

def cup(count, choice="mix3", team_size=5, started=True) -> dict:
    state = tournament.new_tournament("Cup", USER, {str(i): f"Player {i}" for i in range(1, count + 1)}, team_size, choice)
    if started:
        act(state, "start")
    return state

def act(state, action, arg="", user_id=1, name="Sam"):
    tournament.apply_action(state, action, arg, Obj(id=user_id, display_name=name))

def win(state, side):
    act(state, "win", f"{len(state['history'])}-{side}")

def lineup(state) -> set:
    return {frozenset(team) for team in state["match"]["teams"]}

@pytest.mark.parametrize("choice", tournament.FORMATS)
def test_people_who_sign_up_with_the_same_name_can_be_told_apart(choice):
    state = cup(0, choice, team_size=1, started=False)
    for user_id, name in ((1, "Alex"), (2, "Alex"), (3, "Sam"), (4, "x" * 32), (5, "x" * 32)):
        act(state, "join", user_id=user_id, name=name)
    names = list(players.shown_names(state["signups"]).values())
    assert names[:3] == ["Alex", "Alex (2)", "Sam"]
    assert len(set(names)) == 5 and max(map(len, names)) <= players.NAME_LENGTH

@pytest.mark.parametrize("final_wins", (1, 2))
@pytest.mark.parametrize("teams", range(2, tournament.MAX_TEAMS + 1))
def test_every_bracket_size_ends_with_one_champion(teams, final_wins):
    results = []
    while (bracket := tournament.Bracket(teams, results, final_wins)).champion is None:
        r, m = random.choice(bracket.ready_matches())
        results.append([r, m, random.randint(0, 1)])
    assert teams - 2 + final_wins <= len(results) <= teams - 2 + 2 * final_wins - 1

@pytest.mark.parametrize("choice", ("mix3", "mix5"))
@pytest.mark.parametrize("players, team_size", ((2, 5), (3, 5), (5, 5), (6, 5), (7, 1), (10, 5), (13, 5), (13, 2)))
def test_mixup_always_ends_with_one_winner_and_fair_teams(players, team_size, choice):
    for _ in range(10):
        state = cup(players, choice, team_size)
        while not state["champion"]:
            blue, orange = state["match"]["teams"]
            assert abs(len(blue) - len(orange)) <= 1 and max(len(blue), len(orange)) <= team_size
            assert sorted(blue + orange + state["match"]["bench"], key=int) == list(state["signups"])
            tied = set(tournament.leaders(state))
            if tied:
                assert tied & set(blue) and tied & set(orange)
            win(state, random.randint(0, 1))
            assert len(state["history"]) < 200
        points = tournament.scores(state)
        assert points.most_common(1)[0][0] == state["champion"] and points[state["champion"]] >= state["target"]
        assert list(points.values()).count(points[state["champion"]]) == 1

def test_mixup_changes_teammates_and_takes_turns_sitting_out():
    state = cup(4)
    seen = [lineup(state)]
    for _ in range(2):
        win(state, 0)
        seen.append(lineup(state)) if state["match"] else None
    assert all(a != b for i, a in enumerate(seen) for b in seen[i + 1:])  # 4 players have 3 ways to pair up

    state = cup(6, "mix5", team_size=2)
    sat_out = []
    for _ in range(3):
        sat_out += state["match"]["bench"]
        win(state, 0)
    assert sorted(sat_out) == list("123456")

@pytest.mark.parametrize("players", (3, 4, 5, 6))
def test_reshuffling_a_match_gives_other_teams(players):
    state = cup(players)
    for _ in range(20):
        before = lineup(state)
        act(state, "reshuffle")
        assert lineup(state) != before

def test_a_double_click_cannot_decide_the_next_match():
    state = cup(6)
    act(state, "win", "0-1")
    act(state, "win", "0-1")
    assert len(state["history"]) == 1

    state = cup(4, "knockout")
    act(state, "win", "0-0-1-0")
    act(state, "win", "0-0-1-0")
    assert len(state["results"]) == 1 and tournament.bracket_of(state).champion is None
    act(state, "win", "0-0-1-1")
    assert tournament.bracket_of(state).champion == 1

def test_undo_brings_back_the_match_even_after_someone_won():
    state = cup(2)
    for _ in range(3):
        side = next(i for i, team in enumerate(state["match"]["teams"]) if "1" in team)
        win(state, side)
    assert state["champion"] == "1" and state["match"] is None
    act(state, "undo")
    assert state["champion"] is None and lineup(state) == {frozenset("1"), frozenset("2")} and len(state["history"]) == 2

def test_people_can_come_and_go_during_a_mixup():
    state = cup(5)
    act(state, "join", user_id=9, name="Late")
    assert [len(team) for team in state["match"]["teams"]] == [3, 3]
    for user_id in (1, 2, 3, 4):
        act(state, "leave", user_id=user_id)
        assert all(state["match"]["teams"])
    act(state, "leave", user_id=5)
    assert state["match"] is None and state["champion"] is None  # One player left, so it waits
    tournament.build_embed(state)
    act(state, "join", user_id=5)
    assert state["match"]

def test_when_a_tied_leader_leaves_the_other_one_wins():
    state = cup(4)
    state["history"] = [{"teams": [["1", "2"], ["3", "4"]], "bench": [], "winner": 0}] * 3
    tournament.settle(state)
    assert "Tiebreaker" in tournament.build_embed(state).description
    act(state, "leave", user_id=2)
    assert state["champion"] == "1" and state["match"] is None

@pytest.mark.parametrize("choice", tournament.FORMATS)
@pytest.mark.parametrize("players, team_size", ((1, 5), (2, 1), (32, 1), (100, 5), (100, 10)))
def test_tournaments_always_fit_in_a_discord_message(players, team_size, choice):
    state = tournament.new_tournament("T" * 100, 10 ** 19, {str(i): "*" * 32 for i in range(players)}, team_size, choice)
    for step in range(200):
        embed = tournament.build_embed(state)
        assert len(embed) <= 6000 and len(embed.title) <= 256 and len(embed.description) <= 4096
        assert all(0 < len(field.value) <= 1024 for field in embed.fields)
        rows = [item.item.row for item in tournament.build_view(10 ** 6, state).children]
        assert max(map(rows.count, rows)) <= 5
        if not tournament.has_started(state):
            if players < 2:
                return
            act(state, "start")
        elif tournament.is_mixup(state):
            if state["champion"]:
                return
            win(state, 0)
        else:
            bracket = tournament.bracket_of(state)
            if bracket.champion is not None:
                return
            r, m = tournament.current_match(state, bracket)
            act(state, "win", f"{r}-{m}-0-{len(state['results'])}")
    raise AssertionError("never finished")

def test_a_tournament_from_the_old_version_can_still_be_finished():
    old = {
        "title": "Cup", "host": USER, "team_size": 1, "shuffle": True, "signups": None, "players": ["Ann", "Bob", "Cat"],
        "teams": [["Ann"], ["Bob"], ["Cat"]], "results": [], "selected": None, "cancelled": False
    }
    act(old, "win", "0-1-0")
    act(old, "win", "1-0-1")  # The final is still a single match
    assert "Bob wins" in tournament.build_embed(old).description
    tournament.build_view(1, old)

    signing_up = {**old, "signups": {"1": "Ann"}, "teams": None, "results": [], "team_size": 7}
    act(signing_up, "join", user_id=2, name="Bob")
    tournament.build_embed(signing_up), tournament.build_view(1, signing_up)
    act(signing_up, "start")
    assert len(signing_up["teams"]) == 2


# --- Siege Roulette ---

def test_a_roll_that_could_not_be_shared_can_be_shared_again():
    async def share_twice():
        view = siegeroulette.SiegeRouletteView(None)
        siegeroulette.last_results[USER] = discord.Embed(title="Roll")
        interaction = make_interaction()
        # Each click sends the roll, then tells the user how it went
        interaction.followup.send = AsyncMock(side_effect=[discord_error(discord.Forbidden, 403), None, Obj(id=1), None])
        for _ in range(2):
            await view.btn_post_squad.callback(interaction)
        return interaction.followup.send.call_args_list

    replies = [call.args[0] for call in asyncio.run(share_twice()) if call.args]
    assert len(replies) == 2 and replies[1].startswith("📢")


# --- Temporary voice ---

def test_a_lobby_owner_cannot_lock_the_bot_out():
    async def kick_the_bot():
        channel = MagicMock(id=CHANNEL, set_permissions=AsyncMock())
        interaction = make_interaction()
        interaction.channel = channel
        interaction.guild.me.id = BOT
        lobbies = tempvoice.Lobbies(MagicMock())
        lobbies.owners = {CHANNEL: USER}
        interaction.client = MagicMock()
        interaction.client.get_cog.return_value.lobbies = lobbies
        select = tempvoice.TempVoiceUserSelect("kick", channel)
        select._values = [MagicMock(spec=discord.Member, id=BOT, voice=None)]
        await select.callback(interaction)
        return channel.set_permissions.called

    assert asyncio.run(kick_the_bot()) is False


GENERATOR, LOBBY = 70, 71

def make_lobby(guild, *people):
    """A voice channel that people can be in and that can be deleted."""
    lobby = MagicMock(spec=discord.VoiceChannel, id=LOBBY, voice_states={user_id: Obj() for user_id in people}, overwrites={}, guild=guild)
    guild.create_voice_channel = AsyncMock(return_value=lobby)
    return lobby

async def join_generator(bot, member):
    generator = make_channel(GENERATOR)
    generator.category = None
    member.voice, member.move_to = Obj(channel=generator, mute=False), AsyncMock()
    await bot.set_temp_generator(GUILD, GENERATOR, True)
    await happens(bot, "on_voice_state_update", member, Obj(channel=None, mute=False), member.voice)

def test_a_lobby_from_joining_to_claiming_to_leaving(tmp_path):
    async def run():
        async with running_bot(tmp_path) as bot:
            guild = make_guild()
            lobby, owner, friend = make_lobby(guild), make_member(guild), make_member(guild, 4)
            await join_generator(bot, owner)
            assert owner.move_to.call_args.args[0] is lobby and lobby.send.called
            panel = bot.extensions["cogs.tempvoice"].TempVoiceControlView()

            async def claim(member):
                interaction = make_interaction(bot)
                interaction.user, interaction.channel = member, lobby
                await panel.btn_claim.callback(interaction)
                return interaction.followup.send.call_args.args[0]

            lobby.voice_states = {USER: Obj(), 4: Obj()}
            replies = [await claim(friend)]
            lobby.voice_states = {4: Obj()}
            await happens(bot, "on_voice_state_update", owner, Obj(channel=lobby), Obj(channel=None))
            assert not lobby.delete.called
            replies += [await claim(make_member(guild, 5)), await claim(friend), await claim(friend)]
            assert await bot.db.async_get_all_temp_voices() == [(LOBBY, GUILD, 4)]
            lobby.voice_states = {}
            await happens(bot, "on_voice_state_update", friend, Obj(channel=lobby), Obj(channel=None))
            assert lobby.delete.called and await bot.db.async_get_all_temp_voices() == []
            return replies

    replies = asyncio.run(run())
    assert ["still inside" in replies[0], "must be connected" in replies[1], "now the owner" in replies[2], "already own" in replies[3]] == [True] * 4

def test_someone_who_is_banned_from_voice_gets_no_lobby(tmp_path):
    async def run():
        async with running_bot(tmp_path) as bot:
            member = make_member(make_guild())
            make_lobby(member.guild)
            await bot.add_to("voicebanned_members", GUILD, USER)
            await join_generator(bot, member)
            return member.guild.create_voice_channel.called

    assert asyncio.run(run()) is False

def test_a_lobby_nobody_could_be_moved_to_is_removed_even_if_that_fails_at_first(tmp_path):
    async def run():
        async with running_bot(tmp_path) as bot:
            guild = make_guild()
            lobby = make_lobby(guild)
            guild.get_channel = {LOBBY: lobby}.get
            lobbies = bot.get_cog("tempvoice").lobbies
            member = make_member(guild)
            member.move_to = AsyncMock(side_effect=discord_error())
            lobby.delete.side_effect = discord_error(discord.DiscordServerError, 503)
            with pytest.raises(discord.HTTPException):
                await lobbies.create(member, None)
            assert lobby in lobbies
            lobby.delete.side_effect = None
            await lobbies.tidy(guild)
            return lobby in lobbies, await bot.db.async_get_all_temp_voices()

    assert asyncio.run(run()) == (False, [])

def test_an_outage_does_not_make_the_bot_forget_its_lobbies(tmp_path):
    async def run():
        async with running_bot(tmp_path) as bot:
            await bot.db.async_add_temp_voice(LOBBY, GUILD, USER)
            await bot.db.async_add_temp_voice(72, GUILD, USER)
        async with running_bot(tmp_path) as bot:
            guild, seen = make_guild(), []
            guild.unavailable = True
            for available in (False, True):
                if available:
                    guild.unavailable, guild.get_channel = False, {LOBBY: make_lobby(guild, USER)}.get  # 72 was deleted by hand
                await happens(bot, "on_guild_available", guild)
                seen.append(sorted(row[0] for row in await bot.db.async_get_all_temp_voices()))
            return seen

    assert asyncio.run(run()) == [[LOBBY, 72], [LOBBY]]


# --- The checkpoint: every message gets at most one punishment ---

TRAP = 7

def test_spamming_a_blocked_word_gives_one_warning_for_each_reason(tmp_path):
    async def run():
        async with running_bot(tmp_path) as bot:
            await bot.add_to("blocked_words", GUILD, "badword")
            await bot.set_flag("antispam_guilds", GUILD, True)
            channel = make_channel()
            member = make_member(make_guild(channel))
            messages = [make_message(member, channel, "badword here") for _ in range(8)]
            for message in messages:
                await happens(bot, "on_message", message)
            return await warnings_of(bot, member), member, messages

    warnings, member, messages = asyncio.run(run())
    assert len(warnings) == 2 and "blocked word" in warnings[1] and "same message" in warnings[0]
    assert member.send.call_count == 2 and member.timeout.call_count == 1
    assert all(map(was_deleted, messages))

def test_someone_caught_by_the_honeypot_is_only_banned(tmp_path):
    async def run():
        async with running_bot(tmp_path) as bot:
            await bot.add_to("blocked_words", GUILD, "badword")
            await bot.set_value("honeypot_channels", GUILD, TRAP)
            trap = make_channel(TRAP)
            member = make_member(make_guild(trap))
            await happens(bot, "on_message", make_message(member, trap, "badword"))
            return member, await warnings_of(bot, member)

    member, warnings = asyncio.run(run())
    assert member.guild.ban.call_count == 1
    assert warnings == [] and not member.send.called

@pytest.mark.parametrize("who, left_alone", [("owner", True), ("bot admin", True), ("administrator", True), ("moderator", False), ("member", False)])
def test_every_protection_agrees_on_who_is_staff(tmp_path, who, left_alone):
    async def run():
        async with running_bot(tmp_path) as bot:
            channel, trap = make_channel(), make_channel(TRAP)
            guild = make_guild(channel, trap)
            permissions = {"administrator": discord.Permissions.all(), "moderator": discord.Permissions(manage_messages=True)}
            member = make_member(guild, permissions=permissions.get(who))
            if who == "owner":
                guild.owner_id = USER
            if who == "bot admin":
                await bot.add_to("bot_admins", GUILD, USER)
            await bot.add_to("blocked_words", GUILD, "badword")
            await bot.set_flag("antispam_guilds", GUILD, True)
            await bot.set_value("honeypot_channels", GUILD, TRAP)
            for text in ["badword"] + ["hello"] * 8:
                await happens(bot, "on_message", make_message(member, channel, text))
            warnings = await warnings_of(bot, member)
            await happens(bot, "on_message", make_message(member, trap, "hello"))
            return len(warnings), guild.ban.called

    assert asyncio.run(run()) == ((0, False) if left_alone else (2, True))

@pytest.mark.parametrize("event", ["on_message", "on_raw_message_edit"])
def test_a_muted_members_message_is_only_deleted(tmp_path, event):
    async def run():
        async with running_bot(tmp_path) as bot:
            await bot.add_to("blocked_words", GUILD, "badword")
            await bot.add_to("muted_members", GUILD, USER)
            channel = make_channel()
            member = make_member(make_guild(channel))
            message = make_message(member, channel, "badword", edited_at=discord.utils.utcnow())
            await happens(bot, event, message if event == "on_message" else Obj(message=message, cached_message=None))
            return message, member, await warnings_of(bot, member)

    message, member, warnings = asyncio.run(run())
    assert message.delete.call_count == 1
    assert warnings == [] and not member.send.called

def test_a_blocked_word_edited_into_a_message_is_caught_but_a_link_preview_is_ignored(tmp_path):
    async def run():
        async with running_bot(tmp_path) as bot:
            await bot.add_to("blocked_words", GUILD, "badword")
            channel = make_channel()
            member = make_member(make_guild(channel))
            edited = make_message(member, channel, "badword", edited_at=discord.utils.utcnow())
            preview = make_message(member, channel, "badword", edited_at=None)
            same = make_message(member, channel, "badword", edited_at=discord.utils.utcnow())
            await happens(bot, "on_raw_message_edit", Obj(message=preview, cached_message=None))
            await happens(bot, "on_raw_message_edit", Obj(message=same, cached_message=Obj(content="badword")))
            await happens(bot, "on_raw_message_edit", Obj(message=edited, cached_message=Obj(content="hi")))
            return [was_deleted(m) for m in (preview, same, edited)]

    assert asyncio.run(run()) == [False, False, True]

def test_a_deleted_message_gets_no_vote_reactions_and_a_normal_one_does(tmp_path):
    async def run():
        async with running_bot(tmp_path) as bot:
            await bot.add_to("blocked_words", GUILD, "badword")
            await bot.toggle_channel_mode("reddit_mode_channels", CHANNEL)
            channel = make_channel()
            member = make_member(make_guild(channel))
            messages = [make_message(member, channel, text) for text in ("badword", "nice picture")]
            for message in messages:
                await happens(bot, "on_message", message)
            return [message.add_reaction.call_count for message in messages]

    assert asyncio.run(run()) == [0, 2]

def test_one_broken_check_does_not_switch_the_others_off(tmp_path):
    async def run():
        async with running_bot(tmp_path) as bot:
            await bot.add_to("blocked_words", GUILD, "badword")
            bot.honeypot_channels = None  # Makes the honeypot fail
            channel = make_channel()
            message = make_message(make_member(make_guild(channel)), channel, "badword")
            await happens(bot, "on_message", message)
            return was_deleted(message)

    assert asyncio.run(run())


# --- New members: Join Shield decides first ---

WELCOME = 5

async def set_up_arrivals(bot):
    """Join Shield, welcome messages and an auto-role, all switched on. Returns the welcome channel and its server."""
    await bot.set_value("joinshield_settings", GUILD, 30)
    channel = make_channel(WELCOME)
    guild = make_guild(channel)
    guild.get_role = {1: Role("newcomer", 1)}.get
    await bot.add_to("autoroles", GUILD, 1)
    cog, interaction = bot.get_cog("welcome"), make_interaction(bot)
    interaction.user = make_member(guild, user_id=50)
    await cog.welcome_setup.callback(cog, interaction, channel, "Hi {name}", "Bye {name}")
    return channel, guild

def posted_in(channel) -> list[str]:
    return [call.kwargs["embed"].description for call in channel.send.call_args_list]

def test_an_account_that_is_too_new_is_kicked_without_a_welcome_or_goodbye(tmp_path):
    async def run():
        async with running_bot(tmp_path) as bot:
            channel, guild = await set_up_arrivals(bot)
            member = make_member(guild)

            async def kick(reason=None):
                guild.members_here.discard(member)
                await happens(bot, "on_member_remove", member)  # Discord can report it before the kick returns
            member.kick.side_effect = kick
            await happens(bot, "on_member_join", member)
            return member, channel

    member, channel = asyncio.run(run())
    assert member.kick.called and not member.add_roles.called
    assert posted_in(channel) == []

def test_the_goodbye_is_also_skipped_when_discord_reports_the_kick_late(tmp_path):
    async def run():
        async with running_bot(tmp_path) as bot:
            channel, guild = await set_up_arrivals(bot)
            member = make_member(guild)
            await happens(bot, "on_member_join", member)
            guild.members_here.discard(member)
            await happens(bot, "on_member_remove", member)
            return channel

    assert posted_in(asyncio.run(run())) == []

@pytest.mark.parametrize("too_new", [False, True])
def test_everyone_who_stays_gets_a_welcome_a_role_and_later_a_goodbye(tmp_path, too_new):
    """Including someone Join Shield wanted to kick but couldn't."""
    async def run():
        async with running_bot(tmp_path) as bot:
            channel, guild = await set_up_arrivals(bot)
            member = make_member(guild)
            if too_new:
                member.kick.side_effect = discord_error(discord.Forbidden, 403)
            else:
                member.created_at -= datetime.timedelta(days=100)
            await happens(bot, "on_member_join", member)
            await happens(bot, "on_member_remove", member)
            return member, channel

    member, channel = asyncio.run(run())
    assert member.add_roles.call_count == 1
    assert posted_in(channel) == ["Hi Sam", "Bye Sam"]

def test_rejoining_does_not_end_a_mute(tmp_path):
    async def run():
        async with running_bot(tmp_path) as bot:
            await bot.add_to("muted_members", GUILD, USER)
            member = make_member(make_guild())
            await happens(bot, "on_member_join", member)
            return member

    assert asyncio.run(run()).timeout.call_count == 1


# --- The Siege Roulette list ---

SIEGE_LIST = {
    "attack_strats": ["Rush"], "defense_strats": ["Hold"], "general_strats": ["Dance"], "attack_ops": ["Ash", "Sledge"], "defense_ops": ["Rook"]
}

async def change_operators(tmp_path, text, *changes):
    """Starts the bot with this siege_data.json and runs add_op or remove_op. Returns the file afterwards and the replies."""
    path = tmp_path / "siege_data.json"
    path.write_text(text, encoding="utf-8")
    replies = []
    async with running_bot(tmp_path) as bot:
        cog = bot.get_cog("SiegeRouletteCog")
        for command, side, name in changes:
            interaction = make_interaction(bot)
            await getattr(cog, command).callback(cog, interaction, side, name)
            replies.append(interaction.response.send_message.call_args.args[0])
    return path.read_text(encoding="utf-8"), replies

def test_operators_can_be_added_and_removed(tmp_path):
    text, replies = asyncio.run(change_operators(
        tmp_path, json.dumps(SIEGE_LIST), ("add_op", "attack", "Buck"), ("add_op", "attack", "ash"), ("remove_op", "defense", "rook")
    ))
    assert json.loads(text) == {**SIEGE_LIST, "attack_ops": ["Ash", "Buck", "Sledge"], "defense_ops": []}
    assert [reply[0] for reply in replies] == ["✅", "❌", "✅"]

@pytest.mark.parametrize("damaged", [json.dumps(SIEGE_LIST)[:-3], "", "[]"])
def test_a_damaged_siege_list_is_never_overwritten(tmp_path, damaged):
    text, replies = asyncio.run(change_operators(tmp_path, damaged, ("add_op", "attack", "Buck")))
    assert text == damaged
    assert "restart me" in replies[0]


# --- Mutes ---

def command(bot, name):
    """A slash command as (feature, function), wherever it lives."""
    found = next(c for c in bot.tree.walk_commands() if c.qualified_name == name)
    return found.binding, found.callback

async def use(bot, name, *options):
    """The server owner uses a command, usually on a member. Returns the reply."""
    interaction = make_interaction(bot, user_id=77)
    interaction.guild = next((o.guild for o in options if isinstance(o, discord.Member)), None) or make_guild()
    interaction.guild.owner_id = 77
    interaction.user = make_member(interaction.guild, user_id=77)
    cog, callback = command(bot, name)
    await callback(cog, interaction, *options)
    call = interaction.followup.send.call_args or interaction.response.send_message.call_args
    return call.args[0] if call.args else None

def in_voice(muted):
    return Obj(mute=muted, channel=make_channel(8))

async def time_passes(bot, monkeypatch, seconds):
    """Runs the timer that ends mutes as if it were later."""
    now = time.time() + seconds
    for cog in bot.cogs.values():
        if hasattr(cog, "timed_mute_check_loop"):
            with monkeypatch.context() as patch:
                patch.setattr(time, "time", lambda: now)
                await cog.timed_mute_check_loop.coro(cog)

def test_a_timed_mute_ends_by_itself(tmp_path, monkeypatch):
    async def run():
        async with running_bot(tmp_path) as bot:
            member = make_member(make_guild())
            bot.get_guild = lambda _: member.guild
            reply = await use(bot, "mute", member, "10m")
            states = [bot.is_muted(GUILD, USER)]
            for seconds in (500, 700):
                await time_passes(bot, monkeypatch, seconds)
                states.append(bot.is_muted(GUILD, USER))
            left = member.timeout.call_args.args[0] - discord.utils.utcnow()
            return reply, states, left.total_seconds(), await bot.db.async_get_timed_mutes()

    reply, states, timeout, timers = asyncio.run(run())
    assert reply.startswith("🤐 Muted")
    assert states == [True, True, False] and timers == {}
    assert 590 < timeout <= 601

def test_a_mute_without_a_time_replaces_the_timer(tmp_path, monkeypatch):
    async def run():
        async with running_bot(tmp_path) as bot:
            member = make_member(make_guild())
            bot.get_guild = lambda _: member.guild
            await use(bot, "mute", member, "10m")
            await use(bot, "mute", member)
            await time_passes(bot, monkeypatch, 86400)
            return bot.is_muted(GUILD, USER)

    assert asyncio.run(run())

def test_mutes_survive_a_restart_until_someone_unmutes(tmp_path):
    async def run():
        async with running_bot(tmp_path) as bot:
            member = make_member(make_guild())
            await use(bot, "mute", member)
        async with running_bot(tmp_path) as bot:
            after_restart = bot.is_muted(GUILD, USER)
            member.is_timed_out.return_value = True
            await use(bot, "unmute", member)
        async with running_bot(tmp_path) as bot:
            return after_restart, bot.is_muted(GUILD, USER), member.timeout.call_args.args[0]

    assert asyncio.run(run()) == (True, False, None)

def test_a_voice_mute_is_lifted_the_next_time_they_join_voice(tmp_path):
    async def run():
        async with running_bot(tmp_path) as bot:
            member = make_member(make_guild())
            member.timeout.side_effect = discord_error(discord.Forbidden, 403)  # Like an administrator
            member.voice = in_voice(muted=False)
            await use(bot, "mute", member)
            while_muted = member.edit.call_args.kwargs["mute"]
            member.voice = None
            await use(bot, "unmute", member)
            for muted in (True, False):  # They join twice; only the first time needs anything
                await happens(bot, "on_voice_state_update", member, Obj(channel=None), in_voice(muted))
            return while_muted, member.edit.call_args.kwargs["mute"], member.edit.call_count

    assert asyncio.run(run()) == (True, False, 2)

def test_a_voice_mute_that_staff_set_by_hand_is_left_alone(tmp_path):
    async def run():
        async with running_bot(tmp_path) as bot:
            member = make_member(make_guild())
            await use(bot, "mute", member, "10m")
            await use(bot, "unmute", member)
            await happens(bot, "on_voice_state_update", member, Obj(channel=None), in_voice(muted=True))
            return member.edit.called

    assert asyncio.run(run()) is False

def test_an_unmute_that_discord_refuses_is_logged_and_changes_nothing(tmp_path):
    async def run():
        async with running_bot(tmp_path) as bot:
            logs = make_channel(60)
            member = make_member(make_guild(logs))
            await bot.set_value("mod_log_channels", GUILD, 60)
            await use(bot, "mute", member, "10m")
            member.is_timed_out.return_value = True
            member.timeout.side_effect = discord_error(discord.Forbidden, 403)
            reply = await use(bot, "unmute", member)
            return reply, log_text(logs), bot.is_muted(GUILD, USER), await bot.db.async_get_timed_mutes()

    reply, logs, muted, timers = asyncio.run(run())
    assert "still muted" in reply and "Unmute Failed" in logs
    assert muted and len(timers) == 1

def test_an_unmute_is_logged_only_once(tmp_path):
    """Discord reports the removed timeout back to the bot, sometimes before the command is done."""
    async def run():
        async with running_bot(tmp_path) as bot:
            logs = make_channel(60)
            member = make_member(make_guild(logs))
            await bot.set_value("mod_log_channels", GUILD, 60)
            await use(bot, "mute", member)
            member.is_timed_out.return_value = True

            async def remove_timeout(until, reason):
                before = MagicMock(display_name="Sam")
                before.is_timed_out.return_value = True
                member.is_timed_out.return_value = False
                await happens(bot, "on_member_update", before, member)
            member.timeout.side_effect = remove_timeout
            await use(bot, "unmute", member)
            return bot.is_muted(GUILD, USER), log_text(logs).count("Unmuted")

    assert asyncio.run(run()) == (False, 1)

def test_voice_mutes_from_before_the_bot_remembered_them_are_still_lifted(tmp_path):
    async def run():
        async with running_bot(tmp_path) as bot:
            await bot.db._write("CREATE TABLE pending_voice_unmutes (guild_id INTEGER, user_id INTEGER, PRIMARY KEY (guild_id, user_id))")
            await bot.db._write("INSERT INTO pending_voice_unmutes VALUES (?, ?)", (GUILD, USER))
            await bot.add_to("muted_members", GUILD, 4)
        async with running_bot(tmp_path) as bot:
            member = make_member(make_guild())
            for muted in (True, True):
                await happens(bot, "on_voice_state_update", member, Obj(channel=None), in_voice(muted))
            return bot.voice_muted_members, member.edit.call_args.kwargs["mute"], member.edit.call_count

    assert asyncio.run(run()) == ({GUILD: {4}}, False, 1)

def test_removing_a_timeout_by_hand_ends_the_mute(tmp_path):
    async def run():
        async with running_bot(tmp_path) as bot:
            member = make_member(make_guild())
            await use(bot, "mute", member, "10m")
            before = MagicMock(display_name="Sam")
            before.is_timed_out.return_value = True
            await happens(bot, "on_member_update", before, member)
            return bot.is_muted(GUILD, USER), await bot.db.async_get_timed_mutes()

    assert asyncio.run(run()) == (False, {})

def test_a_voice_banned_member_is_disconnected(tmp_path):
    async def run():
        async with running_bot(tmp_path) as bot:
            await bot.add_to("voicebanned_members", GUILD, USER)
            await bot.add_to("muted_members", GUILD, USER)
            member = make_member(make_guild())
            member.voice, member.move_to = in_voice(False), AsyncMock()
            await happens(bot, "on_voice_state_update", member, Obj(channel=None), member.voice)
            return member.move_to.call_args.args[0], member.edit.called

    assert asyncio.run(run()) == (None, False)

def test_help_lists_every_feature_under_a_heading(tmp_path):
    """A new feature that isn't in HELP_CATEGORIES ends up under Other."""
    async def run():
        async with running_bot(tmp_path) as bot:
            interaction = make_interaction(bot, user_id=bot.dev_id)
            return await bot.extensions["cogs.general"].help_pages(interaction)

    pages = asyncio.run(run())
    assert "📦 Other" not in pages
    assert {"mute", "unmute", "voiceban", "purge"} <= {c.name for c in pages["🛡️ Moderation"]}


# --- Logs ---

def test_honeypot_logs_never_receive_other_logs_and_both_warn_about_public_channels(tmp_path):
    async def run():
        async with running_bot(tmp_path) as bot:
            traps, private = make_channel(50), make_channel(51)
            trap = make_channel(7)
            guild = make_guild(traps, private, trap)
            guild.owner_id = 77
            traps.permissions_for.return_value = Obj(view_channel=True)
            private.permissions_for.return_value = Obj(view_channel=False)

            async def choose_channel(name, channel):
                interaction = make_interaction(bot, 77)
                interaction.guild = guild
                cog, callback = command(bot, name)
                await callback(cog, interaction, channel)
                return interaction.response.send_message.call_args.args[0]

            await bot.add_to("blocked_words", GUILD, "badword")
            await bot.set_value("honeypot_channels", GUILD, 7)
            member = make_member(guild)
            replies = [await choose_channel("honeypot_logs", traps)]
            await happens(bot, "on_message", make_message(member, make_channel(), "badword secret"))
            assert not traps.send.called
            replies += [await choose_channel("setlogchannel", private), await choose_channel("honeypot_logs", traps)]
            await happens(bot, "on_message", make_message(make_member(guild, 4), make_channel(), "badword secret"))
            await happens(bot, "on_message", make_message(member, trap, "buy now"))
            return replies, log_text(traps), log_text(private)

    replies, traps, private = asyncio.run(run())
    assert "Everyone can see" in replies[0] and "/setlogchannel" in replies[0]
    assert "Everyone" not in replies[1] and "/setlogchannel" not in replies[2]
    assert "Honeypot Triggered" in traps and "secret" not in traps
    assert "secret" in private and "Honeypot Triggered" not in private


# --- Saved settings: memory never runs ahead of the database ---

async def save_name(bot, member):
    await use(bot, "name change", member, "Sammy")

async def forget_name(bot, member):
    await use(bot, "name remove", member)

@pytest.mark.parametrize("prepare, change, setting", [
    (save_name, forget_name, "enforced_names"),
    (None, save_name, "enforced_names"),
])
def test_a_nickname_change_that_cannot_be_saved_does_not_half_happen(tmp_path, prepare, change, setting):
    async def run():
        async with running_bot(tmp_path) as bot:
            member = make_member(make_guild())
            if prepare:
                await prepare(bot, member)
            before = copy.deepcopy(getattr(bot, setting))
            bot.db._write = AsyncMock(side_effect=sqlite3.OperationalError("disk full"))
            with pytest.raises(sqlite3.OperationalError):
                await change(bot, member)
            return before.get(GUILD) or {}, getattr(bot, setting).get(GUILD) or {}

    before, after = asyncio.run(run())
    assert before == after

def test_settings_are_the_same_after_a_restart(tmp_path):
    names = ("welcome_settings", "enforced_names", "temp_generators")

    async def run():
        async with running_bot(tmp_path) as bot:
            member = make_member(make_guild())
            await save_name(bot, member)
            await use(bot, "welcome setup", make_channel(WELCOME), "Hi", "Bye")
            for channel_id in (30, 31):
                await use(bot, "tempvoice setup", make_channel(channel_id))
            await use(bot, "tempvoice remove", make_channel(30))
            before = {name: getattr(bot, name) for name in names}
        async with running_bot(tmp_path) as bot:
            after = {name: copy.deepcopy(getattr(bot, name)) for name in names}
            await use(bot, "welcome disable")
            await forget_name(bot, member)
        async with running_bot(tmp_path) as bot:
            return before, after, {name: getattr(bot, name) for name in names}

    before, after, cleared = asyncio.run(run())
    assert before == after == {
        "welcome_settings": {GUILD: {"channel_id": WELCOME, "welcome_msg": "Hi", "goodbye_msg": "Bye"}},
        "enforced_names": {GUILD: {USER: ("Sammy", "enabled")}},
        "temp_generators": {31},
    }
    assert cleared == {"welcome_settings": {}, "enforced_names": {}, "temp_generators": {31}}


# --- A giveaway from start to reroll ---

def test_a_giveaway_can_be_started_entered_ended_and_rerolled(tmp_path):
    async def run():
        async with running_bot(tmp_path) as bot:
            channel = make_channel()
            channel.send.return_value = message = MagicMock(id=5, embeds=[discord.Embed()], edit=AsyncMock())
            channel.fetch_message = AsyncMock(return_value=message)
            guild = make_guild(channel)
            guild.chunked, guild.get_channel_or_thread = False, guild.get_channel
            bot.get_guild = lambda _: guild
            fan_role = Role("fan", 3)

            async def owner_uses(name, *options):
                interaction = make_interaction(bot, user_id=77)
                interaction.guild, guild.owner_id = guild, 77
                cog, callback = command(bot, name)
                await callback(cog, interaction, *options)
                return interaction.followup.send.call_args.args[0]

            replies = [await owner_uses("giveaway", "1h", 1, "Nitro", channel, fan_role)]
            required = await bot.db.async_get_giveaway_requirement(1)
            for user_id in (10, 11):
                await bot.db.async_toggle_giveaway_entry(1, user_id)
            await bot.get_cog("GiveawaysCog").giveaway_check_loop.coro(bot.get_cog("GiveawaysCog"))  # An hour hasn't passed
            replies += [await owner_uses(*step) for step in (
                ("giveaway_reroll", 1), ("giveaway_end", 1), ("giveaway_end", 1), ("giveaway_reroll", 1), ("giveaway_reroll", 1)
            )]
            return required, replies, [call.args[0] for call in channel.send.call_args_list if call.args]

    required, replies, posts = asyncio.run(run())
    assert required == 3
    assert [reply[0] for reply in replies] == ["✅", "❌", "✅", "❌", "✅", "❌"]
    assert replies[2] == "✅ Ended the giveaway for **Nitro**."
    # Two people entered, so the reroll must pick the other one
    assert len(posts) == 2 and sorted("<@10>" in post for post in posts) == [False, True]


# --- Squads: /teams and Squad Roll ---

def squad_of(count, **options):
    return squads.new_squad(USER, {str(i): f"Player {i}" for i in range(1, count + 1)}, **options)

def sizes(state) -> list[int]:
    return sorted(map(len, state["teams"]))

@pytest.mark.parametrize("players, options, expected", [
    (6, {}, [3, 3]), (7, {}, [3, 4]), (2, {}, [1, 1]), (10, {"team_count": 3}, [3, 3, 4]), (7, {"team_size": 3}, [2, 2, 3]), (2, {"team_count": 5}, [1, 1])
])
def test_teams_are_as_even_as_possible(players, options, expected):
    state = squad_of(players, **options)
    squads.split(state)
    assert sizes(state) == expected
    assert sorted(key for team in state["teams"] for key in team) == sorted(state["players"])

@pytest.mark.parametrize("players", [3, 4, 6])
def test_splitting_again_never_gives_the_same_teams(players):
    state = squad_of(players)
    squads.split(state)
    for _ in range(100):
        before = {frozenset(team) for team in state["teams"]}
        squads.split(state)
        assert {frozenset(team) for team in state["teams"]} != before

def test_a_latecomer_joins_the_smaller_team_and_nobody_else_moves():
    state = squad_of(5)
    squads.split(state)
    squads.roll(state)
    before = copy.deepcopy(state["teams"])
    squads.add_player(state, "50", "Late")
    small = min((0, 1), key=lambda i: len(before[i]))
    assert state["teams"][small] == [*before[small], "50"] and state["teams"][1 - small] == before[1 - small]
    assert state["picks"]["50"]["op"] in squads.siege.pools[f"{state['sides'][small]}_ops"]

@pytest.fixture
def siege_pools(monkeypatch):
    with open(siegeroulette.SIEGE_FILE, encoding="utf-8") as f:
        pools = json.load(f)
    monkeypatch.setattr(squads.siege, "pools", pools)
    return pools

def ops_on(state, index) -> list[str]:
    return [state["picks"][key]["op"] for key in state["teams"][index]]

def test_two_teams_swap_sides_every_round_and_never_share_an_operator(siege_pools):
    state = squad_of(10)
    squads.split(state)
    for number in range(1, 40):
        squads.roll(state)
        assert state["round"] == number
        assert state["sides"] == (["attack", "defense"] if number % 2 else ["defense", "attack"])
        for index, side in enumerate(state["sides"]):
            assert set(ops_on(state, index)) <= set(siege_pools[f"{side}_ops"])
            assert len(set(ops_on(state, index))) == 5
            assert state["strats"][index] in siege_pools[f"{side}_strats"] + siege_pools["general_strats"]

def test_everyone_gets_one_reroll_per_round(siege_pools):
    state = squad_of(4)
    squads.split(state)
    squads.roll(state)
    before = state["picks"]["1"]["op"]
    squads.reroll(state, "1")
    assert state["picks"]["1"]["op"] != before
    with pytest.raises(squads.ActionError):
        squads.reroll(state, "1")
    squads.roll(state)
    squads.reroll(state, "1")

def test_siege_refuses_teams_it_cannot_play_with(siege_pools):
    for state in (squad_of(6), squad_of(0)):
        with pytest.raises(squads.ActionError):
            squads.roll(state, "attack")
    for players, count in ((12, 2), (6, 3)):
        state = squad_of(players, team_count=count)
        squads.split(state)
        with pytest.raises(squads.ActionError):
            squads.roll(state)

def test_only_your_own_team_can_see_its_strat(siege_pools):
    state = squad_of(4)
    squads.split(state)
    squads.roll(state)
    state["strats"] = ["PLAN A", "PLAN B"]
    assert "PLAN" not in str(squads.build_embed(state).to_dict())
    for index, team in enumerate(state["teams"]):
        for key in team:
            seen = squads.secret_strats(state, int(key))
            assert ("PLAN A" in seen, "PLAN B" in seen) == (index == 0, index == 1)
    with pytest.raises(squads.ActionError):
        squads.secret_strats(state, 1234)

def test_the_host_can_pass_on_the_strat_of_a_team_that_was_typed_in(siege_pools):
    state = squads.new_squad(USER, {players.guest_key(name): name for name in "abcd"})
    squads.split(state)
    squads.roll(state)
    seen = squads.secret_strats(state, USER)
    assert all(strat in seen for strat in state["strats"])

def test_one_squad_sees_its_strat_and_plays_the_side_the_host_picked(siege_pools):
    state = squad_of(5)
    squads.roll(state, "defense")
    assert state["strats"][0] in squads.build_embed(state).description
    assert {pick["op"] for pick in state["picks"].values()} <= set(siege_pools["defense_ops"])

@pytest.mark.parametrize("players, options", [(10, {}), (100, {"team_count": 25}), (100, {}), (1, {})])
def test_squads_always_fit_in_a_discord_message(siege_pools, players, options):
    state = squad_of(players, **options)
    state["players"] = {key: "_" * 32 for key in state["players"]}
    stages = [lambda: None]
    if players > 1:
        stages.append(lambda: squads.split(state))
    if players == 10:
        stages.append(lambda: squads.roll(state))
    for stage in stages:
        stage()
        embed = squads.build_embed(state)
        assert len(embed) <= 6000 and len(embed.description) <= 4096 and len(embed.fields) <= 25
        assert all(0 < len(field.value) <= 1024 for field in embed.fields)

def test_every_operator_in_the_roulette_has_real_weapons(siege_pools):
    for side in ("attack", "defense"):
        for operator in siege_pools[f"{side}_ops"]:
            assert siegeroulette.OPERATOR_LOADOUTS[operator]["side"] == side

def test_an_operator_without_a_sidearm_is_never_given_one_or_told_to_use_it():
    assert siegeroulette.OPERATOR_LOADOUTS["Blackbeard"]["secondaries"] == []
    for _ in range(300):
        _, sidearm, _, challenge = siegeroulette.pick_loadout("Blackbeard", "attack")
        assert sidearm == "No secondary" and "Secondary" not in challenge

def test_every_strat_has_a_name_and_none_is_listed_twice(siege_pools):
    strats = [strat for side in ("attack", "defense", "general") for strat in siege_pools[f"{side}_strats"]]
    names = [re.fullmatch(r"\*\*(.+?):\*\* .+", strat)[1].casefold() for strat in strats]
    assert len(set(names)) == len(names)

def test_strats_never_tell_you_which_operator_to_play(siege_pools):
    """Players choose or roll their own, so every strat has to work with anyone."""
    operators = "|".join(map(re.escape, siege_pools["attack_ops"] + siege_pools["defense_ops"]))
    for side in ("attack", "defense", "general"):
        for strat in siege_pools[f"{side}_strats"]:
            rules = strat.split(":**", 1)[1]
            assert not re.search(rf"\b({operators})\b", rules), strat

# Clicking through it like on Discord

class Screen:
    """A squad's message, as people would see and click it."""
    def __init__(self, bot):
        self.bot = bot
        self.embed = self.view = None

    def show(self, *args, embed=None, view=None, ephemeral=False, **kwargs):
        if embed is not None and not ephemeral:
            self.embed, self.view = embed, view
        return MagicMock(id=555)

    def person(self, user_id, name="Sam"):
        interaction = make_interaction(self.bot, user_id)
        interaction.user.display_name = name
        interaction.guild.owner_id = 0
        # Where the bot isn't a member, posting in the channel is refused
        interaction.channel.send = AsyncMock(side_effect=discord_error(discord.Forbidden, 403, "Missing Access"))
        interaction.response.is_done = MagicMock(return_value=True)
        interaction.followup.send.side_effect = self.show
        interaction.edit_original_response = AsyncMock(side_effect=self.show)
        interaction.delete_original_response = AsyncMock()
        return interaction

    def buttons(self) -> dict:
        return {item.item.label: item for item in self.view.children if hasattr(item.item, "label")} if self.view else {}

    async def click(self, label, user_id=USER, name="Sam", button=None):
        interaction = self.person(user_id, name)
        await (button or self.buttons()[label]).callback(interaction)
        interaction.channel.send.assert_not_called()
        return interaction

    def text(self) -> str:
        return json.dumps(self.embed.to_dict(), ensure_ascii=False)

def told(interaction) -> str:
    """What only the person who clicked was told."""
    return " ".join(call.args[0] for call in interaction.followup.send.call_args_list if call.kwargs.get("ephemeral"))

async def open_screen(bot, *options, name="Devy"):
    screen = Screen(bot)
    interaction = screen.person(USER, name)
    cog, callback = command(bot, "teams")
    await callback(cog, interaction, *options)
    return screen

def test_a_whole_siege_night_where_the_bot_is_not_a_member(tmp_path):
    async def night():
        with open(siegeroulette.SIEGE_FILE, encoding="utf-8") as f:
            (tmp_path / "siege_data.json").write_text(f.read(), encoding="utf-8")
        async with running_bot(tmp_path) as bot:
            screen = await open_screen(bot)
            assert "Devy" in screen.text()
            await asyncio.gather(*(screen.click("Join", user_id, f"Friend {user_id}") for user_id in range(10, 15)))
            assert all(f"Friend {user_id}" in screen.text() for user_id in range(10, 15))

            # Only the person who started it has the controls
            for label in ("Split", "Roll Attack", "Edit Players", "Move Down", "End"):
                assert "Only <@3>" in told(await screen.click(label, 10))
            assert not screen.embed.fields

            await screen.click("Split")
            assert [field.name for field in screen.embed.fields] == ["Team 1 (3)", "Team 2 (3)"]
            first_round = screen.buttons()["Roll Siege"]
            await screen.click("Roll Siege")
            await screen.click(None, button=first_round)  # A double-click doesn't skip a round
            assert "Round 1" in screen.embed.title
            assert "Team" in told(await screen.click("My Strat", 10))
            assert told(await screen.click("Reroll", 10)) == ""
            assert "already used" in told(await screen.click("Reroll", 10))
            await screen.click("Next Round")
            assert "Round 2" in screen.embed.title and "Team 1: Defense" in screen.embed.fields[0].name
            await screen.click("Leave", 11)
            assert "Friend 11" not in screen.text()

            moved = await screen.click("Move Down")
            moved.delete_original_response.assert_awaited_once()
            assert "Round 2" in screen.embed.title
            await screen.click("One Squad")
            await screen.click("Roll Defense")
            assert "Defense" in screen.embed.fields[0].name and "📋" in screen.embed.description
            await screen.click("End")
            assert screen.view is None and "ended" in screen.embed.description
    asyncio.run(night())

def test_typed_names_split_right_away_and_can_be_changed(tmp_path):
    async def play():
        async with running_bot(tmp_path) as bot:
            screen = await open_screen(bot, "Ann, Bob, Cat, Ann")
            assert sorted(len(field.value.split("\n")) for field in screen.embed.fields) == [1, 2]
            form = await screen.click("Edit Players")
            modal = form.response.send_modal.call_args.args[0]
            assert modal.names.default.count(",") == 2
            modal.names._value = "Ann, Cat, Dan"
            await modal.on_submit(screen.person(USER))
            assert "Dan" in screen.text() and "Bob" not in screen.text()
    asyncio.run(play())

def test_the_host_can_take_out_a_friend_who_left_without_pressing_leave(tmp_path):
    async def play():
        async with running_bot(tmp_path) as bot:
            screen = await open_screen(bot)
            for user_id in (10, 11):
                await screen.click("Join", user_id, f"Friend {user_id}")
            await screen.click("Split")
            modal = (await screen.click("Edit Players")).response.send_modal.call_args.args[0]
            modal.names._value, modal.removed._values = "Console Carl", ["10"]
            await modal.on_submit(screen.person(USER))
            assert "Friend 10" not in screen.text() and "Friend 11" in screen.text() and "Console Carl" in screen.text()
            assert sorted(len(field.value.split("\n")) for field in screen.embed.fields) == [1, 2]
    asyncio.run(play())

def test_a_squad_keeps_working_after_a_restart_and_closes_when_forgotten(tmp_path, monkeypatch):
    async def play():
        async with running_bot(tmp_path) as bot:
            before = await open_screen(bot)
        async with running_bot(tmp_path) as bot:
            screen = Screen(bot)
            join = before.buttons()["Join"].item
            [(pattern, kind)] = [(p, k) for p, k in bot._connection._view_store._dynamic_items.items() if "squad" in p.pattern]
            button = await kind.from_custom_id(None, join, pattern.fullmatch(join.custom_id))
            await screen.click(None, 10, "Friend", button=button)
            assert "Friend" in screen.text() and "Devy" in screen.text()
            later = time.time() + 12 * 3600 + 5
            monkeypatch.setattr(time, "time", lambda: later)
            await screen.click("Join", 11, "Later")
            assert screen.view is None and "closed" in screen.embed.description
    asyncio.run(play())

def test_the_siege_dashboard_opens_a_squad_and_shares_rolls_where_the_bot_is_not_a_member(tmp_path):
    async def play():
        async with running_bot(tmp_path) as bot:
            module = bot.extensions["cogs.siegeroulette"]
            screen = Screen(bot)
            dashboard = module.SiegeRouletteView(bot)
            await dashboard.btn_squad_roll.callback(screen.person(USER, "Devy"))
            assert "Devy" in screen.text() and "Join" in screen.buttons()
            module.last_results[USER] = discord.Embed(title="My roll")
            sharing = screen.person(USER)
            await dashboard.btn_post_squad.callback(sharing)
            assert screen.embed.title == "My roll" and "Posted" in told(sharing)
    asyncio.run(play())

def menu(screen, setting):
    return next(item for item in screen.view.children if getattr(item, "setting", None) == setting)

async def choose(screen, setting, value, user_id=USER):
    interaction = screen.person(user_id)
    interaction.data = {"values": [value]}
    await menu(screen, setting).callback(interaction)
    return interaction

async def open_tournament(bot, *options):
    screen = Screen(bot)
    cog, callback = command(bot, "tournament")
    await callback(cog, screen.person(USER, "Devy"), *options)
    return screen

def test_a_whole_tournament_where_the_bot_is_not_a_member(tmp_path):
    async def night():
        with open(siegeroulette.SIEGE_FILE, encoding="utf-8") as f:
            (tmp_path / "siege_data.json").write_text(f.read(), encoding="utf-8")
        async with running_bot(tmp_path) as bot:
            screen = await open_tournament(bot, "Siege Night")
            await asyncio.gather(*(screen.click("Join", user_id, f"Friend {user_id}") for user_id in range(10, 15)))
            assert "Players (6)" in screen.text() and "Devy" in screen.text()
            assert "Only the tournament host" in told(await screen.click("Start", 10))
            assert "Only the tournament host" in told(await choose(screen, "format", "knockout", 10))
            await choose(screen, "format", "mix5")
            await choose(screen, "format", "mix3")
            await choose(screen, "size", "3")

            # Someone is on console, and someone else went to bed
            modal = (await screen.click("Edit Players")).response.send_modal.call_args.args[0]
            assert len(modal.to_dict()["components"]) == 2
            modal.names._value = "Console Carl"
            modal.removed._values = ["14"]
            await modal.on_submit(screen.person(USER))
            assert "Console Carl" in screen.text() and "Friend 14" not in screen.text()

            await screen.click("Start")
            assert "Match 1" in screen.embed.title
            assert [len(field.value.split("\n")) for field in screen.embed.fields[:2]] == [3, 3]

            squad = await screen.click("Roll Siege")
            assert "Squad Roll: Round 1" in screen.embed.title  # The fake screen shows the newest message
            blue = squad.followup.send.call_args.kwargs["embed"].fields[0].value
            assert blue.count("•") == 6

            live = bot.extensions["cogs.tournament"].live
            screen.show(**live.draw(1, await live.load(bot.db, 1)))
            moved = await screen.click("Move Down")
            moved.delete_original_response.assert_awaited_once()
            for _ in range(100):
                if "Blue Won" not in screen.buttons():
                    break
                await screen.click(random.choice(("Blue Won", "Orange Won")))
            assert "wins!" in screen.embed.description
            await screen.click("Undo")
            assert "Blue Won" in screen.buttons()
            while "Blue Won" in screen.buttons():
                await screen.click(random.choice(("Blue Won", "Orange Won")))
            again = await screen.click("Play Again")
            new = again.followup.send.call_args.kwargs["embed"]
            assert "Players (6)" in new.fields[0].name
            assert "Play Again" not in screen.buttons()
    asyncio.run(night())

def test_a_knockout_can_roll_siege_and_ends_with_a_best_of_3(tmp_path):
    async def play():
        with open(siegeroulette.SIEGE_FILE, encoding="utf-8") as f:
            (tmp_path / "siege_data.json").write_text(f.read(), encoding="utf-8")
        async with running_bot(tmp_path) as bot:
            screen = await open_tournament(bot, "Cup", "Ann, Bob, Cat, Dan")
            await choose(screen, "format", "knockout")
            await screen.click("Start")
            view, embed = screen.view, screen.embed
            await screen.click("Roll Siege")
            assert "Squad Roll" in screen.embed.title
            screen.view, screen.embed = view, embed
            await screen.click("Team 1 Won")
            assert "(1 won)" in screen.embed.fields[0].name
            await screen.click("Team 1 Won")
            assert "Team 1 wins!" in screen.embed.description and "(2-0)" in screen.embed.description
    asyncio.run(play())

def test_tournament_menus_and_buttons_work_after_a_restart(tmp_path):
    async def play():
        async with running_bot(tmp_path) as bot:
            before = await open_tournament(bot)
        async with running_bot(tmp_path) as bot:
            await bot.register_persistent_views()
            for item in before.view.children:
                known = [(p, k) for p, k in bot._connection._view_store._dynamic_items.items() if p.fullmatch(item.item.custom_id)]
                assert len(known) == 1
                await known[0][1].from_custom_id(None, item.item, known[0][0].fullmatch(item.item.custom_id))
    asyncio.run(play())


# --- Polls ---

class PollScreen:
    """A poll's card, as people would see and click it, in a server the bot isn't in."""
    def __init__(self, bot):
        self.bot = bot
        self.view, self.announced = None, []

    def show(self, *args, view=None, ephemeral=False, **kwargs):
        if not ephemeral:
            assert kwargs["allowed_mentions"].to_dict() == {"parse": []}
            if view is not None:
                self.view = view
            else:
                self.announced.append(args[0])
        return Obj(message_id=555)

    def person(self, user_id=USER):
        interaction = make_interaction(self.bot, user_id)
        interaction.guild.owner_id = 0
        interaction.channel_id = CHANNEL
        interaction.channel.send = AsyncMock(side_effect=discord_error(discord.Forbidden, 403, "Missing Access"))
        interaction.response.is_done = MagicMock(return_value=True)
        interaction.response.send_message.side_effect = self.show
        interaction.followup.send.side_effect = self.show
        interaction.edit_original_response = AsyncMock(side_effect=self.show)
        return interaction

    async def make(self, choices="Siege, Valorant, Minecraft", length=86400, **extras):
        cog = self.bot.get_cog("PollsCog")
        await cog.post(self.person(), "What tonight?", [c.strip() for c in choices.split(",")], length, **extras)
        return self

    def buttons(self) -> list:
        return [item for item in self.view.walk_children() if hasattr(item, "custom_id")]

    def labels(self) -> list[str]:
        return [button.item.label for button in self.buttons()]

    async def press(self, action, arg="", user_id=USER):
        interaction = self.person(user_id)
        button = next(b for b in self.buttons() if b.item.custom_id.split(":")[2:] == [action, str(arg)])
        await button.callback(interaction)
        interaction.channel.send.assert_not_called()
        return interaction

    async def submit(self, action, value, user_id=USER):
        """Opens a button's form and sends it filled in."""
        opened = await self.press(action, user_id=user_id)
        if not opened.response.send_modal.called:
            return opened
        form, interaction = opened.response.send_modal.call_args.args[0], self.person(user_id)
        if action == "add":
            form.text._value = value
        else:
            form.choice._values = [value]
        await form.on_submit(interaction)
        return interaction

    def text(self) -> str:
        return json.dumps(self.view.to_components(), ensure_ascii=False)

    async def state(self, poll_id=1):
        return await self.bot.extensions["cogs.polls"].live.load(self.bot.db, poll_id)

    async def run_out(self):
        """Makes the poll's time be up."""
        state = await self.state()
        state["end"] = int(time.time()) - 5
        await self.bot.extensions["cogs.polls"].live.save(self.bot.db, 1, state)
        await self.bot.db._write("UPDATE card_polls SET end_time = ?", (state["end"],))

def with_poll(tmp_path, play, *options, **extras):
    async def run():
        async with running_bot(tmp_path) as bot:
            await play(await PollScreen(bot).make(*options, **extras))
    asyncio.run(run())

def test_votes_can_be_moved_and_taken_back(tmp_path):
    async def play(screen):
        assert "voted for **Siege**" in told(await screen.press("vote", 0))
        assert "voted for **Valorant**" in told(await screen.press("vote", 1))
        assert [c["votes"] for c in (await screen.state())["choices"]] == [[], [USER], []]
        assert "1 vote · 100%" in screen.text() and "Valorant** 👑" in screen.text()
        assert "took back" in told(await screen.press("vote", 1))
        assert "0 people voted" in screen.text()
    with_poll(tmp_path, play)

def test_simultaneous_votes_all_count(tmp_path):
    async def play(screen):
        await asyncio.gather(*(screen.press("vote", user_id % 3, user_id) for user_id in range(30, 60)))
        assert [len(c["votes"]) for c in (await screen.state())["choices"]] == [10, 10, 10]
        assert "30 people voted" in screen.text()
    with_poll(tmp_path, play)

def test_picking_several_shows_the_share_of_people(tmp_path):
    async def play(screen):
        await screen.press("vote", 0)
        assert "**Siege**, **Valorant**" in told(await screen.press("vote", 1))
        await screen.press("vote", 1, 10)
        assert "2 votes · 100%" in screen.text() and "1 vote · 50%" in screen.text()
        await screen.press("end")
        assert "**Valorant** won, picked by 2 of 2 people" in screen.announced[0]
    with_poll(tmp_path, play, multi=True)

def test_only_the_maker_can_end_a_poll_and_the_winner_is_announced(tmp_path):
    async def play(screen):
        await screen.press("vote", 0, 10)
        assert "Only <@3>" in told(await screen.press("end", user_id=10))
        assert not screen.announced
        before = screen.view
        await screen.press("end")
        assert "**Siege** won, with 1 of 1 vote!" in screen.announced[0]
        assert not screen.buttons() and "Siege** 🏆" in screen.text()
        screen.view = before  # Someone whose screen is out of date
        assert "has ended" in told(await screen.press("vote", 1, 11))
        assert "1 person voted" in screen.text() and len(screen.announced) == 1
    with_poll(tmp_path, play)

def test_a_tie_can_be_settled_once(tmp_path):
    async def play(screen):
        await screen.press("vote", 0, 10)
        await screen.press("vote", 1, 11)
        await screen.press("end")
        assert "a tie between **Siege** and **Valorant**, with 1 vote each" in screen.announced[0]
        assert screen.labels() == ["Pick for Us"]
        assert "Only <@3>" in told(await screen.press("pick", user_id=10))
        view = screen.view
        await screen.press("pick")
        picked = (await screen.state())["picked"]
        assert picked in (0, 1) and "🏆" in screen.text() and not screen.buttons()
        screen.view = view
        await screen.press("pick")
        assert (await screen.state())["picked"] == picked and len(screen.announced) == 2
    with_poll(tmp_path, play)

def test_nobody_voting_is_not_a_tie(tmp_path):
    async def play(screen):
        await screen.press("end")
        assert "Nobody voted" in screen.announced[0] and not screen.buttons()
    with_poll(tmp_path, play)

def test_voters_can_be_looked_up_only_in_a_public_poll(tmp_path):
    async def public(screen):
        await screen.press("vote", 0, 10)
        shown = (await screen.press("names", user_id=11)).followup.send.call_args
        assert shown.kwargs["ephemeral"] and "<@10>" in shown.kwargs["embed"].description
        assert "Votes are public" in screen.text()

    async def private(screen):
        await screen.press("vote", 0, 10)
        assert "See Votes" not in screen.labels() and "<@10>" not in screen.text()
        interaction = screen.person()
        await polls.live.press(interaction, 1, "names")
        interaction.followup.send.assert_not_called()
    for name, play, extras in (("a", public, {"public": True}), ("b", private, {})):
        (tmp_path / name).mkdir()
        with_poll(tmp_path / name, play, **extras)

def test_friends_can_add_one_choice_each_and_the_maker_can_remove_it(tmp_path):
    async def play(screen):
        assert "Remove a Choice" not in screen.labels()
        await screen.submit("add", "  Mario   Kart ", 10)
        assert "**Mario Kart**" in screen.text()
        assert "one per person" in told(await screen.submit("add", "Golf", 10))
        assert "already in the poll" in told(await screen.submit("add", "SIEGE", 11))
        await screen.press("vote", 3, 11)
        assert "Only <@3>" in told(await screen.press("remove", user_id=10))
        stale = screen.view
        await screen.submit("remove", "3")
        assert "Mario" not in screen.text() and "0 people voted" in screen.text()
        await screen.submit("add", "Golf", 12)
        screen.view = stale  # The old button must not vote for the choice that came after it
        assert "was removed" in told(await screen.press("vote", 3, 13))
        for user_id in range(20, 26):
            await screen.submit("add", f"Game {user_id}", user_id)
        assert len((await screen.state())["choices"]) == 10 and "Add a Choice" not in screen.labels()
    with_poll(tmp_path, play, adding=True)

def test_choices_are_fixed_unless_the_maker_allows_adding(tmp_path):
    async def play(screen):
        assert "Add a Choice" not in screen.labels()
        with pytest.raises(polls.ActionError):
            polls.add_choice(await screen.state(), 10, "Golf")
    with_poll(tmp_path, play)

def test_a_poll_ends_on_time_where_the_bot_is_a_member(tmp_path):
    async def play(screen):
        await screen.press("vote", 0, 10)
        await screen.run_out()
        message = MagicMock(edit=AsyncMock(), reply=AsyncMock())
        channel = MagicMock(get_partial_message=MagicMock(return_value=message))
        screen.bot.get_channel = {CHANNEL: channel}.get
        cog = screen.bot.get_cog("PollsCog")
        message.edit.side_effect = discord_error(discord.DiscordServerError, 503)
        await cog.end_loop.coro(cog)
        assert not (await screen.state())["ended"]  # Tries again when Discord is back
        message.edit.side_effect = None
        await cog.end_loop.coro(cog)
        await cog.end_loop.coro(cog)
        channel.get_partial_message.assert_called_with(555)
        message.reply.assert_awaited_once()
        assert "**Siege** won" in message.reply.call_args.args[0] and not pings_everyone(message.reply.call_args)
        assert (await screen.state())["ended"]
    with_poll(tmp_path, play)

def test_a_late_vote_does_not_count_and_ends_the_poll_where_the_bot_is_not_a_member(tmp_path):
    async def play(screen):
        await screen.press("vote", 0, 10)
        await screen.run_out()
        cog = screen.bot.get_cog("PollsCog")
        screen.bot.get_channel = lambda channel_id: None
        await cog.end_loop.coro(cog)
        assert not screen.announced
        assert "has ended" in told(await screen.press("vote", 1, 11))
        assert "**Siege** won, with 1 of 1 vote!" in screen.announced[0]
        assert not await screen.bot.db.async_get_due_card_polls(int(time.time()))
    with_poll(tmp_path, play)

def test_a_poll_can_run_without_an_end(tmp_path):
    async def play(screen):
        assert "Ends" not in screen.text() and (await screen.state())["end"] is None
    with_poll(tmp_path, play, length=0)

def test_poll_command_opens_a_form_and_the_form_makes_the_poll(tmp_path):
    async def play():
        async with running_bot(tmp_path) as bot:
            screen, (cog, callback) = PollScreen(bot), command(bot, "poll")
            interaction = screen.person()
            await callback(cog, interaction, "What tonight?", None)
            form = interaction.response.send_modal.call_args.args[0]
            assert len(form.to_components()) == 4 and form.question.default == "What tonight?"

            form.question._value, form.choices._value = "What tonight?", "Siege\n\nsiege\n"
            form.length._values, form.extras._values = ["3600"], ["multi", "adding"]
            sent = screen.person()
            await form.on_submit(sent)
            assert "2 to 10" in told(sent) and "What tonight?\nSiege" in told(sent)
            assert screen.view is None

            form.choices._value = "🎯 Siege, ranked\nValorant"
            await form.on_submit(screen.person())
            state = await screen.state()
            assert [c["text"] for c in state["choices"]] == ["🎯 Siege, ranked", "Valorant"]
            assert (state["multi"], state["public"], state["adding"]) == (True, False, True)
            assert 3590 < state["end"] - time.time() <= 3600

            await callback(cog, screen.person(), "Typed?", "A, B|C")
            assert [c["text"] for c in (await screen.state(2))["choices"]] == ["A, B", "C"]
    asyncio.run(play())

def test_the_biggest_poll_fits_on_a_card(monkeypatch):
    pieces = {name[:-4] for name in os.listdir(polls.BAR_FOLDER)}
    monkeypatch.setattr(polls, "bar_emojis", {name: f"<:{name}:1234567890123456789>" for name in pieces})
    state = polls.new_poll("q" * 250, [f"{i}" + "c" * 79 for i in range(10)], 10 ** 18, 1800000000, True, True, True)
    for choice in state["choices"]:
        choice["added"], choice["votes"] = True, list(range(1000))
    for state["ended"] in (False, True):
        view = polls.build_card(1, state)
        assert view.total_children_count <= 40
        assert view.content_length() <= 4000

def test_every_bar_uses_images_that_exist(monkeypatch):
    names = {name[:-4] for name in os.listdir(polls.BAR_FOLDER)}
    monkeypatch.setattr(polls, "bar_emojis", {name: f"{name} " for name in names})
    used = {name for color in range(12) for share in range(1001) for name in polls.draw_bar(share / 1000, color).split()}
    assert used == names
    assert polls.draw_bar(0.001, 0) != polls.draw_bar(0, 0) and polls.draw_bar(0.999, 0) != polls.draw_bar(1, 0)

def test_bar_images_are_uploaded_only_once(monkeypatch):
    monkeypatch.setattr(polls, "bar_emojis", {})
    on_discord = []

    async def create(name, image):
        assert image.startswith(b"\x89PNG")
        emoji = MagicMock(__str__=lambda self: f"<:{name}:1>")
        emoji.name = name
        on_discord.append(emoji)
        return emoji
    bot = MagicMock(fetch_application_emojis=AsyncMock(side_effect=lambda: list(on_discord)), create_application_emoji=AsyncMock(side_effect=create))
    asyncio.run(polls.upload_bar_emojis(bot))
    asyncio.run(polls.upload_bar_emojis(bot))
    assert len(on_discord) == len(polls.bar_emojis) == bot.create_application_emoji.await_count

def test_poll_buttons_work_after_a_restart(tmp_path):
    async def play():
        async with running_bot(tmp_path) as bot:
            before = await PollScreen(bot).make()
            cards = before.view.to_components()
        async with running_bot(tmp_path) as bot:
            # Goes through discord.py's own handling of a click on a message it has never seen
            data = {
                "id": "555", "channel_id": "2", "author": {"id": "99", "username": "bot", "discriminator": "0", "avatar": None}, "content": "",
                "timestamp": "2026-12-27T00:00:00+00:00", "edited_timestamp": None, "tts": False, "mention_everyone": False, "mentions": [],
                "mention_roles": [], "attachments": [], "embeds": [], "pinned": False, "type": 0, "flags": 1 << 15, "components": cards
            }
            screen = PollScreen(bot)
            interaction = screen.person()
            interaction.message = discord.Message(state=bot._connection, channel=MagicMock(id=2), data=data)
            interaction.data = {"custom_id": "cardpoll:1:vote:1", "component_type": 2}
            store = bot._connection._view_store
            [(pattern, factory)] = [(p, f) for p, f in store._dynamic_items.items() if p.fullmatch("cardpoll:1:vote:1")]
            await store.schedule_dynamic_item_call(2, factory, interaction, "cardpoll:1:vote:1", pattern.fullmatch("cardpoll:1:vote:1"))
            assert "voted for **Valorant**" in told(interaction)
            assert (await screen.state())["choices"][1]["votes"] == [USER]
    asyncio.run(play())

def test_polls_from_the_old_version_still_take_votes(tmp_path):
    async def play():
        async with running_bot(tmp_path) as bot:
            await bot.db._write("INSERT INTO polls VALUES (?, ?, ?, ?, ?)", (77, GUILD, CHANNEL, "Old?", json.dumps(["Yes", "No"])))
            await bot.load_data()
            assert 77 in bot.tracked_messages
            await bot.register_persistent_views()
            message_id, question, options = (await bot.db.async_load_all_polls())[0]
            interaction = make_interaction(bot)
            interaction.message.edit = AsyncMock()
            await polls.PollView(message_id, question, json.loads(options)).children[1].callback(interaction)
            assert "**1** (100%)" in interaction.message.edit.call_args.kwargs["embed"].description
    asyncio.run(play())

def test_old_messages_are_forgotten_but_open_polls_never_are(tmp_path, monkeypatch):
    async def play():
        async with running_bot(tmp_path) as bot:
            await open_screen(bot)
            await open_tournament(bot)
            forever, ended = PollScreen(bot), PollScreen(bot)
            await forever.make(length=0)
            await ended.make()
            await ended.press("end")
            backups = bot.get_cog("BackupsCog")
            bot.db.async_backup = AsyncMock(return_value=None)
            day, left = 86400, []
            for days in (0.4, 0.6, 29, 31):
                with monkeypatch.context() as patch:
                    later = time.time() + days * day
                    patch.setattr(time, "time", lambda: later)
                    await backups.backup_loop.coro(backups)
                left.append([len(await bot.db._fetch(f"SELECT 1 FROM {table}")) for table in ("squads", "tournaments", "card_polls")])
            return left

    assert asyncio.run(play()) == [[1, 1, 2], [0, 1, 2], [0, 1, 2], [0, 0, 1]]

def test_messages_from_before_the_shared_base_keep_working(tmp_path):
    async def play():
        async with running_bot(tmp_path) as bot:
            await open_tournament(bot, "Cup")
            await PollScreen(bot).make()
            old = await PollScreen(bot).make()
            await old.press("end")
            # Back to how the older version saved them
            await bot.db._write("UPDATE tournaments SET state_json = json_remove(state_json, '$.host')")
            await bot.db._write("UPDATE card_polls SET state_json = json_remove(state_json, '$.ended_at')")
            await bot.db._write("ALTER TABLE card_polls DROP COLUMN closes_at")
        async with running_bot(tmp_path) as bot:
            live = bot.extensions["cogs.tournament"].live
            screen = Screen(bot)
            screen.show(**live.draw(1, await live.load(bot.db, 1)))
            assert "Only the tournament host" in told(await screen.click("Cancel", 10))
            await screen.click("Cancel")
            assert "cancelled" in screen.embed.description
            now = time.time()
            closes = [row[0] for row in await bot.db._fetch("SELECT closes_at FROM card_polls ORDER BY poll_id")]
            assert abs(closes[0] - now - 86400) < 60 and abs(closes[1] - now) < 60
            assert await PollScreen(bot).state(1) and await PollScreen(bot).state(2)
    asyncio.run(play())

def test_deleting_a_poll_message_forgets_the_poll(tmp_path):
    async def play(screen):
        assert 555 in screen.bot.tracked_messages
        await screen.bot.load_data()
        assert 555 in screen.bot.tracked_messages
        await screen.bot.db.async_forget_messages({555})
        assert await screen.state() is None
    with_poll(tmp_path, play)


# --- Pets & coins ---

NOW = 1_800_000_000

def make_pet(**changes):
    return pet.new_pet("Biscuit", NOW, "alley_cat") | changes

def purse(coins=0):
    return {"coins": coins, "daily_at": 0, "streak": 0}

class PetScreen:
    """A server where the friend (11) has a pet, and people use commands and press the buttons on its card."""
    def __init__(self, bot, guild):
        self.bot, self.guild = bot, guild
        bot.get_guild = {GUILD: guild}.get
        self.card = self.picture = self.shop = self.told = self.news = None
        self.public = []

    def show(self, *args, view=None, file=None, attachments=None, ephemeral=False, embed=None, **kwargs):
        if isinstance(view, discord.ui.LayoutView):
            assert kwargs["allowed_mentions"].to_dict() == {"parse": []}
            self.card = view
            if file or attachments:
                self.picture = file or attachments[0]
        elif view is not None and [type(item).__name__ for item in view.children] == ["ShowButton"]:
            assert ephemeral
            self.told, self.news = view, kwargs.get("content")
        elif view is not None:
            self.shop = Obj(view=view, embed=embed)
        elif (args or kwargs.get("content")) and not ephemeral:
            self.public.append(args[0] if args else kwargs["content"])

    def person(self, member):
        interaction = make_interaction(self.bot, member.id)
        interaction.user, interaction.guild, interaction.message.id = member, self.guild, 555
        interaction.response.is_done = MagicMock(return_value=False)
        interaction.followup.send.side_effect = self.show
        interaction.edit_original_response = AsyncMock(side_effect=self.show)
        return interaction

    async def use(self, name, member, *options):
        interaction = self.person(member)
        cog, callback = command(self.bot, name)
        await callback(cog, interaction, *options)
        return interaction

    async def press(self, action, member):
        interaction = self.person(member)
        interaction.response.is_done.return_value = True
        await next(b for b in self.card.walk_children() if getattr(b, "action", None) == action).callback(interaction)
        return interaction

    async def go(self, member, world):
        interaction = self.person(member)
        interaction.response.is_done.return_value = True
        interaction.data = {"values": [str(world)]}
        await next(b for b in self.card.walk_children() if type(b).__name__ == "WorldMenu").callback(interaction)
        return interaction

    async def click(self, member, label):
        """Presses a button on a private screen."""
        await next(b for b in self.shop.view.children if (getattr(b, "label", None) or "").startswith(label)).callback(self.person(member))
        return self.shop.embed.description if self.shop.embed else None

    async def choose(self, member, menu, pick, *values):
        getattr(self.shop.view, menu)._values = [*values]
        await getattr(self.shop.view, pick)(self.person(member))
        return self.shop.embed.description

    async def set(self, **changes):
        await self.bot.db.async_visit_pet(11, lambda p, w: p.update(changes))

    async def state(self):
        return await self.bot.db.async_get_pet(11)

    def text(self) -> str:
        return json.dumps(self.card.to_components(), ensure_ascii=False)

    async def offer(self, member, key):
        """Picks something in the shop. Returns the button that buys it."""
        await self.use("shop", member)
        view = self.shop.view
        menu, pick = (view.role_menu, view.pick_role) if key.isdigit() else (view.menu, view.pick)
        menu._values = [key]
        await pick(self.person(member))
        return self.shop.view.children[-1]

    async def buy(self, member, key):
        await self.offer(member, key)
        await self.shop.view.confirm(self.person(member))
        return self.shop.embed.description

    async def hatch(self, member, **changes):
        now = int(time.time())
        await self.bot.hatch_pet(member.id, make_pet(born=now, at=now, **changes))

    async def coins(self, member):
        return (await self.bot.db.async_get_wallet(member.id))["coins"]

def with_pet(tmp_path, play, hatch=True):
    async def run():
        async with running_bot(tmp_path) as bot:
            guild = make_guild()
            owner, friend = make_member(guild, 10), make_member(guild, 11)
            guild.owner_id = owner.id
            screen = PetScreen(bot, guild)
            if hatch:
                await screen.hatch(friend)
                await screen.use("pet", friend)
            await play(screen, owner, friend)
    asyncio.run(run())

def test_needs_go_down_with_time_but_a_pet_never_dies():
    p = make_pet(needs={"food": 100, "fun": 100, "clean": 100})
    assert pet.mood(p) == "happy"
    pet.catch_up(p, NOW + 24 * 3600)
    assert round(p["needs"]["food"]) == 50 and round(p["needs"]["clean"]) == 75
    pet.catch_up(p, NOW + 10 * 86400)
    assert set(p["needs"].values()) == {0} and pet.mood(p) == "sad"
    pet.catch_up(p, NOW)  # A clock that jumps back changes nothing
    assert p["at"] == NOW + 10 * 86400

def test_care_costs_coins_and_a_full_pet_takes_nothing():
    p, w = make_pet(), purse(40)
    pet.care(p, w, USER, "feed", NOW)
    assert w["coins"] == 25 and p["needs"]["food"] == 85 and p["xp"] == 25
    pet.care(p, w, USER, "feed", NOW)
    with pytest.raises(pet.ActionError, match="full"):
        pet.care(p, w, USER, "feed", NOW)
    assert w["coins"] == 10 and p["xp"] == 40  # Only 15 more fit
    p["needs"]["food"] = 0
    with pytest.raises(pet.ActionError, match="costs 15"):
        pet.care(p, w, USER, "feed", NOW)

def test_playing_is_free_and_pays_once_every_two_hours():
    p, w = make_pet(), purse()
    pet.care(p, w, USER, "play", NOW)
    assert pet.FINDS[0] <= w["coins"] <= round(pet.FINDS[1] * pet.HAPPY_BONUS)
    with pytest.raises(pet.ActionError, match="break"):
        pet.care(p, w, USER, "play", NOW + 60)
    pet.care(p, w, 99, "play", NOW + 60)
    pet.care(p, w, USER, "play", NOW + pet.PLAY_WAIT)

def test_care_makes_friends_and_a_happy_pet_raises_what_people_earn():
    p = make_pet(xp=140, needs={"food": 50, "fun": 75, "clean": 75})
    assert pet.with_bonus(p, 100) == 100
    assert pet.care(p, purse(100), USER, "feed", NOW)[1] == "Friend"
    assert pet.with_bonus(p, 100) == 125

def test_daily_coins_grow_with_a_streak_and_a_missed_day_ends_it():
    p, w, day = make_pet(), purse(), 86400
    assert [economy.claim_daily(p, w, NOW + n * day) for n in range(9)] == [100, 110, 120, 130, 140, 150, 160, 160, 160]
    with pytest.raises(economy.ActionError, match="already"):
        economy.claim_daily(p, w, NOW + 8 * day + 3600)
    assert economy.claim_daily(p, w, NOW + 11 * day) == 100

def test_hats_are_bought_once_and_can_be_switched():
    p, w = make_pet(), purse(450)
    economy.buy(p, w, USER, "party", NOW)
    economy.buy(p, w, USER, "bow", NOW)
    assert p["hat"] == "bow" and w["coins"] == 0
    economy.buy(p, w, USER, "party", NOW)
    assert p["hat"] == "party"
    economy.buy(p, w, USER, "party", NOW)
    assert p["hat"] is None

def test_everything_in_the_shop_can_be_drawn():
    assert set(economy.HATS) == set(pet_art.HATS) and set(economy.SCENES) == set(pet_art.SCENES) == set(pet_art.SHADOWS)
    assert len(pet_adventure.STAGES) == len(pet_art.SIZES) == pet_art.MYTHIC + 1
    assert len(economy.GOODS) <= 25
    assert {key for key, goods in economy.GOODS.items() if goods[2] is None} == set(pet_adventure.REWARDS.values())
    for number, (species, creature) in enumerate(list(pet_creatures.CREATURES.items())[::5]):
        hat = [None, *pet_art.HATS][number % 10]
        picture = pet_art.pet_picture(species, creature.colors[-1], number % 6, pet_art.MOODS[number % 3], hat, list(pet_art.SCENES)[number % 8])
        assert picture.startswith(b"GIF89a") and picture.endswith(b"\x3b")

def test_everybody_hatches_their_own_pet_and_earns_nothing_before(tmp_path):
    async def play(screen, owner, friend):
        await happens(screen.bot, "on_message", make_message(friend, make_channel(), "hello"))
        assert await screen.coins(friend) == 0
        # Commands for the pet say so once, without a second reply about permissions
        asked = screen.person(friend)
        asked.response.send_message.side_effect = lambda *a, **k: asked.response.is_done.configure_mock(return_value=True)
        cog, _ = command(screen.bot, "daily")
        asked.command.name = "daily"
        assert not await cog.interaction_check(asked)
        await screen.bot.tree.on_error(asked, discord.app_commands.CheckFailure())
        assert asked.response.send_message.call_count == 1 and not asked.followup.send.called
        asked.command.name = "shoprole"  # Staff can sell roles without a pet
        assert await cog.interaction_check(asked)

        form = (await screen.use("pet", friend)).response.send_modal.call_args.args[0]
        form.pet_name._value = "**Biscuit** <@1>"
        assert len(form.children) == 1  # Only the name: the pet is a surprise
        await form.on_submit(screen.person(friend))
        first = (await screen.bot.db.async_get_pet(11))["species"]
        assert first in pet_creatures.EGGS and "Biscuit @1" in screen.text() and pet_creatures.CREATURES[first].name in screen.text() and "<@11>'s pet" in screen.text()
        await form.on_submit(screen.person(friend))  # The form was open twice
        await screen.bot.add_to("blocked_words", GUILD, "badword")
        form.pet_name._value = "badword"
        await form.on_submit(screen.person(owner))
        assert screen.bot.pet_owners == {11}
        form.pet_name._value = "Waffle"
        await form.on_submit(screen.person(owner))
        assert "Waffle" in screen.text() and "<@10>'s pet" in screen.text()
        assert (await screen.bot.db.async_get_pet(11))["name"] == "Biscuit @1"
        for member in (owner, friend, make_member(screen.guild, 12)):
            await happens(screen.bot, "on_message", make_message(member, make_channel(), "hello"))
            assert await screen.coins(member) == (economy.CHAT_COINS if member.id != 12 else 0)
    with_pet(tmp_path, play, hatch=False)

def test_friends_can_visit_a_pet_but_not_play_its_den_or_shop(tmp_path):
    async def play(screen, owner, friend):
        await screen.bot.db.async_add_coins([owner.id], 100)
        await screen.press("wash", owner)  # The friend's pet, paid by the visitor
        assert [await screen.coins(m) for m in (owner, friend)] == [90, 0]
        assert "Best visitor: <@10>" in screen.text()
        await screen.press("play", owner)
        assert await screen.coins(owner) == 90  # Only the owner finds coins, so visiting many pets isn't a job
        await screen.press("play", friend)
        assert await screen.coins(friend) > 0
        for action in ("adventure", "shop"):
            assert "someone else's" in (await screen.press(action, owner)).followup.send.call_args.args[0]
        nobody = await screen.use("pet", friend, owner)
        assert "doesn't have a pet" in nobody.response.send_message.call_args.args[0]

        await screen.hatch(owner)
        await screen.use("adventure", friend)
        for action in ("unload", "eggs", "pets", "sell", "bag"):
            assert "someone else's team" in (await screen.press(action, owner)).followup.send.call_args.args[0]
        await screen.set(open=2)
        await screen.press("look", owner)
        assert "someone else's team" in (await screen.go(owner, 2)).followup.send.call_args.args[0]
        # Buttons on cards from older versions
        for button in (pet.PetButton("feed", None), pet.PetButton("den", 11), adventure.OldDenButton(discord.ui.Button(custom_id="serverden:pat"))):
            old = screen.person(friend)
            await button.callback(old)
            assert "older version" in str(old.response.send_message.call_args or old.followup.send.call_args)
    with_pet(tmp_path, play)

def test_chatting_pays_once_a_minute_and_never_for_removed_messages(tmp_path):
    async def play(screen, owner, friend):
        await screen.bot.add_to("blocked_words", GUILD, "badword")
        await happens(screen.bot, "on_message", make_message(friend, make_channel(), "badword"))
        assert await screen.coins(friend) == 0
        for _ in range(3):
            await happens(screen.bot, "on_message", make_message(friend, make_channel(), "hello"))
        assert await screen.coins(friend) == economy.CHAT_COINS
    with_pet(tmp_path, play)

def test_voice_pays_only_people_who_are_together(tmp_path):
    async def play(screen, owner, friend):
        loner, deaf, petless = (make_member(screen.guild, n) for n in (12, 13, 14))
        for member in (owner, loner, deaf):
            await screen.hatch(member)
        for member in (owner, friend, loner, deaf, petless):
            member.voice = Obj(self_deaf=member is deaf, deaf=False)
        screen.guild.voice_channels = [Obj(members=[owner, friend, deaf, petless]), Obj(members=[loner])]
        screen.guild.afk_channel = None
        await screen.bot.get_cog("EconomyCog").earn_from_voice(screen.guild)
        assert [await screen.coins(m) for m in (owner, friend, loner, deaf, petless)] == [economy.VOICE_COINS] * 2 + [0, 0, 0]
    with_pet(tmp_path, play)

def test_raising_a_pet_from_its_card(tmp_path):
    async def play(screen, owner, friend):
        poor = await screen.press("feed", friend)
        assert "costs 15" in poor.followup.send.call_args.args[0]
        await screen.use("daily", friend)
        assert "**100**" in screen.news
        before = screen.picture
        # Many people press at the same time
        await asyncio.gather(*(screen.press("feed", friend) for _ in range(6)))
        saved = await screen.bot.db.async_get_pet(11)
        assert await screen.coins(friend) == 70 and round(saved["needs"]["food"]) == 100
        assert screen.picture is not before and screen.picture.filename == "pet.gif"
        assert "Friends can visit" in screen.text()

        def almost_friends(p, w):
            p["xp"] = 145
        await screen.bot.db.async_visit_pet(friend.id, almost_friends)
        await screen.press("wash", friend)
        assert "friendship grew: **Friend**" in screen.news
    with_pet(tmp_path, play)

def test_only_the_owner_and_the_developer_can_rename_a_pet(tmp_path):
    async def play(screen, owner, friend):
        await screen.hatch(owner)
        await screen.use("pet", make_member(screen.guild, 12), friend, "Stinky")
        assert (await screen.bot.db.async_get_pet(11))["name"] == "Biscuit"
        await screen.use("pet", owner, friend, "Waffle")  # The server's owner, but the name shows in other servers too
        assert (await screen.bot.db.async_get_pet(11))["name"] == "Biscuit"
        screen.bot.dev_id = 12
        await screen.use("pet", make_member(screen.guild, 12), friend, "Waffle")
        assert "Waffle" in screen.text()
        await screen.use("pet", friend, None, "Pancake")
        assert "Pancake" in screen.text() and (await screen.bot.db.async_get_pet(10))["name"] == "Biscuit"
    with_pet(tmp_path, play)

def test_shopping_for_the_pet(tmp_path):
    async def play(screen, owner, friend):
        await screen.bot.db.async_add_coins([friend.id], 1000)
        assert "wearing the party hat" in await screen.buy(friend, "party")
        await screen.hatch(owner)
        assert "need 500 more" in (await screen.offer(owner, "beach")).label
        await screen.buy(owner, "beach")
        assert (await screen.bot.db.async_get_pet(11))["hat"] == "party"
        other = await screen.bot.db.async_get_pet(10)
        assert (other["scene"], other["hat"]) == ("meadow", None)  # No coins, and not the friend's hat
        # The button is pressed twice at the same moment
        await screen.use("shop", friend)
        shop = screen.shop.view
        shop.menu._values = ["bow"]
        await shop.pick(screen.person(friend))
        shop = screen.shop.view
        await asyncio.gather(shop.confirm(screen.person(friend)), shop.confirm(screen.person(friend)))
        assert await screen.coins(friend) == 550 and (await screen.bot.db.async_get_pet(11))["hat"] == "bow"
    with_pet(tmp_path, play)

def test_a_role_from_the_shop_costs_nothing_if_discord_refuses_it(tmp_path):
    async def play(screen, owner, friend):
        role = Role("VIP", 5)
        screen.guild.get_role = {5: role}.get
        await screen.use("shoprole", owner, role, 300)
        await screen.bot.db.async_add_coins([friend.id], 400)
        friend.add_roles.side_effect = discord_error(discord.Forbidden, 403, "Missing Permissions")
        assert "coins back" in await screen.buy(friend, "5")
        assert await screen.coins(friend) == 400
        friend.add_roles.side_effect = None
        assert "You have **VIP** now" in await screen.buy(friend, "5")
        assert await screen.coins(friend) == 100
        # A role that became a staff role is no longer handed out
        role.permissions = discord.Permissions(administrator=True)
        await screen.bot.db.async_add_coins([friend.id], 400)
        assert "isn't for sale" in await screen.buy(friend, "5")
        await screen.use("shoprole", owner, role, 0)
        assert await screen.bot.db.async_get_shop_roles(GUILD) == {}
    with_pet(tmp_path, play)

def test_the_shop_sells_a_limited_number_of_roles(db):
    async def run():
        added = [await db.async_set_shop_role(GUILD, role_id, 5, 10) for role_id in range(1, 12)]
        return added, await db.async_set_shop_role(GUILD, 1, 9, 10), await db.async_get_shop_roles(GUILD)
    added, changed, roles = asyncio.run(run())
    assert added == [True] * 10 + [False] and changed and roles[1] == 9

def test_paying_moves_coins_and_never_more_than_someone_has(tmp_path):
    async def play(screen, owner, friend):
        await screen.bot.db.async_add_coins([friend.id], 100)
        await asyncio.gather(*(screen.use("pay", friend, owner, 60) for _ in range(3)))
        assert (await screen.coins(friend), await screen.coins(owner)) == (40, 60)
        await screen.use("pay", friend, friend, 10)
        assert await screen.coins(friend) == 40
        screen.bot.get_user = {10: owner}.get
        shown = (await screen.use("wallet", friend)).followup.send.call_args.kwargs["embed"]
        assert "**40**" in shown.description and shown.fields[0].value.startswith("🥇 **Sam** · 60\n🥈 Someone · 40")
    with_pet(tmp_path, play)

def test_pets_work_in_dms_and_servers_without_the_bot(tmp_path):
    async def play(screen, owner, friend):
        await screen.bot.db.async_set_shop_role(GUILD, 5, 10, 25)
        await screen.bot.db.async_add_coins([friend.id], 1000)
        user = MagicMock(spec=discord.User, id=11, bot=False, mention="<@11>", display_name="Sam")
        for guild_id in (None, 777):
            screen.guild = None
            make = screen.person

            def person(member, make=make, guild_id=guild_id):
                interaction = make(member)
                interaction.guild_id = guild_id
                return interaction
            screen.person = person
            await screen.use("pet", user)
            await screen.press("feed", user)
            await screen.use("adventure", user)
            await screen.press("unload", user)
            await screen.use("daily", user)
            await screen.use("wallet", user)
            await screen.use("pay", user, owner, 5)
            await screen.use("shop", user)
            assert not screen.shop.view.roles
            assert "party hat" in await screen.buy(user, "party")
            screen.person = make
        assert await screen.coins(owner) == 10
        assert [screen.bot.tree.get_command(name).allowed_installs.user for name in ("pet", "adventure", "shop", "wallet", "daily", "pay", "giftcrate", "boss", "leaderboard", "coinflip", "slots", "shoprole")] == [True] * 11 + [False]
    with_pet(tmp_path, play)

def test_saves_from_several_servers_become_one(tmp_path):
    path = str(tmp_path / "old.db")
    first = make_pet(name="Far", rank=2, xp=50, pets={"stone_saint": [3, 0, 0]}, species="stone_saint", materials={"1": 5}, eggs={}, owned=["meadow", "bow"])
    second = make_pet(name="Near", rank=0, xp=900, pets={"stone_saint": [1, 2, 0], "time_worm": [4, 0, 0]}, materials={"1": 7, "2": 1}, eggs={"1": 2}, owned=["meadow", "crown"])
    second["trip"] = {"world": 2, "bag": 9.5, "egg": 0}
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE pet_saves (guild_id INTEGER, user_id INTEGER, state_json TEXT NOT NULL, PRIMARY KEY (guild_id, user_id))")
    conn.execute("CREATE TABLE purses (guild_id INTEGER, user_id INTEGER, coins INTEGER, daily_at INTEGER, streak INTEGER, PRIMARY KEY (guild_id, user_id))")
    conn.executemany("INSERT INTO pet_saves VALUES (?, ?, ?)", [(1, 11, json.dumps(second)), (2, 11, json.dumps(first)), (1, 12, json.dumps(second))])
    conn.executemany("INSERT INTO purses VALUES (?, ?, ?, ?, ?)", [(1, 11, 30, 500, 1), (2, 11, 12, 400, 3), (1, 13, 8, 0, 0)])
    conn.commit()
    conn.close()

    async def run():
        for _ in range(2):  # The second start changes nothing
            db = DatabaseManager(path)
            await db.init_db()
        mine = await db.async_get_pet(11)
        assert (mine["name"], mine["rank"], mine["owned"]) == ("Far", 2, ["meadow", "bow", "crown"])
        assert mine["pets"] == {"stone_saint": [3, 2, 0], "time_worm": [4, 0, 0]}
        assert mine["materials"] == {"1": 12, "2": 10} and mine["eggs"] == {"1": 2}
        assert await db.async_get_pet(12) == second and db.load_all()["pet_owners"] == {11, 12}
        assert await db.async_get_wallet(11) == {"coins": 42, "daily_at": 500, "streak": 3} and (await db.async_get_wallet(13))["coins"] == 8
    asyncio.run(run())
    conn = sqlite3.connect(path)
    assert conn.execute("SELECT COUNT(*) FROM pet_saves").fetchone() == (3,)  # Still there, to go back
    conn.close()

def test_the_pet_and_its_buttons_survive_a_restart(tmp_path):
    async def run():
        async with running_bot(tmp_path) as bot:
            await bot.hatch_pet(11, make_pet())
        async with running_bot(tmp_path) as bot:
            assert bot.pet_owners == {11}
            for button in ("serverpet:feed:11", "adventure:unload:11", "adventureworld:11", "petboss:hit", "petguild:join:3:11", "serverpet:feed", "serverden:pat", "serverdenmenu:10:11"):
                assert any(pattern.fullmatch(button) for pattern in bot._connection._view_store._dynamic_items)
    asyncio.run(run())


# --- Adventures ---

HAPPY_NEEDS = {need: 100 for need in pet.NEEDS}

def owns(*keys, level=1):
    return {key: [level, 0, pet_creatures.CREATURES[key].colors[0]] for key in keys}

def test_every_group_has_its_pets_and_no_two_look_alike():
    sets = pet_creatures.SETS
    assert {group: sum(len(keys) for (g, _), keys in sets.items() if g == group) for group in pet_creatures.WORLDS} == {"fog": 100, "realm": 100, "arc": 101}
    assert len(sets) == 30 and {len(keys) for keys in sets.values()} == {10, 11} and set(pet_creatures.EGGS) <= set(pet_creatures.CREATURES)
    assert len(pet_adventure.WORLDS) == pet_creatures.TIERS == len(pet_art.BACKDROPS) and len(pet_creatures.CREATURES) == 305
    looks = {}
    for key, creature in pet_creatures.CREATURES.items():
        assert re.fullmatch(r"[a-z_]{2,27}", key)  # So it fits in an emoji's name
        for stage in range(5):
            cells = pet_art.draw_pet(key, creature.colors[0], stage, pet_art.MOODS[stage % 3], None, stage % 2, False).cells
            seen = {spot for spot in cells if 0 <= spot[0] < pet_art.WIDTH and 0 <= spot[1] < pet_art.HEIGHT}
            assert len(seen) > len(cells) * 0.9 and len(seen) > 150, key  # It fits in the picture
        looks[key] = cells
    keys = list(looks)
    for index, one in enumerate(keys):
        for other in keys[index + 1:]:
            if looks[one].keys() == looks[other].keys():  # The same outline needs other colors
                assert sum(looks[one][spot] != looks[other][spot] for spot in looks[one]) > 100, (one, other)

def test_every_detail_of_a_pet_is_drawn(monkeypatch):
    for key, creature in pet_creatures.CREATURES.items():
        full = pet_art.draw_pet(key, creature.colors[0], 3, "happy", None, 0, False).cells
        for part in creature.parts:
            less = creature._replace(parts=tuple(p for p in creature.parts if p != part))
            monkeypatch.setitem(pet_art.CREATURES, key, less)
            assert pet_art.draw_pet(key, creature.colors[0], 3, "happy", None, 0, False).cells != full, (key, part)
        monkeypatch.setitem(pet_art.CREATURES, key, creature)

def test_every_legendary_pet_has_a_power_nobody_else_has():
    legendary = {key for key, creature in pet_creatures.CREATURES.items() if creature.rarity == "legendary"}
    specials = pet_adventure.SPECIALS
    assert set(specials) == legendary and len(legendary) == 61
    assert len({(s.power, s.test) for s in specials.values()}) == len({s.title for s in specials.values()}) == 61
    assert {s.power for s in specials.values()} == set(pet_adventure.POWERS) and {s.test for s in specials.values()} <= set(pet_adventure.TESTS)
    for keys in pet_creatures.SETS.values():
        assert {pet_adventure.POWER_OF[key] for key in keys} == set(pet_adventure.POWERS)
    # The room in the backpack can't depend on how full it is
    assert not any(s.power == "bag" and s.test in ("fresh", "heavy") for s in specials.values())

@pytest.mark.parametrize("test, yes, no", [
    ("gloomy", {"needs": {"food": 50, "fun": 50, "clean": 50}}, {}), ("home", {"world": 2}, {"world": 1}), ("deep", {"world": 8}, {"world": 7}),
    ("shallow", {"world": 3}, {"world": 4}), ("fresh", {"full": 0.1}, {"full": 0.5}), ("heavy", {"full": 0.6}, {"full": 0.4}),
    ("fog", {"team": ["seer_hound"]}, {"team": ["bone_rat"]}), ("realm", {"team": ["bone_rat"]}, {"team": ["shrine_cat"]}), ("arc", {"team": ["shrine_cat"]}, {}),
    ("mixed", {"team": ["bone_rat", "shrine_cat"]}, {"team": ["bone_rat"]}), ("pure", {"team": ["seer_hound"]}, {"team": ["bone_rat"]}),
    ("commons", {"team": ["bone_rat", "seer_hound"]}, {"team": ["bone_rat"]}), ("legends", {"team": ["glass_moth"]}, {"team": ["bone_rat"]}),
    ("only", {"team": ["bone_rat"]}, {"team": ["glass_moth"]}), ("solo", {}, {"team": ["bone_rat"]}), ("weekend", {"at": 1_800_100_000}, {"at": 1_800_400_000}),
    ("dressed", {"hat": "bow"}, {}), ("trained", {"level": 30}, {"level": 29}), ("starred", {"stars": 3}, {"stars": 2}), ("lead", {}, {"main": "bone_rat"}),
    ("follow", {"main": "bone_rat"}, {}), ("collector", {"many": True}, {}), ("happy", {}, {"needs": {"food": 0, "fun": 0, "clean": 0}}), ("away", {"world": 1}, {"world": 2})
])
def test_special_powers_work_only_under_their_condition(test, yes, no):
    me = next(key for key in pet_creatures.SETS["fog", 2] if pet_creatures.CREATURES[key].rarity == "legendary")

    def holds(world=5, full=0.5, team=(), main=me, level=1, stars=0, many=False, **changes):
        p = make_pet(needs=dict(HAPPY_NEEDS), species=main, team=[key for key in (*team, *([me] if main != me else []))])
        p["pets"] = owns(me, *team, main, *(list(pet_creatures.CREATURES)[:100] if many else ()))
        p["pets"][me][:2] = level, stars
        p["trip"]["world"] = world
        p.update(changes)
        return pet_adventure.TESTS[test][1](p, me, pet_adventure.whole_team(p), full)
    assert holds(**yes) and not holds(**no)

def test_a_team_collects_until_the_backpack_is_full_even_while_everyone_is_away():
    p = make_pet(needs=dict(HAPPY_NEEDS))
    pet.catch_up(p, NOW + 3600)
    hour = p["trip"]["bag"]
    assert hour == pytest.approx(pet_adventure.RATE * pet_adventure.MOOD_SPEED["happy"])
    often, once = copy.deepcopy(p), copy.deepcopy(p)
    for quarter in range(5, 40):
        pet.catch_up(often, NOW + quarter * 900)
    pet.catch_up(once, NOW + 39 * 900)
    assert often["trip"]["bag"] == pytest.approx(once["trip"]["bag"]) and often["eggs"] == once["eggs"]
    pet.catch_up(p, NOW + 365 * 86400)
    assert p["trip"]["bag"] == pet_adventure.capacity(p) and p["at"] == NOW + 365 * 86400 and pet.mood(p) == "sad"
    assert sum(p["eggs"].values()) <= 3  # A full backpack also ends the search for eggs
    assert pet_adventure.seconds_left(p) == 0

def test_powers_add_up_and_a_cheerleader_makes_them_stronger():
    of = lambda power: next(key for key in pet_creatures.SETS["fog", 1] if pet_adventure.POWER_OF[key] == power)
    p = make_pet(species=of("loot"), needs=dict(HAPPY_NEEDS), pets=owns(*pet_creatures.SETS["fog", 1]))
    p["trip"]["bag"] = 100
    alone = pet_adventure.bonuses(p)["loot"]
    p["team"] = [of("cheer")]
    assert pet_adventure.bonuses(p)["loot"] > alone > 0
    assert pet_adventure.unload(p)[0] == int(100 * (1 + pet_adventure.bonuses(p)["loot"])) == p["materials"]["1"] and p["trip"]["bag"] == 0

def test_eggs_bring_someone_new_after_bad_luck_and_repeats_give_stars(monkeypatch):
    monkeypatch.setattr(pet_adventure.random, "choices", lambda pool, weights: [pool[0]])  # The worst luck there is
    p, count = make_pet(eggs={"1": 200}), 0
    first = pet_creatures.SETS["fog", 1][0]
    assert [pet_adventure.hatch(p, 1)[1] for _ in range(3)] == ["new", "copy", "copy"] and p["pets"][first][:2] == [1, 0] and p["copies"] == {first: 2}
    while not all(pet_adventure.full_set(p, group, 1) for group in pet_creatures.WORLDS):
        pet_adventure.hatch(p, 1)
        count += 1
    assert count <= 30 * (pet_adventure.LUCKY_EGG + 1) and p["copies"][first] > pet_adventure.MAX_STARS
    assert pet_adventure.fuse_all(p) >= pet_adventure.MAX_STARS and p["pets"][first][1] == pet_adventure.MAX_STARS
    with pytest.raises(pet_adventure.ActionError, match="all 5"):
        pet_adventure.fuse(p, first)
    left = p["copies"][first]
    assert pet_adventure.release(p, first) == left * pet_adventure.SPARE == p["materials"]["1"] and first not in p["copies"]
    with pytest.raises(pet_adventure.ActionError):
        pet_adventure.hatch(p, 2)

def test_levels_cost_materials_from_the_pets_home_world():
    p = make_pet(pets=owns("alley_cat", "bone_rat", "dusk_raven"), materials={"1": 100})
    before = pet_adventure.fight(p, "bone_rat")
    assert pet_adventure.level_up(p, "bone_rat") == 2 and p["materials"]["1"] == 95 and pet_adventure.fight(p, "bone_rat") > before
    with pytest.raises(pet_adventure.ActionError, match="Mushroom Hollow"):
        pet_adventure.level_up(p, "dusk_raven")
    p["materials"], p["pets"]["bone_rat"][0] = {"1": 10 ** 9}, 98
    with pytest.raises(pet_adventure.ActionError, match="highest"):
        pet_adventure.level_up(p, "bone_rat", 5)

def test_pets_grow_up_with_their_levels_and_stay_that_way_after_starting_over():
    p = make_pet(needs=dict(HAPPY_NEEDS), pets=owns("alley_cat"), materials={"1": 10 ** 9})
    looks, before = [], (0, 0)
    for name, level in pet_adventure.STAGES:
        while p["pets"]["alley_cat"][0] < level:
            pet_adventure.level_up(p, "alley_cat")
        grown = pet_adventure.stage(p, "alley_cat")
        now = pet_adventure.fight(p, "alley_cat"), pet_adventure.power_amount(p, "alley_cat")
        assert pet_adventure.STAGES[grown][0] == name and now[0] > before[0] and now[1] > before[1]
        looks.append(pet_art.pet_picture("alley_cat", "sky", grown, "happy", None, "meadow"))
        before = now
    assert len(set(looks)) == len(pet_adventure.STAGES) and level == pet_adventure.MAX_LEVEL
    p["pets"]["alley_cat"][0] = 45
    assert "It grew up! Alley Cat is an Adult now" in adventure.PetsView.level(Obj(picked="alley_cat"), p, 5)
    assert "grew up" not in adventure.PetsView.level(Obj(picked="alley_cat"), p, 5)
    p["pets"]["alley_cat"][0] = 100
    p["pets"] |= owns(*list(pet_creatures.CREATURES)[:pet_adventure.ADVANCES[0][1]]) | {"alley_cat": p["pets"]["alley_cat"]}
    pet_adventure.advance(p)
    assert p["pets"]["alley_cat"][0] == 1 and pet_adventure.stage(p, "alley_cat") == 5 and list(p["grown"]) == ["alley_cat"]

def test_pets_from_before_there_were_100_levels_get_theirs_once():
    p = make_pet(pets=owns("alley_cat", "bone_rat") | {"time_worm": [15, 2, "bone"], "the_fool": [50, 0, "grape"]})
    del p["scale"], p["grown"]
    for _ in range(2):
        pet.catch_up(p, NOW + 60)
        assert [level for level, *_ in p["pets"].values()] == [1, 1, 43, 100] and p["pets"]["time_worm"][1] == 2

def test_teams_have_a_size_and_the_main_pet_always_goes_along():
    p = make_pet(pets=owns("alley_cat", "bone_rat", "dusk_raven", "seer_hound"))
    pet_adventure.join(p, "bone_rat")
    pet_adventure.join(p, "dusk_raven")
    with pytest.raises(pet_adventure.ActionError, match="full"):
        pet_adventure.join(p, "seer_hound")
    pet_adventure.lead(p, "bone_rat")
    assert pet_adventure.whole_team(p) == ["bone_rat", "alley_cat", "dusk_raven"]
    for key in ("bone_rat", "the_fool"):
        with pytest.raises(pet_adventure.ActionError):
            pet_adventure.join(p, key)
    p["rank"] = 2
    pet_adventure.join(p, "seer_hound")
    assert len(p["team"]) == 3

def test_starting_over_keeps_the_pets_and_makes_everything_faster():
    needed, count = pet_adventure.ADVANCES[0]
    p = make_pet(pets=owns(*list(pet_creatures.CREATURES)[:count - 1], level=75), bag_level=3, open=4, materials={"1": 5}, needs=dict(HAPPY_NEEDS))
    pet_adventure.strongest_team(p)
    assert pet_adventure.strength(p) >= needed
    with pytest.raises(pet_adventure.ActionError, match="different pets"):
        pet_adventure.advance(p)
    p["pets"] |= owns("the_fool")
    p["pets"]["alley_cat"][1] = 4
    with pytest.raises(pet_adventure.ActionError, match="happy"):
        pet_adventure.advance(p | {"needs": {need: 50 for need in pet.NEEDS}})
    slow, team = pet_adventure.rate(p | {"trip": {"world": 1, "bag": 0, "egg": 0}}), p["team"]
    pet_adventure.advance(p)
    assert (p["rank"], p["bag_level"], p["open"], p["materials"], p["trip"]["world"]) == (1, 0, 1, {}, 1)
    assert len(p["pets"]) == count and {level for level, _, _ in p["pets"].values()} == {1} and p["pets"]["alley_cat"][1] == 4 and p["team"] == team
    assert pet.with_bonus(p, 100) == 131
    assert len(pet_adventure.ADVANCES) == len(pet_adventure.RANKS) - 1
    for old, new in zip(pet_adventure.ADVANCES, pet_adventure.ADVANCES[1:]):
        assert old[0] < new[0] and old[1] < new[1] <= 300
    with pytest.raises(pet_adventure.ActionError, match="highest"):
        pet_adventure.advance(p | {"rank": 10})

def test_going_on_adventures_from_the_card(tmp_path, monkeypatch):
    async def play(screen, owner, friend):
        monkeypatch.setattr(pet_adventure.random, "choices", lambda pool, weights: [pool[0]])
        await screen.press("adventure", friend)
        assert "Lantern Harbor" in screen.text() and screen.picture.filename == "team.gif"
        await screen.set(trip={"world": 1, "bag": 200, "egg": 0}, eggs={"1": 2})
        await screen.press("look", owner)  # Everybody may look
        assert "Hatch (2)" in screen.text()
        # Two clicks at the same moment unload once
        await asyncio.gather(*(screen.press("unload", friend) for _ in range(2)))
        assert (await screen.state())["materials"]["1"] in (200, 220)
        hatched = (await screen.press("eggs", friend)).followup.send.call_args.args[0]
        assert "Seer Hound" in hatched and "New!" in hatched and "Fuse it for a star" in hatched and await screen.coins(friend) == pet_adventure.FIND_COINS
        assert "No eggs" in (await screen.press("eggs", friend)).followup.send.call_args.args[0]
        assert "costs 40" in (await screen.press("bag", friend)).followup.send.call_args.args[0]
        await screen.bot.db.async_add_coins([friend.id], 40)
        assert "holds" in (await screen.press("bag", friend)).followup.send.call_args.args[0]

        await screen.press("pets", friend)
        assert "Alley Cat" in screen.shop.embed.description
        await screen.choose(friend, "places", "pick_place", "1")
        assert screen.shop.embed.description.count("Not found yet") == 9
        await screen.choose(friend, "pets", "pick_pet", "seer_hound")
        assert "is level 2" in await screen.click(friend, "+1 level")
        assert "goes along" in await screen.click(friend, "Join the team")
        assert "stays home" in await screen.click(friend, "Send home")
        assert "your main pet now" in await screen.click(friend, "Make main pet")
        await screen.choose(friend, "groups", "pick_group", "arc")
        assert screen.shop.embed.description.count("Not found yet") == 10
        await screen.choose(friend, "places", "pick_place", "0")
        await screen.click(friend, "Pick my strongest")
        saved = await screen.state()
        assert saved["species"] == "seer_hound" and saved["team"] == ["alley_cat"]

        await screen.set(materials={"1": 500, "2": 100})
        await screen.press("sell", friend)
        coins = await screen.coins(friend)
        await screen.choose(friend, "menu", "pick", "1", "2")
        assert "Sold for **" in await screen.click(friend, "Sell for")
        assert await screen.coins(friend) >= coins + 65 and not (await screen.state())["materials"]
    with_pet(tmp_path, play)

def test_a_strong_team_opens_worlds_and_ranks_up_once(tmp_path):
    async def play(screen, owner, friend):
        everyone = [key for keys in pet_creatures.SETS.values() for key in keys]
        await screen.set(pets=owns("alley_cat", *everyone[:20], level=75), needs=dict(HAPPY_NEEDS), trip={"world": 1, "bag": 50, "egg": 0})
        await screen.use("adventure", friend)
        await screen.press("pets", friend)
        assert "is open now" in await screen.click(friend, "Pick my strongest")
        await screen.press("look", friend)
        assert "on its way to **Mushroom Hollow**" in (await screen.go(friend, 2)).followup.send.call_args.args[0]
        assert (await screen.state())["materials"]["1"] >= 50
        assert "isn't open yet" in (await screen.go(friend, 10)).followup.send.call_args.args[0]
        asked = await screen.press("advance", friend)
        view = asked.response.send_message.call_args.kwargs["view"]
        await asyncio.gather(*(view.children[0].callback(screen.person(friend)) for _ in range(2)))
        saved = await screen.state()
        assert saved["rank"] == 1 and len(saved["pets"]) == 21 and await screen.coins(friend) == 200
        assert "reached Sequence 9" in screen.news
        assert "wearing the" in await screen.buy(friend, "tophat")  # The reward costs nothing
        assert "Earned at" in (await screen.offer(friend, "throne")).label
        assert "older version" not in str(screen.public)
    with_pet(tmp_path, play)

def test_legendary_pets_and_full_sets_are_announced(tmp_path, monkeypatch):
    async def play(screen, owner, friend):
        monkeypatch.setattr(pet_adventure.random, "choices", lambda pool, weights: [pool[0]])
        ten = pet_creatures.SETS["arc", 1]
        missing = [key for group in ("fog", "realm") for key in pet_creatures.SETS[group, 1]]
        await screen.set(pets=owns("alley_cat", *missing, *ten[:-1]), eggs={"1": 1}, dry={"1": 9})
        await screen.use("adventure", friend)
        await screen.press("eggs", friend)
        assert "legendary pet" in screen.news and "Straw Hat Monkey" in screen.news and "every pet of **The Endless Arc**" in screen.news
        assert await screen.coins(friend) == pet_adventure.FIND_COINS + pet_adventure.SET_COINS
    with_pet(tmp_path, play)

def test_the_fullest_adventure_fits_on_its_screens(monkeypatch):
    monkeypatch.setattr(adventure, "creature_emojis", {key: discord.PartialEmoji(name=f"den1_{key}", id=10 ** 18) for key in pet_creatures.CREATURES})
    monkeypatch.setattr(polls, "bar_emojis", {name[:-4]: f"<:{name[:-4]}:{10 ** 18}>" for name in os.listdir(polls.BAR_FOLDER)})
    everyone = [key for keys in pet_creatures.SETS.values() for key in keys]
    full = make_pet(name="W" * 24, rank=9, open=10, bag_level=20, pets=owns("alley_cat", *everyone, level=99), needs=dict(HAPPY_NEEDS), materials={str(n): 10 ** 6 for n in range(1, 11)},
                    eggs={str(n): 99 for n in range(1, 11)}, species="lord_of_shadows", team=["nine_tailed_kitsune", "blindfold_snow_leopard", "thunderclap_squirrel", "attendant_of_mysteries"])
    for entry in full["pets"].values():
        entry[1] = 5
    pet.catch_up(full, NOW)
    full |= {"crates": {"crate": 999, "golden": 99}, "boosters": dict.fromkeys(pet_rewards.BOOSTERS, 9), "boosts": dict.fromkeys(pet_adventure.BOOSTS, NOW + 9)}
    view = adventure.build_card(full, 10 ** 18, private=True)
    assert view.content_length() <= 4000 and view.total_children_count <= 40
    assert any(getattr(b, "action", None) == "advance" for b in view.walk_children())

    async def screens():
        for world, group, picked in ((0, "fog", None), (10, "arc", None), (4, "arc", "blindfold_snow_leopard"), (0, "fog", "lord_of_shadows")):
            shown = await adventure.PetsView(None, full, world, group, picked).message("note " * 40)
            assert len(shown["embed"]) <= 4096
            for item in shown["view"].children:
                if isinstance(item, discord.ui.Select):
                    assert 1 <= len(item.options) <= 25 and all(len(o.description or "") <= 100 for o in item.options)
                else:
                    assert len(item.label) <= 80
        assert len(adventure.SellView(None, full, [1, 10]).children) == 2
        assert len(crates.CratesView(None, full).children) == 5 and len(crates.quests_embed(full).fields) == 2
    asyncio.run(screens())

# --- Exploring, boosts, crates and quests ---

def test_a_boost_speeds_up_only_the_time_it_lasts():
    slow, fast = make_pet(needs=dict(HAPPY_NEEDS)), make_pet(needs=dict(HAPPY_NEEDS))
    for p in (slow, fast):
        pet.catch_up(p, NOW)
    pet_rewards.rally(fast, NOW)
    pet_rewards.give(fast, "speed")
    assert pet_rewards.use_booster(fast, "speed", NOW - 1800) == NOW + 1800
    left = pet_adventure.seconds_left(fast)
    pet.catch_up(slow, NOW + 7200)
    pet.catch_up(fast, NOW + 7200)
    hour = slow["trip"]["bag"] / 2
    assert fast["trip"]["bag"] == pytest.approx(hour * (3 / 2 + 1.5 / 2 + 1))
    empty = pet_adventure.capacity(slow) / hour * 3600
    assert left == pytest.approx(empty - (2 + 0.5) * 1800, rel=0.01)
    with pytest.raises(pet.ActionError, match="rest"):
        pet_rewards.rally(fast, NOW + 7200)
    with pytest.raises(pet.ActionError, match="don't have"):
        pet_rewards.use_booster(fast, "speed", NOW)
    fast["trip"]["bag"], fast["boosts"]["loot"] = 100, NOW + 9999
    slow["trip"]["bag"] = 100
    assert pet_adventure.unload(fast)[0] == 2 * pet_adventure.unload(slow)[0]

def test_quests_stay_the_same_all_day_and_pay_once():
    p, w = make_pet(needs=dict(HAPPY_NEEDS)), purse()
    pet.catch_up(p, NOW)
    first = copy.deepcopy(p["quests"])
    p["quests"] = {}
    pet.catch_up(p, NOW)
    assert p["quests"] == first and len({kind for kind, *_ in first["daily"]}) == 3
    for kind, goal, *_ in first["daily"]:
        assert pet_rewards.settle(p, w) == ""
        pet_adventure.count(p, kind, goal)
        assert "Quest done" in pet_rewards.settle(p, w)
    assert w["coins"] % 40 == 0 and w["coins"] >= 120 and p["crates"]["crate"] == 1
    p["quests"]["weekly"][2:] = [10 ** 6, False]
    assert "Golden crate" in pet_rewards.settle(p, w) and p["crates"]["golden"] == 1 and pet_rewards.settle(p, w) == ""
    pet.catch_up(p, NOW + 86400)
    assert p["quests"]["day"] != first["day"] and not any(done for _, _, done, _ in p["quests"]["daily"])
    # Every quest can be counted
    source = "".join(open(os.path.join("cogs", name), encoding="utf-8").read() for name in ("pet.py", "pet_adventure.py", "pet_rewards.py"))
    assert all(re.search(rf'count\(\w+, "{kind}"', source) for kind in pet_rewards.QUESTS)

def test_everything_that_can_happen_while_exploring_works():
    for event, (_, story, choices) in pet_rewards.EVENTS.items():
        assert len(choices) == 2 and all(len(label) <= 70 for label, _ in choices)
        for index, (_, endings) in enumerate(choices):
            for ending in endings:
                p, w = make_pet(needs={"food": 10, "fun": 10, "clean": 10}), purse(60)
                pet.catch_up(p, NOW)
                p["event"] = event
                before = json.dumps([p, w])
                with pytest.MonkeyPatch.context() as patch:
                    patch.setattr(pet_rewards.random, "choices", lambda options, weights, ending=ending: [ending])
                    text = pet_rewards.choose(p, w, event, index)
                assert "{" not in text and p["event"] is None
                assert ending[1] == "nothing" or json.dumps([p | {"event": event}, w]) != before
                with pytest.raises(pet.ActionError, match="already over"):
                    pet_rewards.choose(p, w, event, index)
    p, w = make_pet(), purse(59)
    pet.catch_up(p, NOW)
    p["event"] = "merchant"
    with pytest.raises(pet.ActionError, match="costs 60"):
        pet_rewards.choose(p, w, "merchant", 0)
    assert p["event"] == "merchant" and w["coins"] == 59

def test_crates_hold_what_they_promise():
    random.seed(1)
    for kind in pet_rewards.CRATES:
        p, w = make_pet(needs=dict(HAPPY_NEEDS), open=2), purse()
        pet.catch_up(p, NOW)
        pet_rewards.give(p, kind, 200)
        for _ in range(200):
            pet_rewards.open_crate(p, w, kind)
        _, _, coins, hours, eggs, chance = pet_rewards.CRATES[kind]
        assert w["coins"] / 200 == pytest.approx(sum(coins) / 2, rel=0.1) and p["materials"]["1"] == 200 * round(hours * pet_adventure.rate(p))
        assert p["eggs"]["2"] / 200 == pytest.approx(sum(eggs), abs=0.15) and sum(p["boosters"].values()) / 200 == pytest.approx(chance, abs=0.12)
        with pytest.raises(pet.ActionError, match="don't have"):
            pet_rewards.open_crate(p, w, kind)

def test_exploring_from_the_card(tmp_path, monkeypatch):
    async def play(screen, owner, friend):
        await screen.use("adventure", friend)
        monkeypatch.setattr(pet_rewards, "EVENT_CHANCE", 0)
        # Two clicks at the same moment explore once
        told = [str(i.followup.send.call_args) for i in await asyncio.gather(*(screen.press("explore", friend) for _ in range(2)))]
        assert sum("+" in text for text in told) == 1 and sum("catching its breath" in text for text in told) == 1
        assert "someone else's team" in (await screen.press("explore", owner)).followup.send.call_args.args[0]
        monkeypatch.setattr(pet_rewards, "EVENT_CHANCE", 1)
        await screen.set(explored=0)
        for _ in range(2):  # It waits for an answer
            event = (await screen.press("explore", friend)).followup.send.call_args.kwargs
            assert "What do you do?" in event["content"] and len(event["view"].children) == 2
        await event["view"].children[1].callback(screen.person(friend))
        assert (await screen.state())["event"] is None
        again = screen.person(friend)
        await event["view"].children[1].callback(again)
        assert "already over" in again.followup.send.call_args.args[0]

        assert "50% faster" in (await screen.press("boost", friend)).followup.send.call_args.args[0]
        assert "Team boost" in screen.text()
        assert "rest first" in (await screen.press("boost", friend)).followup.send.call_args.args[0]
        shown = (await screen.press("quests", friend)).edit_original_response.call_args.kwargs["embed"]
        assert [field.name for field in shown.fields] == ["Today", "This week"]
    with_pet(tmp_path, play)

def test_crates_from_the_shop_and_opening_them(tmp_path):
    async def play(screen, owner, friend):
        await screen.bot.db.async_add_coins([friend.id], 1000)
        assert "bought a crate" in await screen.buy(friend, "crate")
        assert "one crate a day" in await screen.buy(friend, "crate")
        assert await screen.coins(friend) == 750
        await screen.use("adventure", friend)
        await screen.set(boosters={"luck": 1})
        assert "Crates (1)" in screen.text()
        await screen.press("crates", friend)
        assert "🪙" in await screen.click(friend, "Open crate (1)") and await screen.coins(friend) >= 810
        assert "works until" in await screen.click(friend, "Use luck booster")
        await screen.press("look", friend)
        assert "2x luck" in screen.text()
    with_pet(tmp_path, play)

def test_only_the_developer_gives_out_free_crates(tmp_path):
    async def play(screen, owner, friend):
        give = screen.bot.tree.get_command("givecrate")
        screen.bot.dev_id = 12
        for user, allowed in ((owner, False), (make_member(screen.guild, 12), True)):
            try:
                assert all([await discord.utils.maybe_coroutine(check, screen.person(user)) for check in give.checks]) == allowed
            except discord.app_commands.CheckFailure:
                assert not allowed
        await screen.hatch(owner)
        await screen.bot.db.async_visit_pet(owner.id, lambda state, wallet: [state.pop(key, None) for key in ("crates", "boosters")])  # From an older version
        await screen.use("givecrate", friend, "golden", owner, False, 2)
        assert "got 2 🎁 **Golden crate**" in screen.public[-1]
        await screen.use("givecrate", friend, "speed", None, False, 1)
        await screen.use("givecrate", friend, "speed", owner, True, 1)
        asked = await screen.use("givecrate", friend, "speed", None, True, 1)
        view = asked.response.send_message.call_args.kwargs["view"]
        await asyncio.gather(*(view.children[0].callback(screen.person(friend)) for _ in range(2)))
        states = [await screen.bot.db.async_get_pet(member.id) for member in (owner, friend)]
        assert [state["boosters"] for state in states] == [{"speed": 1}] * 2 and states[0]["crates"] == {"golden": 2}
    with_pet(tmp_path, play)

def test_first_pets_are_random_and_come_from_the_first_world():
    first = {pet.new_pet("Biscuit", NOW)["species"] for _ in range(2000)}
    assert first == set(pet_creatures.EGGS) and len(first) == 34 and {pet_adventure.home(key) for key in first} == {1}

def test_only_the_developer_can_change_pets(tmp_path):
    async def play(screen, owner, friend):
        screen.bot.dev_id = 12
        dev = make_member(screen.guild, 12)
        group = screen.bot.tree.get_command("petadmin")
        assert {sub.name for sub in group.commands} == {"give", "edit", "take", "coins", "reset"}
        for sub in group.commands:
            assert await discord.utils.maybe_coroutine(sub.checks[0], screen.person(dev))
            with pytest.raises(discord.app_commands.CheckFailure):  # Not even the server's owner
                await discord.utils.maybe_coroutine(sub.checks[0], screen.person(owner))
        cog = screen.bot.get_cog("PetAdminCog")
        asked = screen.person(owner)
        asked.namespace = Obj(member=friend, pet=None)
        assert await cog.their_pets(asked, "") == [] == await cog.its_colors(asked, "")
        asked.user = dev
        assert [choice.value for choice in await cog.their_pets(asked, "")] == ["alley_cat"] and await cog.its_colors(asked, "")
        assert [choice.value for choice in await cog.every_pet(asked, "oni")] == ["oni_tiger"] and len(await cog.every_pet(asked, "")) == 25
    with_pet(tmp_path, play)

def test_giving_editing_and_taking_pets(tmp_path):
    async def play(screen, owner, friend):
        cog, dev = screen.bot.get_cog("PetAdminCog"), make_member(screen.guild, 12)
        friend.bot = owner.bot = False

        async def use(action, *options, **more):
            interaction = screen.person(dev)
            await getattr(cog, action).callback(cog, interaction, *options, **more)
            return interaction
        await use("give", friend, "Oni Tiger", 50, 2)
        assert "got **Oni Tiger** (level 50 Adult, ⭐⭐)" in screen.public[-1]
        for wrong in (("give", friend, "oni_tiger"), ("give", friend, "Pikachu"), ("give", friend, "the_fool", 1, 0, "neon"), ("edit", friend), ("edit", friend, "the_fool", 5), ("take", friend, "the_fool"), ("edit", owner, None, 5), ("coins", owner, 5)):
            with pytest.raises(pet.ActionError):
                await use(*wrong)
        # Someone without a pet gets it as the first one
        await use("give", owner, "the_fool", 100)
        first = await screen.bot.db.async_get_pet(10)
        assert first["species"] == "the_fool" and list(first["pets"]) == ["the_fool"] and first["pets"]["the_fool"][0] == 100 and 10 in screen.bot.pet_owners

        await use("edit", friend, "oni_tiger", 10, 5, main=True, name="Kuro", hat="crown", scene="night")
        state = await screen.state()
        assert (state["species"], state["name"], state["hat"], state["scene"]) == ("oni_tiger", "Kuro", "crown", "night")
        assert state["pets"]["oni_tiger"][:2] == [10, 5] and pet_adventure.stage(state, "oni_tiger") == 1 and {"crown", "night"} <= set(state["owned"])
        await use("edit", friend, hat="nothing", stars=0)
        state = await screen.state()
        assert state["hat"] is None and state["pets"]["oni_tiger"][:2] == [10, 0]
        await screen.use("pet", friend)
        assert "Oni Tiger" in screen.text()

        await use("take", friend, "oni_tiger")
        state = await screen.state()
        assert state["species"] == "alley_cat" and list(state["pets"]) == ["alley_cat"] and state["team"] == []
        with pytest.raises(pet.ActionError, match="only pet"):
            await use("take", friend, "alley_cat")

        await use("coins", friend, 500)
        await use("coins", friend, -9000)
        assert await screen.coins(friend) == 0
        await use("coins", friend, 70)
        view = (await use("reset", friend)).response.send_message.call_args.kwargs["view"]
        assert 11 in screen.bot.pet_owners  # Not before the button
        await asyncio.gather(*(view.children[0].callback(screen.person(dev)) for _ in range(2)))
        assert 11 not in screen.bot.pet_owners and await screen.state() is None and await screen.coins(friend) == 70
        assert (await screen.use("pet", friend)).response.send_modal.called
    with_pet(tmp_path, play)

def test_gifts_cost_the_giver_and_have_a_limit(tmp_path):
    async def play(screen, owner, friend):
        third, petless = make_member(screen.guild, 12), make_member(screen.guild, 13)
        await screen.hatch(third)
        await screen.bot.db.async_add_coins([owner.id], 1600)
        crates_of = lambda member: screen.bot.db.async_get_pet(member.id)
        await screen.use("giftcrate", owner, friend, False, 2)
        assert await screen.coins(owner) == 1100 and (await crates_of(friend))["crates"] == {"crate": 2}
        assert "room for 1 more" in (await screen.use("giftcrate", owner, friend, False, 2)).followup.send.call_args.args[0]
        assert "costs 250" in (await screen.use("giftcrate", third, friend, False, 1)).followup.send.call_args.args[0]
        for who in (owner, petless):
            await screen.use("giftcrate", owner, who, False, 1)
        assert await screen.coins(owner) == 1100

        for left in (600, 350, 100, 100):  # The friend has room for one, and then only the third person gets any
            view = (await screen.use("giftcrate", owner, None, True, 1)).response.send_message.call_args.kwargs["view"]
            await asyncio.gather(*(view.children[0].callback(screen.person(owner)) for _ in range(2)))
            assert await screen.coins(owner) == left
        assert (await crates_of(friend))["crates"] == {"crate": 3} == (await crates_of(third))["crates"]
    with_pet(tmp_path, play)

# --- Guilds, the weekend boss, leaderboards and luck ---

FRIDAY = int(time.mktime((2027, 1, 1, 18, 0, 0, 0, 0, -1)))

def test_a_boss_comes_every_friday_evening_and_stays_until_sunday_evening():
    end = int(time.mktime((2027, 1, 3, 20, 0, 0, 0, 0, -1)))
    for now in (FRIDAY - 3 * 86400, FRIDAY - 1, FRIDAY, FRIDAY + 86400, end - 1):
        assert pet_boss.weekend(now) == ("2027-01-01", FRIDAY, end)
    for now in (end, end + 3600, end + 86400):
        assert pet_boss.weekend(now)[:2] == ("2027-01-08", FRIDAY + 7 * 86400)
    names = {pet_boss.pick_boss(f"2027-{month:02}-01") for month in range(1, 13)}
    assert len(names) > 6 and {pet_creatures.CREATURES[name].rarity for name in names} == {"legendary"}

def test_a_strong_team_helps_more_but_does_not_win_alone():
    weak, strong = make_pet(), make_pet(pets=owns("alley_cat", level=100), rank=9)
    assert 2 < pet_boss.power(strong) / pet_boss.power(weak) < 5
    gone = make_pet(at=NOW - 30 * 86400)
    assert pet_boss.health([weak, weak, gone], NOW) == round(16 * pet_boss.power(weak)) and pet_boss.health([], NOW) == 800
    hits = {1: [500, 1, 0, 7], 2: [100, 1, 0, 8], 3: [100, 1, 0, 8], 4: [900, 1, 0, None]}
    assert pet_boss.by_guild(hits) == [(8, 200)]  # Somebody alone in a guild can't win for it

def fight(tmp_path, monkeypatch, play):
    """play(screen, owner, friend, clock) with a boss whose time has come. clock.now can be moved."""
    async def run(screen, owner, friend):
        clock = Obj(now=FRIDAY + 60)
        monkeypatch.setattr(time, "time", lambda: clock.now)
        await screen.bot.db.async_visit_pets(None, lambda states, wallet: [state.update(at=clock.now) for state in states.values()])
        screen.bot.get_user = {member.id: member for member in screen.guild.members_here}.get
        await play(screen, owner, friend, clock, screen.bot.get_cog("BossCog"))
    with_pet(tmp_path, run)

async def attack(screen, member):
    interaction = screen.person(member)
    interaction.response.is_done.return_value = True
    button = next(b for b in screen.card.walk_children() if getattr(b, "action", None) == "hit")
    await button.callback(interaction)
    return interaction.followup.send.call_args.args[0]

def test_beating_the_boss_together(tmp_path, monkeypatch):
    async def play(screen, owner, friend, clock, cog):
        third = make_member(screen.guild, 12)
        await screen.hatch(owner)
        await screen.hatch(third)
        await screen.bot.db.async_visit_pets(None, lambda states, wallet: [state.update(at=clock.now) for state in states.values()])
        channel = make_channel()
        screen.guild.get_channel = {CHANNEL: channel}.get
        await screen.bot.set_value("boss_channels", GUILD, CHANNEL)
        clock.now = FRIDAY - 60
        await cog.check(clock.now)
        assert "next boss comes" in (await screen.use("boss", friend)).followup.send.call_args.args[0]
        clock.now = FRIDAY + 60
        for _ in range(2):
            await cog.check(clock.now)
        assert channel.send.await_count == 2 and "new boss" in channel.send.call_args_list[0].args[0]

        db = screen.bot.db
        await db.async_add_coins([owner.id], 200)
        assert await db.async_create_pet_guild("Night Owls", owner.id, 200, 1) == ""
        await db.async_invite_to_pet_guild(1, friend.id, clock.now)
        assert await db.async_join_pet_guild(1, friend.id, 5, clock.now, 60) == ""
        await screen.use("boss", third)
        assert "Nightmare" in screen.text() and screen.picture.filename == "boss.gif"
        told = await asyncio.gather(*(attack(screen, third) for _ in range(2)))
        assert sum("hit for" in text for text in told) == 1 and sum("resting" in text for text in told) == 1
        petless = make_member(screen.guild, 13)
        assert "don't have a pet" in await attack(screen, petless)
        for _ in range(40):
            for member in (owner, friend):
                last = await attack(screen, member) if "beaten" not in told[-1] else told[-1]
                told.append(last)
            clock.now += pet_boss.HIT_WAIT
            if "beaten" in last:
                break
        assert "beaten" in told[-1] and "Night Owls" in screen.text() and "**beaten!**" in screen.text()
        await cog.finish("2027-01-01")  # Again
        await cog.check(clock.now)
        crates_of = [(await db.async_get_pet(member.id))["crates"] for member in (owner, friend, third)]
        assert crates_of == [{"golden": 1}, {"golden": 1}, {"crate": 1}]
        assert [await screen.coins(member) for member in (owner, friend, third)] == [200, 200, 200]
        assert channel.send.await_count == 4 and "is over" in channel.send.call_args_list[2].args[0]
        assert "next boss comes" in (await screen.use("boss", friend)).followup.send.call_args.args[0]
    fight(tmp_path, monkeypatch, play)

def test_a_boss_that_gets_away_still_leaves_crates(tmp_path, monkeypatch):
    async def play(screen, owner, friend, clock, cog):
        await cog.check(clock.now)
        await screen.bot.db.async_hit_boss("2027-01-01", friend.id, 5, clock.now, 60)
        clock.now += 4 * 86400  # The bot was off when it ended
        assert (await screen.bot.db.async_hit_boss("2027-01-01", friend.id, 5, clock.now, 60))[0] == "over"
        await cog.check(clock.now)
        assert (await screen.state())["crates"] == {"crate": 1} and await screen.coins(friend) == 0
        await screen.use("boss", friend)
        assert "it got away" in screen.text()
    fight(tmp_path, monkeypatch, play)

def test_guilds_from_the_first_member_to_the_last(tmp_path):
    async def play(screen, owner, friend):
        cog, third = screen.bot.get_cog("guild"), make_member(screen.guild, 12)
        db = screen.bot.db
        await screen.hatch(owner)
        await screen.hatch(third)
        await db.async_add_coins([friend.id, owner.id], 300)

        async def run(name, member, *options, error=None):
            interaction = screen.person(member)
            interaction.guild_id = GUILD
            if error:
                with pytest.raises(adventure.ActionError, match=error):
                    await getattr(cog, name).callback(cog, interaction, *options)
            else:
                await getattr(cog, name).callback(cog, interaction, *options)
            return interaction.followup.send.call_args
        await screen.bot.add_to("blocked_words", GUILD, "badword")
        await run("create", friend, "badword", error="name doesn't work")
        await run("show", friend, error="not in a guild")
        await run("create", friend, "Night Owls")
        assert await screen.coins(friend) == 100
        await run("create", owner, "night owls", error="already a guild")
        await run("create", third, "Poor People", error="enough")
        await run("invite", owner, third, error="not in a guild")

        sent = await run("invite", friend, owner)
        button = sent.kwargs["view"].children[0]
        for who, text in ((third, "someone else"), (owner, None), (owner, "doesn't work anymore")):
            interaction = screen.person(who)
            await button.callback(interaction)
            if text:
                assert text in str(interaction.response.send_message.call_args or interaction.followup.send.call_args)
        await run("invite", owner, third, error="can do that")
        await run("rename", friend, "Day Owls")
        await run("rename", friend, "Mine Now", "Day Owls", error="only rename your own")
        assert "2 of 5" in (await run("show", third, "day owls")).kwargs["embed"].footer.text
        await run("kick", friend, friend, error="someone else")
        await run("invite", friend, third)
        await run("leave", friend)  # The next one leads
        guild = await db.async_get_pet_guild(user_id=owner.id)
        assert guild["leader"] == owner.id and guild["members"] == [owner.id]
        assert await db.async_join_pet_guild(guild["id"], third.id, 1, int(time.time()), 60) == "full"
        assert await db.async_join_pet_guild(guild["id"], third.id, 5, int(time.time()) + 100, 60) == "invite"  # Too late
        await run("leave", owner)
        assert await db.async_get_pet_guilds() == [] and await db.async_get_pet_guild(name="Day Owls") is None
    with_pet(tmp_path, play)

def test_the_leaderboard_ranks_people_and_guilds(tmp_path):
    async def play(screen, owner, friend):
        far = MagicMock(id=77, display_name="Far *away*")
        await screen.hatch(owner, rank=3)
        await screen.hatch(far, rank=1)
        await screen.bot.db.async_add_coins([friend.id], 500)
        await screen.bot.db.async_create_pet_guild("Night Owls", friend.id, 200, 1)
        screen.bot.get_user = {10: owner, 11: friend, 77: far}.get
        await screen.use("leaderboard", friend, "rank")
        board = screen.shop.embed.description.splitlines()
        assert len(board) == 3 and "Sequence 7" in board[0] and "Far \\*away" in board[1] and "everywhere" in screen.shop.embed.title
        await screen.click(friend, "Show only this server")
        assert len(screen.shop.embed.description.splitlines()) == 2 and "in Test Server" in screen.shop.embed.title
        assert screen.bot.get_cog("LeaderboardCog") and "300" in await screen.choose(friend, "menu", "pick", "coins")
        assert "· 1 pet" in await screen.choose(friend, "menu", "pick", "pets")
        assert "Night Owls" in await screen.choose(friend, "menu", "pick", "guilds") and len(screen.shop.view.children) == 2
        for number in range(100, 115):
            await screen.hatch(Obj(id=number), rank=5)
        await screen.use("leaderboard", friend, "rank")
        assert screen.shop.embed.description.splitlines()[-1].startswith("`18.`")
    with_pet(tmp_path, play)

def test_slots_and_coinflip_pay_what_they_say():
    chances = [(1 if len(set(reels)) == 2 else luck.REELS[reels[0]] if len(set(reels)) == 1 else 0) for reels in __import__("itertools").product(luck.REELS, repeat=3)]
    assert sum(chances) / len(chances) == pytest.approx(0.89, abs=0.005)
    random.seed(4)
    assert sum(luck.spin(10)[0] for _ in range(60000)) / 600000 == pytest.approx(0.89, abs=0.05)
    assert {luck.flip("heads", 50) for _ in range(60)} == {(100, "heads"), (0, "tails")}

def test_nobody_loses_more_than_the_limit_in_a_day():
    p, w = make_pet(), purse(5000)
    lose, win = lambda bet: (0, "x"), lambda bet: (bet * 2, "x")
    for _ in range(2):
        luck.play(p, w, 500, NOW, lose)
    with pytest.raises(pet.ActionError, match="lose at most 1,000"):
        luck.play(p, w, 1, NOW, win)
    assert w["coins"] == 4000
    luck.play(p, w, 500, NOW + 86400, lose)
    luck.play(p, w, 300, NOW + 86400, win)
    assert p["bets"][1] == 200 and w["coins"] == 3800
    with pytest.raises(pet.ActionError, match="up to 800"):
        luck.play(p, w, 801, NOW + 86400, win)
    with pytest.raises(pet.ActionError, match="costs 500"):
        luck.play(p, purse(10), 500, NOW + 2 * 86400, win)

def test_betting_from_discord(tmp_path):
    async def play(screen, owner, friend):
        await screen.bot.db.async_add_coins([friend.id], 100)
        await screen.use("coinflip", friend, 100, "heads")
        coins = await screen.coins(friend)
        assert coins in (0, 200) and f"You have {coins} now" in screen.news
        await screen.bot.db.async_add_coins([friend.id], 100)
        await screen.use("slots", friend, 50)
        assert "🎰" in screen.news
    with_pet(tmp_path, play)

def test_boss_pictures_are_gifs():
    for species in ("oni_tiger", "the_fool", "sun_devourer"):
        picture = pet_art.boss_picture(species)
        assert picture.startswith(b"GIF89a") and picture.endswith(b"\x3b") and len(picture) < 60_000

def test_team_pictures_of_every_world_are_gifs():
    for world in range(1, 11):
        team = [(key, pet_creatures.CREATURES[key].colors[0], (world + place) % 6) for place, key in enumerate(list(pet_creatures.CREATURES)[world::60])][:1 + world % 5]
        picture = pet_art.team_picture(world, tuple(team), pet_art.MOODS[world % 3], "crown" if world % 2 else None)
        assert picture.startswith(b"GIF89a") and picture.endswith(b"\x3b") and picture[6:10] == (640).to_bytes(2, "little") + (216).to_bytes(2, "little")

def test_creature_pictures_are_uploaded_only_once(monkeypatch):
    monkeypatch.setattr(adventure, "creature_emojis", {})
    on_discord = []

    async def create(name, image):
        assert image.startswith(b"\x89PNG") and len(image) < 256_000 and re.fullmatch(r"\w{2,32}", name)
        on_discord.append(Obj(name=name))
        return on_discord[-1]
    bot = MagicMock(fetch_application_emojis=AsyncMock(side_effect=lambda: list(on_discord)), create_application_emoji=AsyncMock(side_effect=create))
    asyncio.run(adventure.upload_creature_emojis(bot))
    asyncio.run(adventure.upload_creature_emojis(bot))
    assert len(on_discord) == len(adventure.creature_emojis) == bot.create_application_emoji.await_count == 305

# --- Trading, battles, trips, games and guild quests ---

def ready(**changes):
    """A pet that is up to date."""
    p = make_pet(needs=dict(HAPPY_NEEDS)) | changes
    pet.catch_up(p, NOW)
    return p

def test_shiny_pets_look_different_and_stay_shiny(monkeypatch):
    normal, shiny = (pet_art.pet_picture("oni_tiger", color, 2, "happy", None, "night") for color in ("oni", "oni*"))
    assert normal != shiny and all(pet_art.shades(color + "*") != pet_art.shades(color) for color in pet_art.COLORS)
    p = ready(eggs={"1": 3})
    monkeypatch.setattr(pet_adventure.random, "choices", lambda pool, weights: ["seer_hound"])
    monkeypatch.setattr(pet_adventure.random, "random", lambda: 0.5)
    assert pet_adventure.hatch(p, 1) == ("seer_hound", "new", False) and not pet_adventure.is_shiny(p, "seer_hound")
    before = pet_adventure.fight(p, "seer_hound")
    monkeypatch.setattr(pet_adventure.random, "random", lambda: 0.001)
    assert pet_adventure.hatch(p, 1) == ("seer_hound", "copy", True) and pet_adventure.is_shiny(p, "seer_hound")
    assert pet_adventure.fight(p, "seer_hound") == pytest.approx(before * 1.1)
    pet_adventure.hatch(p, 1)
    assert p["pets"]["seer_hound"][2].count("*") == 1
    pet_adventure.edit(p, "seer_hound", color="cream")
    assert p["pets"]["seer_hound"][2] == "cream*"

def test_a_porter_unloads_only_so_often_until_the_owner_is_back():
    p, idle = ready(porter=2), ready()
    for one in (p, idle):
        pet.catch_up(one, NOW + 20 * 86400)
    room = pet_adventure.capacity(p)
    assert idle["materials"] == {} and p["carried"] == 2 and p["materials"]["1"] >= 2 * room and p["trip"]["bag"] == pet_adventure.capacity(p)
    pet_adventure.unload_by_hand(p)
    assert p["carried"] == 0
    for _ in range(3):
        pet_adventure.upgrade_porter(p)
    with pytest.raises(pet_adventure.ActionError):
        pet_adventure.upgrade_porter(p)

def test_trades_need_extra_pets_and_a_player_who_came_that_far():
    a, b, names = ready(copies={"seer_hound": 2, "the_fool": 1}), ready(copies={"bone_rat": 1}), ("A", "B")
    pet_play.trade(a, b, "seer_hound", "bone_rat", names, NOW)
    assert a["copies"] == {"seer_hound": 1, "the_fool": 1} and "bone_rat" in a["pets"] and "seer_hound" in b["pets"] and b["copies"] == {}
    pet_play.trade(a, b, "seer_hound", None, names, NOW)
    assert b["copies"] == {"seer_hound": 1} and len(b["pets"]) == 2
    for give, text in (("the_fool", "hasn't been that far"), ("seer_hound", "no extra")):
        with pytest.raises(pet.ActionError, match=text):
            pet_play.trade(a, b, give, None, names, NOW)
    a["copies"] = {"seer_hound": 9}
    for _ in range(3):
        pet_play.trade(a, b, "seer_hound", None, names, NOW)
    with pytest.raises(pet.ActionError, match="5 times today"):
        pet_play.trade(a, b, "seer_hound", None, names, NOW)
    pet_play.trade(a, b, "seer_hound", None, names, NOW + 86400)

def test_fishing_pays_little_and_has_a_daily_limit():
    random.seed(3)
    totals = {}
    for waits in range(pet_play.MAX_PULL + 1):
        p, w = ready(), purse()
        p["trip"]["world"] = 5
        for day in range(300):
            for _ in range(pet_play.BAIT):
                pet_play.cast(p, NOW + day * 86400)
                if all(pet_play.wait_longer(p, NOW + day * 86400) for _ in range(waits)):
                    pet_play.reel_in(p, w, NOW + day * 86400)
        totals[waits] = w["coins"] / 300
    assert all(60 < coins < 300 for coins in totals.values()), totals
    with pytest.raises(pet.ActionError, match="bait"):
        pet_play.cast(p, NOW + 299 * 86400)
    assert len(pet_play.FISH) == 40 and len(p["fishing"]["caught"]) == 4 and p["crates"]["golden"] == 1
    with pytest.raises(pet.ActionError, match="Nothing"):
        pet_play.reel_in(p, w, NOW + 300 * 86400)

def test_there_is_a_good_puzzle_every_day():
    for day in range(1500):
        question, answers, right = pet_play.puzzle(f"day {day}")
        assert question and len(set(answers)) == 4 and 0 <= right < 4 and all(1 <= len(text) <= 80 for text in answers)
    p, w = ready(), purse()
    for day, coins in enumerate((60, 70, 80)):
        now = NOW + day * 86400
        today = pet_rewards.today(now)
        assert pet_play.answer(p, w, today, pet_play.puzzle(today)[2], now)[2] == coins
        with pytest.raises(pet.ActionError, match="already"):
            pet_play.answer(p, w, today, 0, now)
    later = NOW + 5 * 86400
    today = pet_rewards.today(later)
    assert pet_play.answer(p, w, today, pet_play.puzzle(today)[2], later)[2] == 60  # Days were missed
    today = pet_rewards.today(later + 86400)
    assert pet_play.answer(p, w, today, (pet_play.puzzle(today)[2] + 1) % 4, later + 86400)[::2] == (False, 0) and p["puzzle"]["streak"] == 0
    with pytest.raises(pet.ActionError, match="another day"):
        pet_play.answer(p, w, today, 0, later + 2 * 86400)

def test_the_dungeon_gets_harder_and_can_be_left_in_time():
    random.seed(5)
    def climb(state, door="fight", stop=None):
        w, now = purse(), NOW
        pet_play.enter(state, now)
        while run := state["dungeon"]["run"]:
            pet_play.step(state, w, "leave" if stop and run["floor"] >= stop else door, now)
        return state["dungeon"]["best"], w["coins"]
    weak = [climb(ready())[0] for _ in range(50)]
    strong = [climb(ready(pets=owns("alley_cat", *pet_creatures.SETS["fog", 5], level=60), species="alley_cat", team=pet_creatures.SETS["fog", 5][:4], rank=5))[0] for _ in range(50)]
    assert max(weak) < sum(strong) / 50 < 40 and min(weak) >= 1
    p = ready()
    assert climb(p, stop=3)[1] > 0
    climb(p, "mystery")
    with pytest.raises(pet.ActionError, match="closed"):
        pet_play.enter(p, NOW)
    with pytest.raises(pet.ActionError, match="over"):
        pet_play.step(p, purse(), "fight", NOW)

def test_battles_favor_the_stronger_team_but_not_always():
    random.seed(6)
    weak, strong = ready(), ready(pets=owns("alley_cat", level=40))
    wins = [pet_play.battle(weak, strong)[0] for _ in range(400)]
    assert 0.7 < sum(wins) / 400 < 1 and max(len(pet_play.battle(weak, strong)[1]) for _ in range(100)) < 40
    assert 0.4 < sum(pet_play.battle(weak, ready())[0] for _ in range(1000)) / 1000 < 0.6
    assert [pet_play.battle_result(weak, True, NOW) for _ in range(6)] == [25] * 5 + [0] and weak["battles"]["won"] == 6

def test_guild_quests_count_everyone_and_pay_once():
    a, b, idle = ready(), ready(), ready()
    week = pet_play.this_week(NOW)
    kind, goal, count = pet_play.guild_quests(3, week, [a, b, idle])[0]
    assert count == 0 and goal == pet_play.GUILD_QUESTS[kind][1] * 3
    pet_adventure.count(a, kind, goal - 1)
    pet_adventure.count(b, kind)
    assert pet_play.guild_quests(3, week, [a, b, idle])[0] == (kind, goal, goal)
    w = purse()
    assert [pet_play.guild_pay(state, w, week, [0]) for state in (a, a, b, idle)] == [1, 0, 1, 0] and w["coins"] == 200 and a["crates"] == {"crate": 1}
    pet_adventure.count(a | {"at": NOW + 8 * 86400}, kind)
    assert [pet_play.guild_level(xp) for xp in (0, 199, 200, 5400, 99999)] == [1, 1, 2, 10, 10]
    source = "".join(open(os.path.join("cogs", name), encoding="utf-8").read() for name in ("pet.py", "pet_adventure.py", "pet_rewards.py", "pet_play.py"))
    assert all(re.search(rf'count\(\w+, "{kind}"', source) for kind in pet_play.GUILD_QUESTS)
    slow = pet_adventure.rate(b)
    assert pet_adventure.rate(b | {"guild": 10}) == pytest.approx(slow * 1.18)

def answer_of(interaction):
    return str(interaction.edit_original_response.call_args or "") + str(interaction.followup.send.call_args or "")

def test_two_friends_trade_fight_and_travel_on_discord(tmp_path, monkeypatch):
    async def play(screen, owner, friend):
        await screen.hatch(owner)
        db, clock = screen.bot.db, Obj(now=int(time.time()))
        monkeypatch.setattr(time, "time", lambda: clock.now)
        await screen.set(copies={"seer_hound": 3})
        await db.async_add_coins([owner.id], 100)

        async def ask(name, *options):
            await screen.use(name, friend, *options)
            return screen.shop.view

        async def press(button, who):
            interaction = screen.person(who)
            interaction.response.is_done.return_value = True
            view = button.view
            try:
                await button.callback(interaction)
            except pet.ActionError as error:
                await view.on_error(interaction, error, button)
            return interaction
        view = await ask("trade", owner, "seer_hound", None, 60)
        assert "for <@10>" in answer_of(await press(view.accept, friend))  # The one who asks can't say yes
        await asyncio.gather(press(view.accept, owner), press(view.accept, owner))
        assert (await screen.coins(friend), await screen.coins(owner)) == (60, 40) and "seer_hound" in (await db.async_get_pet(10))["pets"] and (await screen.state())["copies"] == {"seer_hound": 2}
        assert "costs 60" in answer_of(await press((await ask("trade", owner, "Seer Hound", None, 60)).accept, owner))
        await press((await ask("trade", owner, "seer_hound")).refuse, friend)
        for wrong in (("trade", owner, "the_fool"), ("trade", friend, "seer_hound"), ("battle", make_member(screen.guild, 12)), ("coop",)):
            with pytest.raises(pet.ActionError):
                await screen.use(wrong[0], friend, *wrong[1:])

        coins = await screen.coins(friend) + await screen.coins(owner)
        fought = await press((await ask("battle", owner)).accept, owner)
        shown = fought.edit_original_response.call_args.kwargs
        assert "Winner" in str(shown["embed"].to_dict()) and shown["attachments"][0].filename == "battle.gif" and len(shown["embed"].description) < 4096
        assert await screen.coins(friend) + await screen.coins(owner) == coins + 35

        await press((await ask("coop", owner)).accept, owner)
        with pytest.raises(pet.ActionError, match="trip to finish"):
            await ask("coop", owner)
        assert "You're on a trip" in str((await screen.use("coop", friend)).followup.send.call_args)
        clock.now += 4 * 3600
        for person in (friend, owner):
            await screen.use("coop", person)
            for text in ("back from the trip", "no trip"):
                assert text in answer_of(await press(screen.shop.view.collect, person))
        assert (await screen.state())["eggs"]["1"] >= 1
        with pytest.raises(pet.ActionError, match="another trip"):
            await ask("coop", owner)
    with_pet(tmp_path, play)

def test_playing_the_games_on_discord(tmp_path):
    async def play(screen, owner, friend):
        random.seed(8)
        await screen.bot.db.async_add_coins([friend.id], 5000)
        await screen.use("fish", friend)
        assert "Not caught yet" in str(screen.shop.embed.to_dict())
        await screen.click(friend, "Better rod")
        for _ in range(8):
            await screen.click(friend, "Cast")
            if "got away" not in await screen.click(friend, "Wait"):
                assert "You caught" in await screen.click(friend, "Reel")
        kept = (await screen.state())["fishing"]
        assert kept["casts"] == 8 and kept["rod"] == 1 and kept["caught"]

        await screen.use("dungeon", friend)
        await screen.click(friend, "Go in")
        assert "floor 1" in screen.shop.embed.title and "looks" in str(screen.shop.embed.to_dict())
        await screen.click(friend, "Take the mystery")
        await screen.click(friend, "Fight")
        assert "You get **" in await screen.click(friend, "Leave") and "1 left" in str([b.label for b in screen.shop.view.children])

        await screen.use("puzzle", friend)
        right = pet_play.puzzle(pet_rewards.today(int(time.time())))[2]
        await screen.shop.view.children[right].callback(screen.person(friend))
        assert "solved today's" in screen.news
        with pytest.raises(pet.ActionError, match="already answered"):
            await screen.use("puzzle", friend)
    with_pet(tmp_path, play)

def test_the_book_the_profile_and_the_guide(tmp_path):
    async def play(screen, owner, friend):
        sent = {}

        async def look(name, *options):
            sent[name] = (await screen.use(name, friend, *options)).followup.send.call_args.kwargs
            return str(sent[name]["embed"].to_dict())
        await screen.set(pets=owns("alley_cat", *pet_creatures.SETS["fog", 1]) | {"the_fool": [100, 5, "grape*"]}, battles={"won": 12})
        book = await look("collection")
        assert "All found" in book and "Missing: ⚪ Shadow Serpent" in book and "1 shiny" in book
        assert sent["collection"]["file"].fp.read().startswith(b"\x89PNG")
        assert max(map(len, (field.value for field in sent["collection"]["embed"].fields))) <= 1024
        profile = await look("profile")
        assert "The Fool" in profile and "Lucky star" in profile and "Mythic" in profile and "12 battles won" in profile and "Champion" in profile
        with pytest.raises(pet.ActionError):
            await look("profile", owner)
        opened = (await screen.use("petguide", friend)).response.send_message.call_args.kwargs
        for _ in range(5):
            interaction = screen.person(friend)
            await opened["view"].next.callback(interaction)
            opened = interaction.response.edit_message.call_args.kwargs
        assert "With friends" in opened["embed"].title and opened["view"].next.disabled
        await screen.press("adventure", friend)
        assert "costs 1,000" in (await screen.press("porter", friend)).followup.send.call_args.args[0]
        await screen.bot.db.async_add_coins([friend.id], 1000)
        assert "up to **1** time " in (await screen.press("porter", friend)).followup.send.call_args.args[0] and "Better porter" in screen.text()
        await screen.set(copies={"seer_hound": 2, "the_fool": 1})
        await screen.press("pets", friend)
        assert "**2** stars" in await screen.click(friend, "Fuse everything")
        await screen.choose(friend, "places", "pick_place", "10")
        await screen.choose(friend, "pets", "pick_pet", "the_fool")
        assert "Shiny!" in screen.shop.embed.description and "run off happily" in await screen.click(friend, "Let 1 extra")
    with_pet(tmp_path, play)

def test_guild_quests_on_discord_raise_the_level(tmp_path):
    async def play(screen, owner, friend):
        db, cog = screen.bot.db, screen.bot.get_cog("guild")
        await screen.hatch(owner)
        await db.async_add_coins([friend.id], 200)
        await db.async_create_pet_guild("Night Owls", friend.id, 200, 1)
        guild = await db.async_get_pet_guild(user_id=friend.id)
        await db.async_invite_to_pet_guild(guild["id"], owner.id, int(time.time()))
        await db.async_join_pet_guild(guild["id"], owner.id, 5, int(time.time()), 60)

        def work_hard(state, wallet):
            pet.catch_up(state, int(time.time()))
            for kind in pet_play.GUILD_QUESTS:
                pet_adventure.count(state, kind, 500)
        await db.async_visit_pet(friend.id, work_hard)
        for person, text in ((friend, "level 2 now"), (friend, "In the meantime"), (owner, None)):
            interaction = screen.person(person)
            await cog.quests.callback(cog, interaction)
            shown = str(interaction.followup.send.call_args.kwargs["embed"].to_dict())
            assert ("You got" in shown) == (text == "level 2 now") and (text != "level 2 now" or text in shown)
        guild = await db.async_get_pet_guild(user_id=friend.id)
        assert guild["xp"] == 300 and [(await db.async_get_pet(member))["guild"] for member in guild["members"]] == [2, 2]
        assert await screen.coins(friend) == 300 and (await screen.state())["crates"] == {"crate": 3}
        interaction = screen.person(owner)
        await cog.leave.callback(cog, interaction)
        assert (await db.async_get_pet(owner.id))["guild"] == 0
    with_pet(tmp_path, play)

def test_the_pet_game_stays_private_until_someone_shows_it(tmp_path, monkeypatch):
    def everyone(interaction):
        """What was sent to the whole chat."""
        return [call.kwargs for call in interaction.followup.send.call_args_list if not call.kwargs.get("ephemeral")]

    async def play(screen, owner, friend):
        db = screen.bot.db
        await db.async_add_coins([friend.id], 5000)
        await db.async_start_boss("2026-W53", "the_fool", 10 ** 6, int(time.time()) + 9999)
        answers = {}
        for name, *options in [("pet",), ("adventure",), ("boss",), ("collection",), ("profile",), ("leaderboard",), ("daily",), ("coinflip", 5), ("slots", 5), ("fish",), ("dungeon",)]:
            answers[name] = await screen.use(name, friend, *options)
        guild = screen.bot.get_cog("guild")
        for name, *options in [("create", "Night Owls"), ("show",), ("quests",)]:
            answers["guild " + name] = screen.person(friend)
            await getattr(guild, name).callback(guild, answers["guild " + name], *options)
        for name, answer in answers.items():
            assert answer.response.defer.call_args.kwargs.get("ephemeral") and not everyone(answer), name
            sent = answer.followup.send.call_args.kwargs
            buttons = [item for item in (sent["view"].walk_children() if isinstance(sent["view"], discord.ui.LayoutView) else sent["view"].children) if getattr(item, "label", None) == "Show everyone" or getattr(item, "action", None) == "show"]
            click = screen.person(friend)
            await buttons[0].callback(click)
            shown = everyone(click)
            assert len(shown) == 1 and shown[0]["allowed_mentions"].to_dict() == {"parse": []}, name
            assert "Show everyone" not in json.dumps(shown[0]["view"].to_components() if "view" in shown[0] else []), name
            if "file" in sent:
                assert shown[0]["file"].fp.read(4) in (b"GIF8", b"\x89PNG"), name  # Not a file that was already sent
            if not isinstance(sent["view"], discord.ui.LayoutView):
                again = screen.person(friend)
                await buttons[0].callback(again)
                assert not everyone(again), name
        # A card that everyone can see stays without the button when it's redrawn
        for command_name in ("pet", "adventure", "boss"):
            for ephemeral in (True, False):
                await screen.use(command_name, friend)
                button = next(b for b in screen.card.walk_children() if getattr(b, "action", None) == "look")
                click = screen.person(friend)
                click.message.flags.ephemeral = ephemeral
                await button.callback(click)
                assert ("Show everyone" in screen.text()) == ephemeral
    with_pet(tmp_path, play)
