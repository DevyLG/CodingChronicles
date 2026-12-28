import asyncio
import json
import logging
import os
import random
import time
import weakref
import discord
from discord import app_commands
from discord.ext import commands, tasks
from cogs.utils import SafeModal, SafeView, explain_error, respond, truncate

log = logging.getLogger("bot.polls")

MIN_CHOICES, MAX_CHOICES = 2, 10
QUESTION_LENGTH, CHOICE_LENGTH = 250, 80  # Discord allows 4000 characters on a card, and the bars use about half
DEFAULT_LENGTH = 86400
LENGTHS = {"1 hour": 3600, "24 hours": DEFAULT_LENGTH, "3 days": 3 * 86400, "1 week": 7 * 86400, "Never, until someone ends it": 0}
GIVE_UP_ON_ENDING = 86400
NO_PINGS = discord.AllowedMentions.none()

class PollError(Exception):
    """Something the person has to be told, in words they can read."""

# --- Rules ---
# A poll is a dict that is saved as JSON:
# question, maker (user ID), end (Unix time or None), multi, public, adding (the extras), ended,
# picked (the choice drawn after a tie, or None), adders (user IDs who added a choice), next_id,
# choices: [{id, text, added (whether someone added it later), votes: [user IDs]}]

def clean_choices(texts: list[str]) -> list[str]:
    """Tidies choices and drops repeats. Raises PollError if they can't be used."""
    choices = {}
    for text in (" ".join(text.split()) for text in texts):
        if len(text) > CHOICE_LENGTH:
            raise PollError(f"❌ Keep each choice under {CHOICE_LENGTH} characters. This one is too long: {truncate(text, 100)}")
        if text:
            choices.setdefault(text.casefold(), text)
    if not MIN_CHOICES <= len(choices) <= MAX_CHOICES:
        raise PollError(f"❌ A poll needs {MIN_CHOICES} to {MAX_CHOICES} different choices.")
    return list(choices.values())

def split_typed(text: str) -> list[str]:
    """Choices typed on one line."""
    return text.split("|" if "|" in text else ",")

def split_lines(text: str) -> list[str]:
    """Choices from the form: one per line, or all on one line."""
    lines = [line for line in text.splitlines() if line.strip()]
    return split_typed(lines[0]) if len(lines) == 1 else lines

def new_poll(question: str, choices: list[str], maker: int, end: int | None, multi=False, public=False, adding=False) -> dict:
    return {
        "question": " ".join(question.split()), "maker": maker, "end": end, "multi": multi, "public": public, "adding": adding,
        "ended": False, "picked": None, "adders": [], "next_id": len(choices),
        "choices": [{"id": index, "text": text, "added": False, "votes": []} for index, text in enumerate(choices)]
    }

def find_choice(state: dict, choice_id: int) -> dict:
    for choice in state["choices"]:
        if choice["id"] == choice_id:
            return choice
    raise PollError("❌ That choice was removed.")

def voter_count(state: dict) -> int:
    return len({user_id for choice in state["choices"] for user_id in choice["votes"]})

def leaders(state: dict) -> list[dict]:
    """The choices with the most votes. Empty if nobody voted."""
    most = max(len(choice["votes"]) for choice in state["choices"])
    return [choice for choice in state["choices"] if most and len(choice["votes"]) == most]

def winner(state: dict) -> dict | None:
    """Who is ahead, or who won: one leader, or the one picked after a tie."""
    top = leaders(state)
    if len(top) == 1:
        return top[0]
    return next((choice for choice in top if choice["id"] == state["picked"]), None)

def is_over(state: dict) -> bool:
    return state["ended"] or (state["end"] is not None and state["end"] <= time.time())

def vote(state: dict, user_id: int, choice_id: int) -> str:
    """Votes, moves a vote, or takes it back. Returns what to tell the voter."""
    chosen = find_choice(state, choice_id)
    if user_id in chosen["votes"]:
        chosen["votes"].remove(user_id)
        return f"↩️ You took back your vote for **{chosen['text']}**."
    if not state["multi"]:
        for choice in state["choices"]:
            if user_id in choice["votes"]:
                choice["votes"].remove(user_id)
    chosen["votes"].append(user_id)
    mine = [choice["text"] for choice in state["choices"] if user_id in choice["votes"]]
    return f"✅ You voted for **{'**, **'.join(mine)}**."

def add_choice(state: dict, user_id: int, text: str):
    check_can_add(state, user_id)
    text = " ".join(text.split())
    if not text:
        raise PollError("❌ Type a choice first.")
    if text.casefold() in (choice["text"].casefold() for choice in state["choices"]):
        raise PollError(f"❌ **{text}** is already in the poll.")
    state["choices"].append({"id": state["next_id"], "text": text, "added": True, "votes": []})
    state["next_id"] += 1  # Never reused, so an old button can't vote for something else
    state["adders"].append(user_id)

def check_can_add(state: dict, user_id: int):
    if not state["adding"]:
        raise PollError("❌ This poll's choices are fixed.")
    if user_id in state["adders"]:
        raise PollError("❌ You already added a choice. It's one per person.")
    if len(state["choices"]) >= MAX_CHOICES:
        raise PollError(f"❌ This poll is full. The limit is {MAX_CHOICES} choices.")

def remove_choice(state: dict, choice_id: int):
    choice = find_choice(state, choice_id)
    if choice["added"]:
        state["choices"].remove(choice)

def pick(state: dict):
    """Settles a tie at random."""
    if state["ended"] and state["picked"] is None and len(leaders(state)) > 1:
        state["picked"] = random.choice(leaders(state))["id"]

def result_text(state: dict) -> str:
    """The announcement."""
    title, top, voters = f"📊 {state['question']}\n", leaders(state), voter_count(state)
    if not top:
        return f"{title}Nobody voted, so there's no winner."
    votes, won = len(top[0]["votes"]), winner(state)
    if won and len(top) > 1:
        return f"{title}🎲 It was a tie, so I picked one at random: **{won['text']}**!"
    if won:
        # With several votes each, the total counts people
        share = f"picked by {votes} of {voters} {'person' if voters == 1 else 'people'}" if state["multi"] else f"with {votes} of {voters} vote{'s' if voters != 1 else ''}"
        return f"{title}🏆 **{won['text']}** won, {share}!"
    names = [f"**{choice['text']}**" for choice in top]
    return (
        f"{title}🤝 It's a tie between {', '.join(names[:-1])} and {names[-1]}, with {votes} vote{'s' if votes != 1 else ''} each. "
        f"<@{state['maker']}> can press **Pick for Us**."
    )

def votes_embed(state: dict) -> discord.Embed:
    lines = []
    for choice in state["choices"]:
        shown = [f"<@{user_id}>" for user_id in choice["votes"][:12]]
        if len(choice["votes"]) > len(shown):
            shown.append(f"and {len(choice['votes']) - len(shown)} more")
        lines.append(f"**{choice['text']}**\n{', '.join(shown) or '-# Nobody yet'}")
    return discord.Embed(title=truncate(state["question"], 256), description=truncate("\n\n".join(lines), 4096), color=discord.Color.blurple())

# --- Bars ---
# Each bar is a row of small images that the bot uploads as its own emojis, because Discord has no colored bars.
# File names: p, color number or x for empty, l/m/r for the left end, middle or right end, then
# h (half full), c (full, and the bar stops here) or s (full, and the bar goes on).
# Short names matter: they count toward the 4000 characters of a card.

BAR_FOLDER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "poll_bars")
BAR_PIECES = 8
BAR_COLORS = 6
bar_emojis: dict[str, str] = {}  # Stays empty until every image is uploaded

def draw_bar(share: float, color: int) -> str:
    halves = round(share * BAR_PIECES * 2)
    if 0 < share < 1:
        halves = min(max(halves, 1), BAR_PIECES * 2 - 1)  # Only nobody looks empty and only everybody looks full
    if not bar_emojis:
        return f"`{'█' * (halves // 2)}{'░' * (BAR_PIECES - halves // 2)}`"
    names = []
    for piece in range(BAR_PIECES):
        place = "l" if piece == 0 else "r" if piece == BAR_PIECES - 1 else "m"
        filled = halves - piece * 2
        if filled <= 0:
            names.append(f"px{place}")
        else:
            names.append(f"p{color % BAR_COLORS}{place}{'h' if filled == 1 else 'c' if filled == 2 else 's'}")
    return "".join(bar_emojis[name] for name in names)

async def upload_bar_emojis(bot):
    """Finds the bar images on the bot's Discord application, and uploads any that are missing."""
    names = sorted(name[:-4] for name in os.listdir(BAR_FOLDER) if name.endswith(".png"))
    found = {emoji.name: str(emoji) for emoji in await bot.fetch_application_emojis()}
    for name in names:
        if name not in found:
            with open(os.path.join(BAR_FOLDER, f"{name}.png"), "rb") as f:
                image = f.read()
            found[name] = str(await bot.create_application_emoji(name=name, image=image))
    bar_emojis.update({name: found[name] for name in names})

# --- The card ---

def build_card(poll_id: int, state: dict) -> discord.ui.LayoutView:
    ui, style = discord.ui, discord.ButtonStyle
    ended, voters, ahead = state["ended"], voter_count(state), winner(state)

    notes = [f"Asked by <@{state['maker']}>"]
    if state["multi"]:
        notes.append("Pick as many as you like")
    if state["public"]:
        notes.append("Votes are public")
    card = ui.Container(accent_color=discord.Color.gold() if ended else discord.Color.blurple())
    card.add_item(ui.TextDisplay(f"## {state['question']}\n-# {' · '.join(notes)}"))
    card.add_item(ui.Separator())

    for choice in state["choices"]:
        count = len(choice["votes"])
        share = count / voters if voters else 0
        mark = (" 🏆" if ended else " 👑") if choice is ahead else ""
        text = ui.TextDisplay(
            # The ID picks the color, so a bar keeps its color when another choice is removed
            f"**{choice['text']}**{mark}\n{draw_bar(share, choice['id'])}\n-# {count} vote{'s' if count != 1 else ''} · {share:.0%}"
        )
        if ended:
            card.add_item(text)
        else:
            card.add_item(ui.Section(text, accessory=PollPress(poll_id, "vote", choice["id"], label="Vote")))
    card.add_item(ui.Separator())

    people = f"{voters} {'person' if voters == 1 else 'people'} voted"
    if ended:
        ending = " · Ended"
    elif state["end"]:
        ending = f" · Ends <t:{state['end']}:R>"
    else:
        ending = ""
    card.add_item(ui.TextDisplay(f"-# {people}{ending}"))

    row = ui.ActionRow()
    if state["public"]:
        row.add_item(PollPress(poll_id, "names", label="See Votes", emoji="👀"))
    if not ended:
        if state["adding"] and len(state["choices"]) < MAX_CHOICES:
            row.add_item(PollPress(poll_id, "add", label="Add a Choice", emoji="➕"))
        if any(choice["added"] for choice in state["choices"]):
            row.add_item(PollPress(poll_id, "remove", label="Remove a Choice", emoji="🗑️"))
        row.add_item(PollPress(poll_id, "end", label="End", emoji="🛑"))
    elif not ahead and voters:
        row.add_item(PollPress(poll_id, "pick", label="Pick for Us", emoji="🎲", style=style.primary))
    if row.children:
        card.add_item(row)

    view = ui.LayoutView(timeout=None)
    view.add_item(card)
    return view

# --- Pressing buttons ---

MAKER_ONLY = {"remove", "end", "pick"}

# One lock per poll, so simultaneous clicks are applied one after another
_locks: weakref.WeakValueDictionary[int, asyncio.Lock] = weakref.WeakValueDictionary()

def lock_for(poll_id: int) -> asyncio.Lock:
    lock = _locks.get(poll_id)
    if lock is None:
        lock = _locks[poll_id] = asyncio.Lock()
    return lock

async def load(db, poll_id: int) -> dict:
    row = await db.async_get_card_poll(poll_id)
    if row is None:
        raise PollError("❌ I don't have this poll anymore.")
    return json.loads(row)

def check_allowed(interaction: discord.Interaction, state: dict, action: str):
    if action in MAKER_ONLY and interaction.user.id != state["maker"] and not interaction.client.is_allowed(interaction):
        raise PollError(f"❌ Only <@{state['maker']}> can do that.")

async def save_and_show(interaction: discord.Interaction, poll_id: int, state: dict):
    await interaction.client.db.async_save_card_poll(poll_id, json.dumps(state))
    await interaction.edit_original_response(view=build_card(poll_id, state), allowed_mentions=NO_PINGS)

async def end_here(interaction: discord.Interaction, poll_id: int, state: dict):
    """Ends a poll by answering a click, which also works in servers the bot isn't in."""
    state["ended"] = True
    await interaction.client.db.async_stop_card_poll_timer(poll_id)
    await save_and_show(interaction, poll_id, state)
    await interaction.followup.send(result_text(state), allowed_mentions=NO_PINGS)

async def change(interaction: discord.Interaction, poll_id: int, action: str, work):
    """Runs work(state) on a poll that is still open, then updates its card. Returns what work returned."""
    async with lock_for(poll_id):
        state = await load(interaction.client.db, poll_id)
        check_allowed(interaction, state, action)
        if is_over(state):
            if state["ended"]:
                await save_and_show(interaction, poll_id, state)  # The card they clicked was out of date
            else:
                await end_here(interaction, poll_id, state)
            raise PollError("⌛ This poll has ended.")
        result = work(state)
        await save_and_show(interaction, poll_id, state)
        return result

async def handle_press(interaction: discord.Interaction, poll_id: int, action: str, arg: str):
    db, user_id = interaction.client.db, interaction.user.id
    if action in ("add", "remove"):
        # Discord only accepts a form as the first reply, so this can't be deferred
        state = await load(db, poll_id)
        check_allowed(interaction, state, action)
        if not is_over(state):
            if action == "add":
                check_can_add(state, user_id)
                await interaction.response.send_modal(AddChoiceModal(poll_id))
                return
            if any(choice["added"] for choice in state["choices"]):
                await interaction.response.send_modal(RemoveChoiceModal(poll_id, state))
                return

    await interaction.response.defer()
    if action == "names":
        state = await load(db, poll_id)
        if state["public"]:
            await interaction.followup.send(embed=votes_embed(state), ephemeral=True)
    elif action == "vote":
        told = await change(interaction, poll_id, action, lambda state: vote(state, user_id, int(arg)))
        await interaction.followup.send(told, ephemeral=True)
    elif action == "end":
        async with lock_for(poll_id):
            state = await load(db, poll_id)
            check_allowed(interaction, state, action)
            if state["ended"]:
                await save_and_show(interaction, poll_id, state)
            else:
                await end_here(interaction, poll_id, state)
    elif action == "pick":
        async with lock_for(poll_id):
            state = await load(db, poll_id)
            check_allowed(interaction, state, action)
            settled = state["picked"] is not None
            pick(state)
            await save_and_show(interaction, poll_id, state)
            if not settled:
                await interaction.followup.send(result_text(state), allowed_mentions=NO_PINGS)
    else:
        await change(interaction, poll_id, action, lambda state: None)  # Only refreshes or ends the card

# Everything needed is in the custom_id and the database, so these keep working after a restart.
class PollPress(discord.ui.DynamicItem[discord.ui.Button], template=r"cardpoll:(?P<id>\d+):(?P<action>[a-z]+):(?P<arg>\d*)"):
    def __init__(self, poll_id: int, action: str, arg: int | str = "", *, label: str = None, emoji=None, style=discord.ButtonStyle.secondary):
        super().__init__(discord.ui.Button(label=label or action.title(), emoji=emoji, style=style, custom_id=f"cardpoll:{poll_id}:{action}:{arg}"))
        self.poll_id = poll_id
        self.action = action
        self.arg = str(arg)

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), match["action"], match["arg"])

    async def callback(self, interaction: discord.Interaction):
        try:
            await handle_press(interaction, self.poll_id, self.action, self.arg)
        except PollError as e:
            await respond(interaction, str(e))
        except Exception as e:
            log.exception("Error with poll button %s", self.action)
            await respond(interaction, explain_error(e))

# --- Forms ---

class AddChoiceModal(SafeModal, title="Add a choice"):
    def __init__(self, poll_id: int):
        super().__init__()
        self.poll_id = poll_id
        self.text = discord.ui.TextInput(max_length=CHOICE_LENGTH, placeholder="You can add one")
        self.add_item(discord.ui.Label(text="Your choice", component=self.text))

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            await change(interaction, self.poll_id, "add", lambda state: add_choice(state, interaction.user.id, self.text.value))
        except PollError as e:
            await respond(interaction, str(e))

class RemoveChoiceModal(SafeModal, title="Remove a choice"):
    def __init__(self, poll_id: int, state: dict):
        super().__init__()
        self.poll_id = poll_id
        self.choice = discord.ui.Select(options=[
            discord.SelectOption(label=choice["text"], value=str(choice["id"])) for choice in state["choices"] if choice["added"]
        ])
        self.add_item(discord.ui.Label(text="Which one?", description="Its votes are removed too.", component=self.choice))

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            await change(interaction, self.poll_id, "remove", lambda state: remove_choice(state, int(self.choice.values[0])))
        except PollError as e:
            await respond(interaction, str(e))

class NewPollModal(SafeModal, title="New poll"):
    def __init__(self, cog: "PollsCog", question: str = "", choices: str = ""):
        super().__init__()
        self.cog = cog
        self.question = discord.ui.TextInput(max_length=QUESTION_LENGTH, default=question, placeholder="What are we playing tonight?")
        self.choices = discord.ui.TextInput(
            style=discord.TextStyle.paragraph, max_length=1000, default=choices, placeholder="🎯 Siege\n🔫 Valorant\n⛏️ Minecraft"
        )
        self.length = discord.ui.Select(options=[
            discord.SelectOption(label=label, value=str(seconds), default=seconds == DEFAULT_LENGTH) for label, seconds in LENGTHS.items()
        ])
        self.extras = discord.ui.CheckboxGroup(required=False, options=[
            discord.CheckboxGroupOption(label="Pick more than one", value="multi", description="People can vote for several choices"),
            discord.CheckboxGroupOption(label="Public votes", value="public", description="Everyone can see who voted for what"),
            discord.CheckboxGroupOption(label="Let people add choices", value="adding", description=f"One each, up to {MAX_CHOICES} in total")
        ])
        self.add_item(discord.ui.Label(text="Question", component=self.question))
        self.add_item(discord.ui.Label(text="Choices, one per line", description=f"{MIN_CHOICES} to {MAX_CHOICES}", component=self.choices))
        self.add_item(discord.ui.Label(text="When does it end?", component=self.length))
        self.add_item(discord.ui.Label(text="Extras", component=self.extras))

    async def on_submit(self, interaction: discord.Interaction):
        try:
            choices = clean_choices(split_lines(self.choices.value))
        except PollError as e:
            # The form is gone by now, so hand back what they typed
            typed = f"{self.question.value}\n{self.choices.value}".replace("```", "")
            await respond(interaction, f"{e}\nHere's what you typed, so you can paste it into a new `/poll`:\n```\n{typed}\n```")
            return
        await self.cog.post(interaction, self.question.value, choices, int(self.length.values[0]), **{extra: True for extra in self.extras.values})

# --- Polls from before the card design ---
# Their buttons keep working, with the look they were posted with.

POLL_EMOJIS = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣"]

def build_poll_embed(question: str, options: list[str], counts: list[int]) -> discord.Embed:
    total = sum(counts)
    lines = []
    for emoji, option, count in zip(POLL_EMOJIS, options, counts):
        share = count / total if total else 0
        filled = round(share * 10)
        lines.append(f"{emoji} **{truncate(option, 300)}**\n`{'█' * filled}{'░' * (10 - filled)}` **{count}** ({share:.0%})")
    embed = discord.Embed(title=f"📊 {truncate(question, 250)}", description="\n\n".join(lines), color=discord.Color.blurple())
    embed.set_footer(text=f"{total} vote(s) • Click to vote, click again to take it back")
    return embed

class PollButton(discord.ui.Button):
    def __init__(self, message_id: int, option_index: int, question: str, options: list[str]):
        super().__init__(
            label=truncate(options[option_index], 75),
            style=discord.ButtonStyle.secondary,
            emoji=POLL_EMOJIS[option_index],
            custom_id=f"poll:{message_id}:{option_index}"
        )
        self.message_id = message_id
        self.option_index = option_index
        self.question = question
        self.options = options

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        voted, counts = await interaction.client.db.async_cast_poll_vote(self.message_id, interaction.user.id, self.option_index, len(self.options))
        try:
            await interaction.message.edit(embed=build_poll_embed(self.question, self.options, counts))
        except discord.HTTPException:
            pass  # The vote is saved and will show after the next one
        option = truncate(self.options[self.option_index], 300)
        await interaction.followup.send(f"✅ You voted for **{option}**." if voted else f"↩️ You took back your vote for **{option}**.", ephemeral=True)

class PollView(SafeView):
    def __init__(self, message_id: int, question: str, options: list[str]):
        super().__init__(timeout=None)
        for index in range(len(options)):
            self.add_item(PollButton(message_id, index, question, options))

# --- Command and timer ---

class PollsCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.bars_task: asyncio.Task | None = None

    async def cog_load(self):
        self.end_loop.start()
        self.bars_task = asyncio.create_task(self.prepare_bars())

    async def cog_unload(self):
        self.end_loop.cancel()
        if self.bars_task:
            self.bars_task.cancel()

    async def prepare_bars(self):
        try:
            await self.bot.wait_until_ready()
            await upload_bar_emojis(self.bot)
        except Exception:
            log.exception("Could not prepare the colored poll bars; polls use plain ones until the next restart")

    async def post(self, interaction: discord.Interaction, question: str, choices: list[str], length: int, **extras):
        end = int(time.time()) + length if length else None
        state = new_poll(question, choices, interaction.user.id, end, **extras)
        db = self.bot.db
        poll_id = await db.async_create_card_poll(interaction.guild_id, interaction.channel_id, end, json.dumps(state))
        try:
            # Answers directly instead of deferring, because saving is quick and this gives the new message's ID
            posted = await interaction.response.send_message(view=build_card(poll_id, state), allowed_mentions=NO_PINGS)
        except discord.HTTPException:
            await db.async_delete_card_poll(poll_id)
            raise
        await db.async_set_card_poll_message(poll_id, posted.message_id)
        self.bot.tracked_messages.add(posted.message_id)

    @app_commands.command(name="poll", description="Makes a poll with live results. Leave everything empty to open a form.")
    @app_commands.describe(
        question="What to ask",
        options=f"{MIN_CHOICES} to {MAX_CHOICES} choices, separated by commas (or by | if a choice contains a comma)"
    )
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def poll(
        self,
        interaction: discord.Interaction,
        question: app_commands.Range[str, 1, QUESTION_LENGTH] = None,
        options: app_commands.Range[str, 1, 1000] = None
    ):
        if not question or not options:
            typed = "\n".join(choice.strip() for choice in split_typed(options or ""))
            await interaction.response.send_modal(NewPollModal(self, question or "", typed))
            return
        try:
            choices = clean_choices(split_typed(options))
        except PollError as e:
            await respond(interaction, f"{e} Separate them with commas, like `Valorant, Siege, Minecraft`.")
            return
        await self.post(interaction, question, choices, DEFAULT_LENGTH)

    @tasks.loop(seconds=10)
    async def end_loop(self):
        try:
            due = await self.bot.db.async_get_due_card_polls(int(time.time()))
        except Exception:
            log.exception("Could not load polls")
            return
        for poll_id, channel_id, message_id, end_time in due:
            try:
                await self.end_on_time(poll_id, channel_id, message_id, end_time)
            except Exception:
                log.exception("Error ending poll %s", poll_id)

    @end_loop.before_loop
    async def before_end_loop(self):
        await self.bot.wait_until_ready()

    async def end_on_time(self, poll_id: int, channel_id: int, message_id: int, end_time: int):
        """Ends a poll whose time is up. Where the bot can't, the next click on the poll does it."""
        db = self.bot.db
        channel = self.bot.get_channel(channel_id)
        if channel is None:
            # A server the bot isn't in, or an outage
            if time.time() - end_time > GIVE_UP_ON_ENDING:
                await db.async_stop_card_poll_timer(poll_id)
            return
        message = channel.get_partial_message(message_id)
        async with lock_for(poll_id):
            state = await load(db, poll_id)
            if state["ended"]:
                return  # Someone pressed End a moment ago
            state["ended"] = True
            try:
                await message.edit(view=build_card(poll_id, state), allowed_mentions=NO_PINGS)
            except discord.NotFound:
                await db.async_delete_card_poll(poll_id)
                return
            except discord.HTTPException as e:
                if isinstance(e, discord.Forbidden) or time.time() - end_time > GIVE_UP_ON_ENDING:
                    log.info("Leaving poll %s for the next click to end: %s", poll_id, e)
                    await db.async_stop_card_poll_timer(poll_id)
                return
            await db.async_save_card_poll(poll_id, json.dumps(state))
            await db.async_stop_card_poll_timer(poll_id)
        try:
            await message.reply(result_text(state), allowed_mentions=NO_PINGS)
        except discord.HTTPException as e:
            log.info("Could not announce the result of poll %s: %s", poll_id, e)

async def setup(bot):
    bot.add_dynamic_items(PollPress)
    await bot.add_cog(PollsCog(bot))
