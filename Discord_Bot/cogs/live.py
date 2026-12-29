"""Messages with buttons that many people press, like squads, tournaments and polls.

A feature describes its message in a LiveMessage: who may do what, what an action changes and how it looks.
This takes care of the rest: one click at a time, saving, redrawing, working after a restart and forgetting old ones.
"""
import asyncio
import io
import json
import logging
import time
import weakref
import discord
from cogs.utils import SafeView, explain_error, respond

log = logging.getLogger("bot.live")

class ActionError(Exception):
    """A message to show the user instead of applying their action. Nothing is saved."""

class ActionView(SafeView):
    """For private screens and questions: shows the message of an ActionError."""
    async def on_error(self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item):
        if isinstance(error, ActionError):
            await respond(interaction, str(error))
        else:
            await super().on_error(interaction, error, item)

# --- Private answers that people can show to everyone ---

def is_private(interaction: discord.Interaction) -> bool:
    """Whether only the person who clicked can see the message with the button."""
    return interaction.message is not None and interaction.message.flags.ephemeral

class ShowButton(discord.ui.Button):
    """Posts a private answer in the chat. It works once, so nobody posts the same thing twice by accident.

    make(interaction) returns the message for everyone, as arguments for sending it.
    """
    def __init__(self, make, row: int = None):
        super().__init__(label="Show everyone", emoji="👀", row=row)
        self.make = make

    async def callback(self, interaction: discord.Interaction):
        view = self.view
        await interaction.response.defer()
        if view is None:  # A second click, after the button was removed
            return
        view.remove_item(self)
        await interaction.followup.send(**await self.make(interaction), allowed_mentions=discord.AllowedMentions.none())
        await interaction.edit_original_response(view=view)

async def send_private(interaction: discord.Interaction, **message):
    """Answers privately, with a button to show the same to everyone. Call after deferring."""
    # A file can only be sent once, so the one for everyone is made from the same bytes
    file = message.pop("file", None)
    data = file and file.fp.read()

    def files() -> dict:
        return {"file": discord.File(io.BytesIO(data), file.filename)} if file else {}

    async def again(interaction: discord.Interaction) -> dict:
        return message | files()
    view = ActionView(timeout=900)
    view.add_item(ShowButton(again))
    await interaction.followup.send(**message, **files(), view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

class LiveMessage:
    table = ""             # Its table, listed in LIVE_TABLES in db_manager.py
    prefix = ""            # Starts the custom_id of its buttons. Never change it, or old messages stop working
    keep_seconds = 0       # How long it is remembered after idle_since()
    forms = frozenset()    # Actions that open a form first. The form calls run() when it is sent

    # --- What a feature fills in ---

    def refusal(self, interaction: discord.Interaction, state: dict, action: str) -> str | None:
        """Why this person may not do this, or None if they may."""

    def form(self, message_id: int, state: dict, action: str, user_id: int) -> discord.ui.Modal | None:
        """The form for an action in forms. None goes on without one."""

    async def act(self, interaction: discord.Interaction, message_id: int, state: dict, action: str, arg):
        """Does what was asked. Call update() if the state changed, or raise ActionError to change nothing."""
        raise NotImplementedError

    def draw(self, message_id: int, state: dict) -> dict:
        """The message, as arguments for sending or editing it."""
        raise NotImplementedError

    def idle_since(self, state: dict) -> int | None:
        """When the time until it is forgotten starts to count. None keeps it forever."""
        return int(time.time())

    async def gone(self, interaction: discord.Interaction):
        """Someone clicked on one that was forgotten."""
        raise ActionError("❌ I don't remember this message anymore.")

    # --- What it gets for free ---

    def __init__(self):
        self._locks: weakref.WeakValueDictionary[int, asyncio.Lock] = weakref.WeakValueDictionary()
        self.Button = self._button_class()

    def lock(self, message_id: int) -> asyncio.Lock:
        """One per message, so simultaneous clicks are applied one after another."""
        lock = self._locks.get(message_id)
        if lock is None:
            lock = self._locks[message_id] = asyncio.Lock()
        return lock

    async def load(self, db, message_id: int) -> dict | None:
        """None if it doesn't exist or its time is up."""
        text = await db.async_load_live(self.table, message_id, int(time.time()) - self.keep_seconds)
        return None if text is None else json.loads(text)

    async def save(self, db, message_id: int, state: dict):
        await db.async_save_live(self.table, message_id, json.dumps(state), self.idle_since(state))

    async def forget_old(self, db):
        await db.async_forget_old_live(self.table, int(time.time()) - self.keep_seconds)

    async def post(self, interaction: discord.Interaction, state: dict, **columns) -> tuple[int, int]:
        """Saves and sends a new one. Returns its ID and the ID of the Discord message."""
        db = interaction.client.db
        message_id = await db.async_create_live(self.table, json.dumps(state), self.idle_since(state), **columns)
        send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        try:
            sent = await send(**self.draw(message_id, state))
        except discord.HTTPException:
            await db.async_delete_live(self.table, message_id)
            raise
        return message_id, sent.message_id if hasattr(sent, "message_id") else sent.id

    async def update(self, interaction: discord.Interaction, message_id: int, state: dict):
        await self.save(interaction.client.db, message_id, state)
        await interaction.edit_original_response(**self.draw(message_id, state))

    async def move_down(self, interaction: discord.Interaction, message_id: int, state: dict):
        """Moves the message that was clicked to the bottom of the chat."""
        # Post the new one first, so a failure can't leave people without a message
        await interaction.followup.send(**self.draw(message_id, state))
        try:
            await interaction.delete_original_response()
        except discord.HTTPException as e:
            log.info("Could not delete an old message after moving it down: %s", e)
            await interaction.edit_original_response(embed=discord.Embed(description="⬇️ This moved down."), view=None)

    async def open(self, interaction: discord.Interaction, message_id: int, action: str) -> dict | None:
        """The state, or None if it was forgotten. Raises ActionError if they may not do this."""
        state = await self.load(interaction.client.db, message_id)
        if state is None:
            await self.gone(interaction)
        elif problem := self.refusal(interaction, state, action):
            raise ActionError(problem)
        return state

    async def press(self, interaction: discord.Interaction, message_id: int, action: str, arg: str = ""):
        """Someone used a button or menu."""
        try:
            if action in self.forms:
                # Discord only accepts a form as the first reply, so this can't be deferred
                state = await self.open(interaction, message_id, action)
                if state is None:
                    return
                if form := self.form(message_id, state, action, interaction.user.id):
                    await interaction.response.send_modal(form)
                    return
        except Exception as e:
            await self._explain(interaction, action, e)
            return
        await self.run(interaction, message_id, action, arg)

    async def run(self, interaction: discord.Interaction, message_id: int, action: str, arg=""):
        """Applies an action, and tells the person if it didn't work. arg is whatever act() expects for it."""
        try:
            await interaction.response.defer()
            async with self.lock(message_id):
                state = await self.open(interaction, message_id, action)
                if state is not None:
                    await self.act(interaction, message_id, state, action, arg)
        except Exception as e:
            await self._explain(interaction, action, e)

    async def _explain(self, interaction: discord.Interaction, action: str, error: Exception):
        if isinstance(error, ActionError):
            await respond(interaction, str(error))
            return
        log.error("Error with %s action %s", self.prefix, action, exc_info=error)
        await respond(interaction, explain_error(error))

    def _button_class(live) -> type[discord.ui.DynamicItem]:
        # Everything needed is in the custom_id and the database, so these keep working after a restart
        class LiveButton(discord.ui.DynamicItem[discord.ui.Button], template=rf"{live.prefix}:(?P<id>\d+):(?P<action>[a-z]+):(?P<arg>[\d-]*)"):
            def __init__(self, message_id: int, action: str, arg: int | str = "", *, label: str = None, style=discord.ButtonStyle.secondary, emoji=None, row: int = None):
                super().__init__(discord.ui.Button(
                    label=(label or action.title())[:80], style=style, emoji=emoji, row=row, custom_id=f"{live.prefix}:{message_id}:{action}:{arg}"
                ))
                self.message_id = message_id
                self.action = action
                self.arg = str(arg)

            @classmethod
            async def from_custom_id(cls, interaction, item, match):
                return cls(int(match["id"]), match["action"], match["arg"])

            async def callback(self, interaction: discord.Interaction):
                await live.press(interaction, self.message_id, self.action, self.arg)
        return LiveButton
