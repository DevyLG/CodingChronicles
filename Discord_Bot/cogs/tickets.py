import asyncio
import io
import logging
import discord
from discord import app_commands
from discord.ext import commands
from cogs.utils import SafeView, check_is_allowed, respond, truncate

log = logging.getLogger("bot.tickets")

TICKET_ACCESS = discord.PermissionOverwrite(
    view_channel=True, send_messages=True, embed_links=True, attach_files=True, read_message_history=True
)

class TicketWelcomeView(SafeView):
    """Buttons on every ticket. The custom IDs must stay the same for old tickets to keep working."""
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Close Ticket", style=discord.ButtonStyle.danger, emoji="🔒", custom_id="ticket_welcome_close")
    async def btn_close(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.client.get_cog("ticket").execute_close(interaction)

    @discord.ui.button(label="Delete Ticket", style=discord.ButtonStyle.secondary, emoji="❌", custom_id="ticket_welcome_delete")
    async def btn_delete(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.client.get_cog("ticket").execute_delete(interaction)

@app_commands.allowed_installs(guilds=True, users=False)
@app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
class TicketsCog(commands.GroupCog, name="ticket", description="Private support tickets."):
    def __init__(self, bot):
        self.bot = bot
        self.opening: set[tuple[int, int]] = set()
        self.closing: set[int] = set()

    def is_ticket_staff(self, interaction: discord.Interaction) -> bool:
        if self.bot.is_allowed(interaction):
            return True
        staff_roles = self.bot.ticket_staff_roles.get(interaction.guild_id, ())
        return any(role.id in staff_roles for role in getattr(interaction.user, "roles", ()))

    # --- Closing ---

    async def execute_close(self, interaction: discord.Interaction):
        """Saves a transcript to the log channel, then deletes the ticket."""
        db = self.bot.db
        channel_id = interaction.channel_id
        if not await db.async_is_ticket_channel(channel_id):
            await respond(interaction, "❌ This isn't a ticket channel.")
            return
        if not self.is_ticket_staff(interaction) and await db.async_get_user_ticket(interaction.guild_id, interaction.user.id) != channel_id:
            await respond(interaction, "❌ Only support staff and the person who opened this ticket can close it.")
            return
        if channel_id in self.closing:
            await respond(interaction, "⏳ This ticket is already being closed.")
            return

        self.closing.add(channel_id)
        try:
            await interaction.response.defer()
            await self.close_with_transcript(interaction)
        finally:
            self.closing.discard(channel_id)

    async def close_with_transcript(self, interaction: discord.Interaction):
        channel = interaction.channel
        # Never delete the ticket unless its transcript has somewhere to go
        log_channel = self.bot.get_log_channel(interaction.guild)
        if not log_channel:
            await interaction.followup.send(
                "⚠️ **Ticket not closed**: there is no log channel to save the transcript to. "
                "Staff can set one with `/setlogchannel` and close again, or use `/ticket delete` to remove it without a transcript."
            )
            return

        lines = []
        async for message in channel.history(limit=None, oldest_first=True):
            line = f"[{message.created_at:%Y-%m-%d %H:%M:%S}] {message.author} ({message.author.id}): {message.content}"
            if message.attachments:
                line += f" (Attachments: {', '.join(a.url for a in message.attachments)})"
            lines.append(line)
        transcript = discord.File(io.BytesIO("\n".join(lines).encode("utf-8")), filename=f"transcript-{channel.name}.txt")

        embed = discord.Embed(title="🎟️ Ticket Closed", color=discord.Color.red(), timestamp=discord.utils.utcnow())
        embed.add_field(name="Ticket", value=channel.name)
        embed.add_field(name="Closed By", value=f"{interaction.user.mention} ({interaction.user})")
        try:
            await log_channel.send(embed=embed, file=transcript)
        except Exception as e:
            log.warning("Could not save the transcript of %s: %s", channel.name, e)
            await interaction.followup.send(
                f"⚠️ **Ticket not closed**: the transcript could not be posted to {log_channel.mention}. "
                "Staff should check my permissions there and close again, or use `/ticket delete` to remove it without a transcript."
            )
            return

        await interaction.followup.send("🔒 **Ticket closed.** The transcript is saved. This channel will be deleted in 5 seconds.")
        await asyncio.sleep(5)
        await self.remove_channel(interaction, "closed")

    async def execute_delete(self, interaction: discord.Interaction):
        """Deletes the ticket without a transcript."""
        if not await self.bot.db.async_is_ticket_channel(interaction.channel_id):
            await respond(interaction, "❌ This isn't a ticket channel.")
            return
        if not self.is_ticket_staff(interaction):
            await respond(interaction, "❌ Only support staff can delete a ticket without saving a transcript.")
            return
        await interaction.response.send_message("❌ Deleting this ticket...")
        await self.remove_channel(interaction, "deleted")

    async def remove_channel(self, interaction: discord.Interaction, verb: str):
        try:
            await interaction.channel.delete(reason=f"Ticket {verb} by {interaction.user}")
        except discord.NotFound:
            pass
        except discord.HTTPException as e:
            # Still a ticket, so it can be closed again once the permission is fixed
            log.warning("Could not delete ticket %s: %s", interaction.channel.name, e)
            await respond(interaction, "⚠️ I couldn't delete this channel. Give me the **Manage Channels** permission and try again.")
            return
        await self.bot.db.async_delete_ticket(interaction.channel_id)

    # --- Commands ---

    @app_commands.command(name="open", description="Opens a private ticket to talk to staff.")
    @app_commands.describe(topic="What you need help with")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    async def open_ticket(self, interaction: discord.Interaction, topic: app_commands.Range[str, 1, 1000] = None):
        key = (interaction.guild_id, interaction.user.id)
        if key in self.opening:
            await interaction.response.send_message("⏳ Your ticket is already being opened.", ephemeral=True)
            return
        self.opening.add(key)
        try:
            await interaction.response.defer(ephemeral=True)
            await interaction.followup.send(await self.create_ticket(interaction, topic), ephemeral=True)
        finally:
            self.opening.discard(key)

    async def create_ticket(self, interaction: discord.Interaction, topic: str | None) -> str:
        """Creates the ticket channel and returns what to tell the user."""
        guild, user, db = interaction.guild, interaction.user, self.bot.db

        existing_id = await db.async_get_user_ticket(guild.id, user.id)
        if existing_id:
            existing = guild.get_channel(existing_id)
            if existing:
                return f"❌ You already have an open ticket: {existing.mention}"
            await db.async_delete_ticket(existing_id)  # Its channel was deleted while the bot was offline

        staff_roles = [role for role_id in self.bot.ticket_staff_roles.get(guild.id, ()) if (role := guild.get_role(role_id))]
        if not staff_roles:
            return "❌ This server hasn't set up tickets yet. Ask an admin to choose the support staff with `/ticket config_role`."

        overwrites = {target: TICKET_ACCESS for target in (user, guild.me, *staff_roles)}
        overwrites[guild.default_role] = discord.PermissionOverwrite(view_channel=False)
        name = "".join(c for c in user.name if c.isalnum() or c in "-_").lower() or user.id
        try:
            channel = await guild.create_text_channel(name=f"ticket-{name}", overwrites=overwrites, reason=f"Ticket opened by {user}")
        except discord.HTTPException as e:
            log.warning("Could not create a ticket channel in %s: %s", guild.name, e)
            return "❌ I couldn't create your ticket. Ask staff to check my **Manage Channels** and **Manage Roles** permissions."
        await db.async_create_ticket(channel.id, guild.id, user.id)

        embed = discord.Embed(
            title=truncate(f"🎟️ {user.display_name}'s Ticket", 256),
            description=f"**Topic**: {topic or 'General support'}\n\nStaff will be with you soon. Close the ticket when you're done.",
            color=discord.Color.blue()
        )
        embed.set_thumbnail(url=user.display_avatar.url)
        await channel.send(content=user.mention, embed=embed, view=TicketWelcomeView(), allowed_mentions=discord.AllowedMentions(users=[user]))
        return f"✅ Your ticket is open: {channel.mention}"

    @app_commands.command(name="close", description="Closes this ticket and saves a transcript for staff.")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    async def close_ticket(self, interaction: discord.Interaction):
        await self.execute_close(interaction)

    @app_commands.command(name="delete", description="Deletes this ticket without saving a transcript (staff only).")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    async def delete_ticket(self, interaction: discord.Interaction):
        await self.execute_delete(interaction)

    @app_commands.command(name="config_role", description="Chooses which roles can see and answer tickets.")
    @app_commands.describe(action="What to do", role="The staff role to add or remove")
    @app_commands.choices(action=[
        app_commands.Choice(name="Add", value="add"),
        app_commands.Choice(name="Remove", value="remove"),
        app_commands.Choice(name="Show current roles", value="list")
    ])
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def config_role(self, interaction: discord.Interaction, action: str, role: discord.Role = None):
        guild_id = interaction.guild_id
        if action == "list":
            roles = ", ".join(f"<@&{role_id}>" for role_id in self.bot.ticket_staff_roles.get(guild_id, ()))
            reply = f"📋 Support staff: {roles}" if roles else "ℹ️ There are no support staff roles yet, so nobody can open tickets."
        elif not role:
            reply = "❌ Choose which role to add or remove."
        elif action == "add" and role.is_default():
            reply = "❌ That would let everyone read every ticket."
        elif action == "add":
            await self.bot.add_to("ticket_staff_roles", guild_id, role.id)
            reply = f"✅ {role.mention} can see and answer new tickets."
        elif await self.bot.remove_from("ticket_staff_roles", guild_id, role.id):
            reply = f"✅ {role.mention} won't see new tickets. They can still see ones that are already open."
        else:
            reply = f"❌ {role.mention} isn't a support staff role."
        await interaction.response.send_message(truncate(reply, 2000), ephemeral=True)

async def setup(bot):
    await bot.add_cog(TicketsCog(bot))
