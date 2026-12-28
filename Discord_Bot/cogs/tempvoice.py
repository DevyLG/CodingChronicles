import discord
from discord import app_commands
from discord.ext import commands
import asyncio
import logging
import time
from cogs.utils import SafeModal, SafeView, check_is_allowed

log = logging.getLogger("bot.tempvoice")

RENAME_WAIT_SECONDS = 8
LOBBY_COOLDOWN_SECONDS = 10

class LobbyError(Exception):
    """A message to show the user instead of doing what they asked."""

class Lobbies:
    """The temporary voice channels and who owns them. The buttons and events only talk to this.

    A lobby is remembered until its channel is really gone, so a failed delete or an outage is made up for later.
    """

    def __init__(self, bot):
        self.bot = bot
        self.owners: dict[int, int] = {}  # {channel: owner}
        self.guilds: dict[int, int] = {}  # {channel: server}

    async def load(self):
        for channel_id, guild_id, owner_id in await self.bot.db.async_get_all_temp_voices():
            self.owners[channel_id], self.guilds[channel_id] = owner_id, guild_id

    def __contains__(self, channel: discord.abc.Snowflake) -> bool:
        return channel.id in self.owners

    def check_owner(self, interaction: discord.Interaction) -> discord.VoiceChannel:
        """The lobby they clicked in. Raises LobbyError unless they own it or run the bot."""
        channel = interaction.channel
        if not channel or channel not in self:
            raise LobbyError("❌ This is not an active temporary voice channel.")
        if self.owners[channel.id] != interaction.user.id and not self.bot.is_allowed(interaction):
            raise LobbyError("❌ Only the channel owner can use these controls.")
        return channel

    async def create(self, owner: discord.Member, category: discord.CategoryChannel | None) -> discord.VoiceChannel:
        """Makes a lobby and moves its owner there. If that fails, the lobby is taken away again."""
        channel = await self._create_channel(owner, f"🔊 {owner.display_name}'s Lobby"[:100], category)
        self.owners[channel.id], self.guilds[channel.id] = owner.id, owner.guild.id
        try:
            await self.bot.db.async_add_temp_voice(channel.id, owner.guild.id, owner.id)
            await owner.move_to(channel)
        except Exception:
            await self.remove_if_empty(channel)
            raise
        return channel

    async def _create_channel(self, owner: discord.Member, name: str, category: discord.CategoryChannel | None) -> discord.VoiceChannel:
        """Gives it its category's permissions, so lobbies in private categories stay private."""
        guild = owner.guild
        reason = f"Temporary voice channel for {owner}"
        access = {"view_channel": True, "manage_channels": True, "connect": True, "move_members": True}

        overwrites = dict(category.overwrites) if category else {}
        # The bot needs its own access too, or locking the lobby would lock it out
        for target in (guild.me, owner):
            overwrite = category.overwrites_for(target) if category else discord.PermissionOverwrite()
            overwrite.update(**access)
            overwrites[target] = overwrite
        try:
            return await guild.create_voice_channel(name=name, category=category, overwrites=overwrites, reason=reason)
        except discord.Forbidden:
            if not category:
                raise

        # The category uses permissions the bot doesn't hold itself; let Discord copy them instead
        channel = await guild.create_voice_channel(name=name, category=category, reason=reason)
        try:
            for target in (guild.me, owner):
                await channel.set_permissions(target, reason=reason, **access)
        except discord.HTTPException as e:
            log.error(f"Could not give {owner} permissions on their lobby: {e}")
        return channel

    async def claim(self, channel: discord.VoiceChannel, user: discord.Member):
        """Makes someone in the lobby its owner, if the current one has left."""
        if not channel or channel not in self:
            raise LobbyError("❌ This is not an active temporary voice channel.")
        previous = self.owners[channel.id]
        if previous == user.id:
            raise LobbyError("👑 You already own this voice channel!")
        if user.id not in channel.voice_states:
            raise LobbyError("❌ You must be connected to this voice channel to claim it.")
        if previous in channel.voice_states:
            raise LobbyError("❌ The current owner is still inside this voice channel.")

        await self.bot.db.async_update_temp_voice_owner(channel.id, user.id)
        self.owners[channel.id] = user.id
        try:
            await channel.set_permissions(user, manage_channels=True, connect=True, move_members=True, reason="TempVoice channel claimed")
            # Take the previous owner's channel permissions away
            for target in list(channel.overwrites):
                if target.id == previous and isinstance(target, discord.Member):
                    await channel.set_permissions(target, overwrite=None, reason="TempVoice channel claimed by someone else")
        except discord.HTTPException as e:
            log.error("Could not update the permissions of a claimed lobby: %s", e)

    async def remove_if_empty(self, channel: discord.VoiceChannel):
        if channel.voice_states:
            return
        try:
            await channel.delete(reason="Temporary voice channel empty.")
        except discord.NotFound:
            pass  # Already deleted by hand
        except discord.HTTPException as e:
            log.error("Could not delete the empty lobby %s; trying again after the next restart: %s", channel.id, e)
            return
        await self._forget(channel.id)

    async def tidy(self, guild: discord.Guild):
        """Catches up with what happened while the bot couldn't see this server."""
        if guild.unavailable:
            return  # An outage hides every channel, so nothing can be said about them
        for channel_id in [channel_id for channel_id, guild_id in self.guilds.items() if guild_id == guild.id]:
            if channel := guild.get_channel(channel_id):
                await self.remove_if_empty(channel)
            else:
                await self._forget(channel_id)

    async def _forget(self, channel_id: int):
        await self.bot.db.async_delete_temp_voice(channel_id)
        self.owners.pop(channel_id, None)
        self.guilds.pop(channel_id, None)

def lobbies_of(interaction: discord.Interaction) -> Lobbies:
    cog = interaction.client.get_cog("tempvoice")
    if not cog:
        raise LobbyError("❌ Temporary voice system is unavailable.")
    return cog.lobbies

def _check_temp_owner(interaction: discord.Interaction):
    """Returns (channel, None), or (None, why they can't use the controls)."""
    try:
        return lobbies_of(interaction).check_owner(interaction), None
    except LobbyError as e:
        return None, str(e)

class TempVoiceRenameModal(SafeModal, title="Rename Voice Channel"):
    name_input = discord.ui.TextInput(
        label="New Channel Name",
        placeholder="Enter a name (1 - 100 characters)",
        min_length=1,
        max_length=100,
        required=True
    )

    async def on_submit(self, interaction: discord.Interaction):
        channel, err = _check_temp_owner(interaction)
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return

        new_name = self.name_input.value.strip()[:100]
        if not new_name:
            await interaction.response.send_message("❌ Channel name cannot be empty.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        try:
            # Discord allows two renames per 10 minutes; after that the request would silently wait
            await asyncio.wait_for(channel.edit(name=new_name, reason=f"Renamed by {interaction.user}"), RENAME_WAIT_SECONDS)
            await interaction.followup.send(f"✏️ Renamed channel to **{new_name}**.", ephemeral=True)
        except discord.HTTPException as e:
            await interaction.followup.send(f"❌ Failed to rename channel: {e}", ephemeral=True)
        except asyncio.TimeoutError:
            await interaction.followup.send("⏳ Discord only allows renaming a channel twice every 10 minutes. Try again later.", ephemeral=True)

class TempVoiceLimitModal(SafeModal, title="Set Voice User Limit"):
    limit_input = discord.ui.TextInput(
        label="User Limit (0 = Unlimited, max 99)",
        placeholder="Enter a number between 0 and 99",
        min_length=1,
        max_length=2,
        required=True
    )

    async def on_submit(self, interaction: discord.Interaction):
        channel, err = _check_temp_owner(interaction)
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return

        val = self.limit_input.value.strip()
        if not val.isdigit() or not (0 <= int(val) <= 99):
            await interaction.response.send_message("❌ Please enter a valid number between 0 and 99.", ephemeral=True)
            return

        limit = int(val)
        await interaction.response.defer(ephemeral=True)
        try:
            await channel.edit(user_limit=limit, reason=f"User limit set by {interaction.user}")
            limit_text = "Unlimited" if limit == 0 else str(limit)
            await interaction.followup.send(f"👥 Set user limit to **{limit_text}**.", ephemeral=True)
        except discord.HTTPException as e:
            await interaction.followup.send(f"❌ Failed to update user limit: {e}", ephemeral=True)

class TempVoiceUserSelect(discord.ui.UserSelect):
    def __init__(self, action: str, channel: discord.VoiceChannel):
        placeholder = "Select a user to kick..." if action == "kick" else "Select a user to permit..."
        super().__init__(placeholder=placeholder, min_values=1, max_values=1)
        self.action = action
        self.target_channel = channel

    async def callback(self, interaction: discord.Interaction):
        # Ownership may have changed since this menu was opened
        _, err = _check_temp_owner(interaction)
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return

        target = self.values[0]
        if not isinstance(target, discord.Member):
            await interaction.response.send_message("❌ Could not resolve that member in this server.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        if self.action == "kick":
            if target.id == interaction.user.id:
                await interaction.followup.send("❌ You cannot kick yourself.", ephemeral=True)
                return
            if target.id == interaction.guild.me.id:
                # Without access the bot couldn't delete the empty lobby later
                await interaction.followup.send("❌ I need access to manage this channel, so you can't kick me.", ephemeral=True)
                return
            try:
                await self.target_channel.set_permissions(target, connect=False, reason=f"Kicked from TempVoice by {interaction.user}")
                if target.voice and target.voice.channel and target.voice.channel.id == self.target_channel.id:
                    await target.move_to(None, reason=f"Kicked from TempVoice by {interaction.user}")
                await interaction.followup.send(f"👢 Kicked and blocked {target.mention} from this voice channel.", ephemeral=True)
            except discord.HTTPException as e:
                await interaction.followup.send(f"❌ Failed to kick user: {e}", ephemeral=True)
        else:
            try:
                await self.target_channel.set_permissions(target, connect=True, reason=f"Permitted in TempVoice by {interaction.user}")
                await interaction.followup.send(f"✅ Permitted {target.mention} to join this voice channel even when locked.", ephemeral=True)
            except discord.HTTPException as e:
                await interaction.followup.send(f"❌ Failed to permit user: {e}", ephemeral=True)

class TempVoiceUserActionView(SafeView):
    def __init__(self, action: str, channel: discord.VoiceChannel):
        super().__init__(timeout=60)
        self.add_item(TempVoiceUserSelect(action, channel))

async def set_lobby_locked(channel: discord.VoiceChannel, locked: bool, reason: str):
    """Locks a lobby for everyone but individually permitted members, or restores its category's connect settings."""
    category = channel.category.overwrites if channel.category else {}
    everyone = channel.guild.default_role

    def category_connect(role):
        return category[role].connect if role in category else None

    # Roles allowed in by the category would otherwise be able to walk past the lock
    # (category roles are included because locking can leave a role with no overwrite on the lobby at all)
    roles = {r for r in [*channel.overwrites, *category] if isinstance(r, discord.Role) and not r.is_default()}
    for role in roles:
        overwrite = channel.overwrites_for(role)
        connect = category_connect(role)
        if locked and overwrite.connect:
            overwrite.connect = None
        elif not locked and connect and not overwrite.connect:
            overwrite.connect = True
        else:
            continue
        await channel.set_permissions(role, overwrite=None if overwrite.is_empty() else overwrite, reason=reason)

    overwrite = channel.overwrites_for(everyone)
    if locked:
        overwrite.connect = False
    else:
        # Keep a role-restricted category restricted; otherwise simply stop blocking people
        role_restricted = any(isinstance(r, discord.Role) and not r.is_default() and o.connect for r, o in category.items())
        overwrite.connect = False if category_connect(everyone) is False and role_restricted else None
    await channel.set_permissions(everyone, overwrite=None if overwrite.is_empty() else overwrite, reason=reason)

def is_lobby_locked(channel: discord.VoiceChannel) -> bool:
    overwrites = channel.overwrites
    if channel.overwrites_for(channel.guild.default_role).connect is not False:
        return False
    return not any(isinstance(r, discord.Role) and not r.is_default() and o.connect for r, o in overwrites.items())

class TempVoiceControlView(SafeView):
    """Persistent control panel for temporary voice channel owners."""
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Lock / Unlock", style=discord.ButtonStyle.secondary, emoji="🔒", row=0, custom_id="tempvoice_btn_lock")
    async def btn_lock(self, interaction: discord.Interaction, button: discord.ui.Button):
        channel, err = _check_temp_owner(interaction)
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        currently_locked = is_lobby_locked(channel)

        try:
            await set_lobby_locked(channel, not currently_locked, f"TempVoice lock toggled by {interaction.user}")
            state_msg = "🔓 **Unlocked** — Anyone who can see this voice channel can join." if currently_locked else "🔒 **Locked** — New users cannot join this voice channel."
            await interaction.followup.send(state_msg, ephemeral=True)
        except discord.HTTPException as e:
            await interaction.followup.send(f"❌ Failed to update channel lock: {e}", ephemeral=True)

    @discord.ui.button(label="User Limit", style=discord.ButtonStyle.primary, emoji="👥", row=0, custom_id="tempvoice_btn_limit")
    async def btn_limit(self, interaction: discord.Interaction, button: discord.ui.Button):
        _, err = _check_temp_owner(interaction)
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return
        await interaction.response.send_modal(TempVoiceLimitModal())

    @discord.ui.button(label="Rename", style=discord.ButtonStyle.primary, emoji="✏️", row=0, custom_id="tempvoice_btn_rename")
    async def btn_rename(self, interaction: discord.Interaction, button: discord.ui.Button):
        _, err = _check_temp_owner(interaction)
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return
        await interaction.response.send_modal(TempVoiceRenameModal())

    @discord.ui.button(label="Kick User", style=discord.ButtonStyle.danger, emoji="👢", row=1, custom_id="tempvoice_btn_kick")
    async def btn_kick(self, interaction: discord.Interaction, button: discord.ui.Button):
        channel, err = _check_temp_owner(interaction)
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return
        await interaction.response.send_message("Select a user to kick and block from this lobby:", view=TempVoiceUserActionView("kick", channel), ephemeral=True)

    @discord.ui.button(label="Permit User", style=discord.ButtonStyle.success, emoji="✅", row=1, custom_id="tempvoice_btn_permit")
    async def btn_permit(self, interaction: discord.Interaction, button: discord.ui.Button):
        channel, err = _check_temp_owner(interaction)
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return
        await interaction.response.send_message("Select a user to allow into this lobby:", view=TempVoiceUserActionView("permit", channel), ephemeral=True)

    @discord.ui.button(label="Claim Channel", style=discord.ButtonStyle.secondary, emoji="👑", row=1, custom_id="tempvoice_btn_claim")
    async def btn_claim(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        try:
            await lobbies_of(interaction).claim(interaction.channel, interaction.user)
        except LobbyError as e:
            await interaction.followup.send(str(e), ephemeral=True)
            return
        await interaction.followup.send(f"👑 You are now the owner of **{interaction.channel.name}**!", ephemeral=True)

@app_commands.allowed_installs(guilds=True, users=False)
@app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
class TempVoiceCog(commands.GroupCog, name="tempvoice", description="Voice channels that are created when you need them."):
    def __init__(self, bot):
        self.bot = bot
        self.lobbies = Lobbies(bot)
        self.last_lobby: dict[tuple[int, int], float] = {}  # {(server, member): when they last got one}

    async def cog_load(self):
        await self.lobbies.load()
        # Kept in a variable because Python may otherwise drop a running task
        self.tidy_task = asyncio.create_task(self.tidy_all())

    async def cog_unload(self):
        self.tidy_task.cancel()

    async def tidy_all(self):
        await self.bot.wait_until_ready()
        for guild in self.bot.guilds:
            await self.tidy(guild)

    @commands.Cog.listener("on_guild_available")
    async def tidy(self, guild: discord.Guild):
        """Also when a server comes back after an outage."""
        try:
            await self.lobbies.tidy(guild)
        except Exception:
            log.exception("Could not clean up the lobbies in %s", guild.name)

    @app_commands.command(name="setup", description="Makes a voice channel that gives everyone who joins it their own channel.")
    @app_commands.describe(channel="The voice channel people join to get their own")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def setup_tempvoice(self, interaction: discord.Interaction, channel: discord.VoiceChannel):
        await self.bot.set_temp_generator(interaction.guild_id, channel.id, True)
        
        embed = discord.Embed(
            title="🔊 Temp Voice Setup",
            description=f"Everyone who joins {channel.mention} now gets their own temporary voice channel.",
            color=discord.Color.green()
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="remove", description="Turns a join-to-create channel back into a normal voice channel.")
    @app_commands.describe(channel="Which join-to-create channel")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def remove_tempvoice(self, interaction: discord.Interaction, channel: discord.VoiceChannel):
        if channel.id not in self.bot.temp_generators:
            await interaction.response.send_message("❌ That isn't a join-to-create channel.", ephemeral=True)
            return

        await self.bot.set_temp_generator(interaction.guild_id, channel.id, False)
        
        embed = discord.Embed(
            title="🔊 Temp Voice Removed",
            description=f"{channel.mention} is a normal voice channel again.",
            color=discord.Color.red()
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState):
        # 1. Leave voice channel (always handled, even if the join below is on cooldown)
        if before.channel and before.channel != after.channel and before.channel in self.lobbies:
            await self.lobbies.remove_if_empty(before.channel)

        # 2. Join voice generator channel
        if not after.channel or after.channel.id not in self.bot.temp_generators:
            return
        key = (member.guild.id, member.id)
        if self.bot.has("voicebanned_members", *key):
            return  # They are about to be disconnected
        now = time.monotonic()
        if now - self.last_lobby.get(key, -LOBBY_COOLDOWN_SECONDS) < LOBBY_COOLDOWN_SECONDS:
            return
        self.last_lobby[key] = now
        try:
            channel = await self.lobbies.create(member, after.channel.category)
            await channel.send(view=TempVoiceControlView(), embed=discord.Embed(
                title="🔊 Temporary Voice Lobby",
                description=(
                    f"Welcome {member.mention}! You own this temporary voice channel.\n\n"
                    "• Use the buttons below to **Lock/Unlock**, set a **User Limit**, or **Rename** your lobby.\n"
                    "• This channel will be automatically deleted when everyone leaves."
                ),
                color=discord.Color.blurple()
            ))
        except discord.HTTPException as e:
            log.error("Error creating a lobby in %s: %s", member.guild.name, e)

async def setup(bot):
    await bot.add_cog(TempVoiceCog(bot))
