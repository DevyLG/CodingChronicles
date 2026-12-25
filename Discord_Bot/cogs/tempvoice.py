import discord
from discord import app_commands
from discord.ext import commands
import asyncio
import logging
import time
from cogs.utils import SafeModal, SafeView, check_is_allowed

log = logging.getLogger("bot.tempvoice")

RENAME_WAIT_SECONDS = 8

def _check_temp_owner(interaction: discord.Interaction):
    """Returns (channel, error_msg) if user owns the temp voice channel or is bot-allowed."""
    cog = interaction.client.get_cog("tempvoice")
    if not cog or not interaction.channel:
        return None, "❌ Temporary voice system is unavailable."
    info = cog.active_temp_channels.get(interaction.channel.id)
    if not info:
        return None, "❌ This is not an active temporary voice channel."
    if info["owner_id"] != interaction.user.id and not interaction.client.is_allowed(interaction):
        return None, "❌ Only the channel owner can use these controls."
    return interaction.channel, None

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
        cog = interaction.client.get_cog("tempvoice")
        if not cog or not interaction.channel:
            await interaction.response.send_message("❌ Temporary voice system is unavailable.", ephemeral=True)
            return

        info = cog.active_temp_channels.get(interaction.channel.id)
        if not info:
            await interaction.response.send_message("❌ This is not an active temporary voice channel.", ephemeral=True)
            return

        if info["owner_id"] == interaction.user.id:
            await interaction.response.send_message("👑 You already own this voice channel!", ephemeral=True)
            return

        if not isinstance(interaction.channel, discord.VoiceChannel) or interaction.user not in interaction.channel.members:
            await interaction.response.send_message("❌ You must be connected to this voice channel to claim it.", ephemeral=True)
            return

        if any(m.id == info["owner_id"] for m in interaction.channel.members):
            await interaction.response.send_message("❌ The current owner is still inside this voice channel.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        previous_owner_id = info["owner_id"]
        info["owner_id"] = interaction.user.id
        await interaction.client.db.async_update_temp_voice_owner(interaction.channel.id, interaction.user.id)
        try:
            await interaction.channel.set_permissions(
                interaction.user,
                manage_channels=True,
                connect=True,
                move_members=True,
                reason="TempVoice channel claimed"
            )
            # Take the previous owner's channel permissions away
            for target in list(interaction.channel.overwrites):
                if target.id == previous_owner_id and isinstance(target, discord.Member):
                    await interaction.channel.set_permissions(target, overwrite=None, reason="TempVoice channel claimed by someone else")
        except discord.HTTPException as e:
            log.error(f"Error updating permissions after claim: {e}")
        await interaction.followup.send(f"👑 You are now the owner of **{interaction.channel.name}**!", ephemeral=True)

@app_commands.allowed_installs(guilds=True, users=False)
@app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
class TempVoiceCog(commands.GroupCog, name="tempvoice", description="Voice channels that are created when you need them."):
    def __init__(self, bot):
        self.bot = bot
        self.active_temp_channels = {}
        self.user_cooldowns: dict[int, float] = {}

    async def cog_load(self):
        try:
            voices = await self.bot.db.async_get_all_temp_voices()
            self.active_temp_channels = {row[0]: {"guild_id": row[1], "owner_id": row[2]} for row in voices}
            
            # Kept in a variable because Python may otherwise drop a running task
            self.cleanup_task = asyncio.create_task(self.cleanup_orphaned_channels())
        except Exception as e:
            log.error(f"Error in cog_load: {e}")

    async def cleanup_orphaned_channels(self):
        await self.bot.wait_until_ready()
        
        log.info("Starting temporary voice channel cleanup...")
        for channel_id, info in list(self.active_temp_channels.items()):
            channel = self.bot.get_channel(channel_id)
            if not channel:
                # Already manually deleted, clean from DB
                await self.bot.db.async_delete_temp_voice(channel_id)
                self.active_temp_channels.pop(channel_id, None)
                log.info(f"Cleaned up deleted channel ID {channel_id} from database.")
                continue
            
            try:
                if len(channel.members) == 0:
                    await channel.delete(reason="Temporary voice channel cleanup on startup.")
                    await self.bot.db.async_delete_temp_voice(channel_id)
                    self.active_temp_channels.pop(channel_id, None)
                    log.info(f"Deleted empty channel {channel.name} ({channel_id}) on startup.")
            except discord.HTTPException as e:
                log.error(f"Failed to delete channel {channel_id}: {e}")

    @app_commands.command(name="setup", description="Makes a voice channel that gives everyone who joins it their own channel.")
    @app_commands.describe(channel="The voice channel people join to get their own")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def setup_tempvoice(self, interaction: discord.Interaction, channel: discord.VoiceChannel):
        await self.bot.db.async_add_temp_generator(channel.id, interaction.guild.id)
        self.bot.temp_generators.add(channel.id)
        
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

        await self.bot.db.async_remove_temp_generator(channel.id)
        self.bot.temp_generators.discard(channel.id)
        
        embed = discord.Embed(
            title="🔊 Temp Voice Removed",
            description=f"{channel.mention} is a normal voice channel again.",
            color=discord.Color.red()
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState):
        # 1. Leave voice channel (always handled, even if the join below is on cooldown)
        if before.channel and before.channel.id in self.active_temp_channels and before.channel != after.channel:
            await self.delete_if_empty(before.channel)

        # 2. Join voice generator channel
        if after.channel and after.channel.id in self.bot.temp_generators:
            now = time.monotonic()
            if now - self.user_cooldowns.get(member.id, 0.0) < 10.0:
                return
            self.user_cooldowns[member.id] = now

            generator_channel = after.channel
            guild = member.guild
            
            channel_name = f"🔊 {member.display_name}'s Lobby"[:100]
            
            new_channel = None
            try:
                new_channel = await self.create_lobby(guild, member, channel_name, generator_channel.category)

                self.active_temp_channels[new_channel.id] = {"guild_id": guild.id, "owner_id": member.id}
                await self.bot.db.async_add_temp_voice(new_channel.id, guild.id, member.id)

                await member.move_to(new_channel)
                
                panel_embed = discord.Embed(
                    title="🔊 Temporary Voice Lobby",
                    description=(
                        f"Welcome {member.mention}! You own this temporary voice channel.\n\n"
                        "• Use the buttons below to **Lock/Unlock**, set a **User Limit**, or **Rename** your lobby.\n"
                        "• This channel will be automatically deleted when everyone leaves."
                    ),
                    color=discord.Color.blurple()
                )
                await new_channel.send(embed=panel_embed, view=TempVoiceControlView())
                
            except discord.HTTPException as e:
                log.error(f"Error creating temp voice channel: {e}")
                if new_channel and len(new_channel.members) == 0:
                    self.active_temp_channels.pop(new_channel.id, None)
                    await self.bot.db.async_delete_temp_voice(new_channel.id)
                    try:
                        await new_channel.delete(reason="Cleanup failed temp voice channel.")
                    except discord.HTTPException:
                        pass

    async def create_lobby(self, guild: discord.Guild, owner: discord.Member, name: str, category: discord.CategoryChannel | None) -> discord.VoiceChannel:
        """Creates a lobby with its category's permissions, so lobbies in private categories stay private."""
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

    async def delete_if_empty(self, channel: discord.VoiceChannel):
        if len(channel.members) > 0:
            return
        try:
            await channel.delete(reason="Temporary voice channel empty.")
        except discord.NotFound:
            pass  # Already deleted by hand
        except discord.HTTPException as e:
            log.error(f"Error deleting empty voice channel: {e}")
            return
        self.active_temp_channels.pop(channel.id, None)
        await self.bot.db.async_delete_temp_voice(channel.id)

async def setup(bot):
    await bot.add_cog(TempVoiceCog(bot))
