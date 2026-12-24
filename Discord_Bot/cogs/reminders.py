import logging
import time
import discord
from discord import app_commands
from discord.ext import commands, tasks
from cogs.utils import DURATION_HELP, parse_duration, truncate

log = logging.getLogger("bot.reminders")

MAX_REMINDERS_PER_USER = 10
MIN_REPEAT_SECONDS = 600
RETRY_SECONDS = 300

class RemindersCog(commands.Cog):
    reminders_group = app_commands.Group(
        name="reminders",
        description="See and cancel your reminders.",
        allowed_installs=app_commands.AppInstallationType(guild=True, user=True),
        allowed_contexts=app_commands.AppCommandContext(guild=True, dm_channel=True, private_channel=True)
    )

    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.reminder_check_loop.start()

    async def cog_unload(self):
        self.reminder_check_loop.cancel()

    @app_commands.command(name="remind", description="Reminds you about something later, once or repeatedly.")
    @app_commands.describe(
        duration="When, from now. E.g. 10m, 2h, 1d or 1h30m",
        message="What to remind you about",
        repeat="Repeat every so often, 10 minutes or longer. E.g. 1h or 7d"
    )
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def remind(self, interaction: discord.Interaction, duration: str, message: app_commands.Range[str, 1, 1000], repeat: str = None):
        seconds = parse_duration(duration)
        if not seconds:
            await interaction.response.send_message(f"❌ I don't understand `{duration[:50]}`. {DURATION_HELP}", ephemeral=True)
            return
        interval = parse_duration(repeat) if repeat else 0
        if repeat and (not interval or interval < MIN_REPEAT_SECONDS):
            await interaction.response.send_message(f"❌ Reminders can repeat every `{MIN_REPEAT_SECONDS // 60}m` to `365d`.", ephemeral=True)
            return

        await interaction.response.defer()
        due = int(time.time()) + seconds
        added = await self.bot.db.async_add_reminder(
            interaction.guild_id, interaction.user.id, interaction.channel_id, message, due, interval, MAX_REMINDERS_PER_USER
        )
        if not added:
            await interaction.followup.send(f"❌ You already have {MAX_REMINDERS_PER_USER} reminders. Free one up with `/reminders cancel`.")
            return
        embed = discord.Embed(
            title="⏰ Reminder Set",
            description=f"I'll remind you about: **{message}**\n<t:{due}:F> (<t:{due}:R>)",
            color=discord.Color.gold()
        )
        if interval:
            embed.description += f"\n🔁 Then again every `{repeat}`"
        await interaction.followup.send(embed=embed)

    @reminders_group.command(name="list", description="Shows your reminders.")
    async def reminders_list(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        reminders = await self.bot.db.async_get_user_reminders(interaction.user.id)
        if not reminders:
            await interaction.followup.send("ℹ️ You don't have any reminders. Set one with `/remind`.", ephemeral=True)
            return
        lines = [
            f"**#{reminder_id}** • <t:{due}:R>{' 🔁' if interval else ''}\n{truncate(message, 100)}"
            for reminder_id, message, due, interval in reminders[:20]
        ]
        embed = discord.Embed(title="⏰ Your Reminders", description="\n\n".join(lines), color=discord.Color.gold())
        embed.set_footer(text="Remove one with /reminders cancel")
        await interaction.followup.send(embed=embed, ephemeral=True)

    @reminders_group.command(name="cancel", description="Cancels one of your reminders.")
    @app_commands.describe(reminder_id="Which reminder")
    async def reminders_cancel(self, interaction: discord.Interaction, reminder_id: app_commands.Range[int, 1]):
        await interaction.response.defer(ephemeral=True)
        if await self.bot.db.async_cancel_user_reminder(reminder_id, interaction.user.id):
            await interaction.followup.send(f"🗑️ Cancelled reminder **#{reminder_id}**.", ephemeral=True)
        else:
            await interaction.followup.send(f"❌ You don't have a reminder **#{reminder_id}**. See yours with `/reminders list`.", ephemeral=True)

    @reminders_cancel.autocomplete("reminder_id")
    async def reminders_cancel_autocomplete(self, interaction: discord.Interaction, current: str):
        reminders = await self.bot.db.async_get_user_reminders(interaction.user.id)
        labels = [(f"#{reminder_id}: {message}", reminder_id) for reminder_id, message, _, _ in reminders]
        return [app_commands.Choice(name=truncate(label, 100), value=value) for label, value in labels if str(current).lower() in label.lower()][:25]

    @tasks.loop(seconds=10)
    async def reminder_check_loop(self):
        now = int(time.time())
        try:
            due_reminders = await self.bot.db.async_get_due_reminders(now)
        except Exception:
            log.exception("Could not load reminders")
            return
        for reminder in due_reminders:
            try:
                await self.handle_due(reminder, now)
            except Exception:
                log.exception("Error with reminder %s", reminder[0])

    async def handle_due(self, reminder: tuple, now: int):
        reminder_id, guild_id, user_id, channel_id, message, due, interval = reminder
        db = self.bot.db
        # Move it forward before sending, so a crash can't send it over and over
        if interval:
            await db.async_reschedule_reminder(reminder_id, due + interval * ((now - due) // interval + 1))
        else:
            await db.async_reschedule_reminder(reminder_id, now + RETRY_SECONDS)

        try:
            if not await self.deliver(guild_id, user_id, channel_id, message):
                log.info("Could not deliver reminder %s: the channel and the user's DMs are both closed", reminder_id)
        except (discord.DiscordServerError, OSError) as e:
            log.warning("Discord is unavailable, retrying reminder %s in %d minutes: %s", reminder_id, RETRY_SECONDS // 60, e)
            await db.async_reschedule_reminder(reminder_id, now + RETRY_SECONDS)
            return
        if not interval:
            await db.async_delete_reminder(reminder_id)

    async def deliver(self, guild_id: int | None, user_id: int, channel_id: int, message: str) -> bool:
        """Posts in the original channel, or by DM if that isn't possible. Raises if Discord is down."""
        embed = discord.Embed(title="⏰ Reminder!", description=message, color=discord.Color.gold())
        channel = self.bot.get_channel(channel_id) if channel_id else None
        # Muted members only get theirs by DM
        if channel and hasattr(channel, "send") and not self.bot.is_muted(guild_id, user_id):
            try:
                await channel.send(f"<@{user_id}>", embed=embed, allowed_mentions=discord.AllowedMentions(users=[discord.Object(user_id)], everyone=False, roles=False))
                return True
            except discord.DiscordServerError:
                raise
            except discord.HTTPException:
                pass
        try:
            user = self.bot.get_user(user_id) or await self.bot.fetch_user(user_id)
            await user.send(embed=embed)
            return True
        except discord.DiscordServerError:
            raise
        except discord.HTTPException:
            return False

    @reminder_check_loop.before_loop
    async def before_reminder_loop(self):
        await self.bot.wait_until_ready()

async def setup(bot):
    await bot.add_cog(RemindersCog(bot))
