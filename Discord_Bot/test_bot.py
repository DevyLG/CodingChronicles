"""Checks the bot against made-up servers. Never uses the real token, database or Discord.

Run with: python -m pytest   (needs: pip install pytest)
"""
import asyncio
import importlib
import os
import random
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, MagicMock

os.environ["DISCORD_TOKEN"] = "not-a-real-token"  # Set first, so .env can't replace it

import discord
import pytest

import main
from cogs import announcements, antispam, autoroles, giveaways, siegeroulette, tempvoice, tournament, utility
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


# --- Commands on Discord ---

def test_command_groups_appear_only_where_they_work():
    """Discord ignores these settings on subcommands, so the group itself must have them."""
    async def contexts():
        bot = main.MyBot(command_prefix="!", intents=discord.Intents.all())
        for name in ("autoroles", "filter", "name_enforcement", "tempvoice", "tickets", "welcome", "siegeroulette"):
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
        "ticket": server_only, "welcome": server_only, "siegeroulette": everywhere,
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

    def is_default(self):
        return False

    def __lt__(self, other):
        return self.position < other.position

    def __ge__(self, other):
        return not self < other

def test_one_role_above_the_bot_does_not_stop_the_other_auto_roles(monkeypatch):
    monkeypatch.setattr(autoroles.asyncio, "sleep", AsyncMock())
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
    asyncio.run(autoroles.AutoRolesCog(Obj(autoroles={GUILD: [8, 1, 2]})).on_member_join(member))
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
        cog.bot.get_log_channel.return_value = None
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
        bot.is_muted.return_value = bot.has.return_value = False
        bot.fetch_invite = AsyncMock(return_value=Obj(guild=Obj(id=555)))
        bot.get_log_channel.return_value = None
        author = MagicMock(spec=discord.Member, id=USER, bot=False, roles=[], guild_permissions=discord.Permissions.none(), send=AsyncMock())
        channel = MagicMock(id=CHANNEL, parent_id=None, delete_messages=AsyncMock())
        guild = MagicMock(id=GUILD, owner_id=0)
        message = MagicMock(guild=guild, author=author, channel=channel, content=after, edited_at=discord.utils.utcnow())
        message.is_system.return_value = False
        cog = antispam.AntiSpamCog(bot)
        for name, listener in cog.get_listeners():
            if name == "on_raw_message_edit":
                await listener(Obj(message=message, cached_message=Obj(content=before)))
        return channel.delete_messages.called

    assert asyncio.run(run()) is deleted


# --- Tournaments ---

def test_people_who_sign_up_with_the_same_name_can_be_told_apart():
    state = {
        "title": "Cup", "team_size": 1, "shuffle": False, "signups": {}, "players": [], "teams": None,
        "results": [], "selected": None, "cancelled": False
    }
    for user_id, name in ((1, "Alex"), (2, "Alex"), (3, "Sam"), (4, "x" * 32), (5, "x" * 32)):
        tournament.apply_action(state, "join", "", Obj(id=user_id, display_name=name))
    tournament.apply_action(state, "start", "", Obj(id=1))
    names = [team[0] for team in state["teams"]]
    assert names[:3] == ["Alex", "Alex (2)", "Sam"]
    assert len(set(names)) == 5 and max(map(len, names)) <= tournament.NAME_LENGTH

@pytest.mark.parametrize("teams", range(2, tournament.MAX_TEAMS + 1))
def test_every_bracket_size_ends_with_one_champion(teams):
    results = []
    while (bracket := tournament.Bracket(teams, results)).champion is None:
        r, m = random.choice(bracket.ready_matches())
        results.append([r, m, random.randint(0, 1)])
    assert len(results) == teams - 1


# --- Siege Roulette ---

def test_a_roll_that_could_not_be_shared_can_be_shared_again():
    async def share_twice():
        view = siegeroulette.SiegeRouletteView(None)
        siegeroulette.last_results[USER] = discord.Embed(title="Roll")
        interaction = make_interaction()
        interaction.channel.send = AsyncMock(side_effect=[discord_error(discord.Forbidden, 403), Obj(id=1)])
        for _ in range(2):
            await view.btn_post_squad.callback(interaction)
        return interaction.followup.send.call_args_list

    replies = [call.args[0] for call in asyncio.run(share_twice())]
    assert len(replies) == 2 and replies[1].startswith("📢")


# --- Temporary voice ---

def test_a_lobby_owner_cannot_lock_the_bot_out():
    async def kick_the_bot():
        channel = MagicMock(id=CHANNEL, set_permissions=AsyncMock())
        interaction = make_interaction()
        interaction.channel = channel
        interaction.guild.me.id = BOT
        interaction.client = MagicMock()
        interaction.client.get_cog.return_value.active_temp_channels = {CHANNEL: {"owner_id": USER}}
        select = tempvoice.TempVoiceUserSelect("kick", channel)
        select._values = [MagicMock(spec=discord.Member, id=BOT, voice=None)]
        await select.callback(interaction)
        return channel.set_permissions.called

    assert asyncio.run(kick_the_bot()) is False
