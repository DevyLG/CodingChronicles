import asyncio
import logging
import random
import time
import discord
from discord import app_commands
from discord.ext import commands, tasks
from cogs.logs import log_mod_action
from cogs.utils import DURATION_HELP, SafeView, check_is_allowed, parse_color, parse_duration, truncate
from db_manager import Giveaway

log = logging.getLogger("bot.giveaways")

FOOTER_UPDATE_SECONDS = 5
GIVE_UP_ON_SERVER = 7 * 86400
GIVE_UP_ON_ANNOUNCING = 86400
WINNERS_ONLY = discord.AllowedMentions(everyone=False, roles=False)  # A prize's name can't ping anyone else

class GiveawayButton(discord.ui.Button):
    def __init__(self, giveaway_id: int):
        super().__init__(label="Enter Giveaway", emoji="🎉", style=discord.ButtonStyle.blurple, custom_id=f"giveaway_enter:{giveaway_id}")
        self.giveaway_id = giveaway_id

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        db = interaction.client.db
        required_role_id = await db.async_get_giveaway_requirement(self.giveaway_id)
        role = interaction.guild.get_role(required_role_id) if required_role_id else None
        if role and role not in interaction.user.roles:
            await interaction.followup.send(f"❌ You need the **{role.name}** role to enter this giveaway.", ephemeral=True)
            return

        result = await db.async_toggle_giveaway_entry(self.giveaway_id, interaction.user.id)
        if result is None:
            await interaction.followup.send("⌛ This giveaway has ended.", ephemeral=True)
            return
        entered, total = result
        await interaction.followup.send("🎉 You're in! Click again to leave." if entered else "↩️ You left the giveaway.", ephemeral=True)

        cog = interaction.client.get_cog("GiveawaysCog")
        if cog:
            cog.schedule_footer_update(self.giveaway_id, interaction.message, total)

class GiveawayView(SafeView):
    def __init__(self, giveaway_id: int):
        super().__init__(timeout=None)
        self.add_item(GiveawayButton(giveaway_id))

class GiveawaysCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.footer_totals: dict[int, int] = {}
        self.footer_tasks: dict[int, asyncio.Task] = {}

    async def cog_load(self):
        self.giveaway_check_loop.start()

    async def cog_unload(self):
        self.giveaway_check_loop.cancel()
        for task in self.footer_tasks.values():
            task.cancel()

    # --- Live entry count ---

    def schedule_footer_update(self, giveaway_id: int, message: discord.Message, total: int):
        """Shows the entry count soon, editing at most once every few seconds however many people click."""
        self.footer_totals[giveaway_id] = total
        if giveaway_id not in self.footer_tasks:
            self.footer_tasks[giveaway_id] = asyncio.create_task(self.update_footer(giveaway_id, message))

    async def update_footer(self, giveaway_id: int, message: discord.Message):
        try:
            # Repeats if someone clicked during the edit, or their entry wouldn't show
            while giveaway_id in self.footer_totals:
                await asyncio.sleep(FOOTER_UPDATE_SECONDS)
                total = self.footer_totals.pop(giveaway_id)
                if message.embeds:
                    embed = message.embeds[0]
                    embed.set_footer(text=f"Entries: {total}")
                    await message.edit(embed=embed)
        except discord.HTTPException as e:
            log.warning("Could not update the entry count of giveaway %s: %s", giveaway_id, e)
        finally:
            self.footer_tasks.pop(giveaway_id, None)

    # --- Commands ---

    @app_commands.command(name="giveaway", description="Starts a giveaway.")
    @app_commands.describe(
        duration="How long it runs, e.g. 30m, 2h, 1d or 1d12h",
        winners="How many people win",
        prize="What they win",
        channel="Where to post it (this channel if left empty)",
        required_role="Only people with this role can enter",
        color="A hex color like #FF5733, or a name like red"
    )
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def giveaway(
        self,
        interaction: discord.Interaction,
        duration: str,
        winners: app_commands.Range[int, 1, 20],
        prize: app_commands.Range[str, 1, 200],
        channel: discord.TextChannel = None,
        required_role: discord.Role = None,
        color: str = None
    ):
        seconds = parse_duration(duration)
        if not seconds:
            await interaction.response.send_message(f"❌ I don't understand `{duration[:50]}`. {DURATION_HELP}", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        channel = channel or interaction.channel
        end_time = int(time.time()) + seconds
        description = (
            f"**Prize**: **{prize}**\n\n**Ends**: <t:{end_time}:F> (<t:{end_time}:R>)\n"
            f"**Hosted by**: {interaction.user.mention}\n**Winners**: {winners}"
        )
        if required_role:
            description += f"\n\n🔒 Only people with {required_role.mention} can enter."
        embed = discord.Embed(title="🎉 GIVEAWAY 🎉", description=description, color=parse_color(color, discord.Color.blurple()))
        embed.set_footer(text="Entries: 0")

        db = self.bot.db
        giveaway_id = await db.async_create_giveaway(
            interaction.guild_id, channel.id, 0, prize, winners, end_time, required_role.id if required_role else None
        )
        try:
            message = await channel.send(embed=embed, view=GiveawayView(giveaway_id))
        except discord.HTTPException as e:
            # Remove the half-created giveaway so it doesn't "end" later
            await db.async_delete_giveaway(giveaway_id)
            await interaction.followup.send(f"❌ I couldn't post the giveaway in {channel.mention}: {e}", ephemeral=True)
            return
        await db.async_update_giveaway_message(giveaway_id, message.id)
        self.bot.tracked_messages.add(message.id)
        await interaction.followup.send(f"✅ Giveaway started: {message.jump_url}\nEnd it early with `/giveaway_end`.", ephemeral=True)

    @app_commands.command(name="giveaway_end", description="Ends a giveaway now and picks the winners.")
    @app_commands.describe(giveaway="Which giveaway to end")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def giveaway_end(self, interaction: discord.Interaction, giveaway: int):
        await interaction.response.defer(ephemeral=True)
        row = await self.bot.db.async_get_giveaway(giveaway, interaction.guild_id)
        if not row or not row.active:
            await interaction.followup.send("❌ That giveaway isn't running. Pick one from the list that pops up.", ephemeral=True)
            return
        if await self.finish_giveaway(row, int(time.time())):
            await interaction.followup.send(f"✅ Ended the giveaway for **{row.prize}**.", ephemeral=True)
            await log_mod_action(interaction, "🎉 Giveaway Ended Early", Prize=row.prize)
        else:
            await interaction.followup.send("⚠️ The giveaway is over, but I couldn't announce the winners. Check my permissions in that channel.", ephemeral=True)

    @app_commands.command(name="giveaway_reroll", description="Picks new winners for a giveaway that has ended.")
    @app_commands.describe(giveaway="Which giveaway", winners="How many new winners to pick")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def giveaway_reroll(self, interaction: discord.Interaction, giveaway: int, winners: app_commands.Range[int, 1, 20] = 1):
        await interaction.response.defer(ephemeral=True)
        db = self.bot.db
        row = await db.async_get_giveaway(giveaway, interaction.guild_id)
        if not row or row.active:
            await interaction.followup.send("❌ That giveaway hasn't ended. Pick one from the list that pops up.", ephemeral=True)
            return
        prize, earlier = row.prize, row.winners
        entries = await db.async_get_giveaway_entries(giveaway)
        picked = self.pick_winners(interaction.guild, [user_id for user_id in entries if user_id not in earlier], winners)
        channel = interaction.guild.get_channel_or_thread(row.channel_id)
        if not picked or not channel:
            await interaction.followup.send("❌ Nobody else entered who is still in the server." if channel else "❌ The giveaway's channel was deleted.", ephemeral=True)
            return
        mentions = ", ".join(f"<@{user_id}>" for user_id in picked)
        await channel.send(f"🎉 **New winner{'s' if len(picked) > 1 else ''}**: {mentions}! You won **{prize}**!", allowed_mentions=WINNERS_ONLY)
        await db.async_save_giveaway_winners(giveaway, earlier + picked)
        await interaction.followup.send(f"✅ Rerolled **{prize}**: {mentions}", ephemeral=True)
        await log_mod_action(interaction, "🎉 Giveaway Rerolled", Prize=prize, New_Winners=mentions)

    async def giveaway_choices(self, interaction: discord.Interaction, current: str, active: bool):
        if not self.bot.is_allowed(interaction):
            return []
        rows = await self.bot.db.async_list_giveaways(interaction.guild_id, active)
        return [
            app_commands.Choice(name=truncate(f"#{giveaway_id}: {prize}", 100), value=giveaway_id)
            for giveaway_id, prize in rows if str(current).lower() in f"#{giveaway_id}: {prize}".lower()
        ]

    @giveaway_end.autocomplete("giveaway")
    async def giveaway_end_autocomplete(self, interaction: discord.Interaction, current: str):
        return await self.giveaway_choices(interaction, current, active=True)

    @giveaway_reroll.autocomplete("giveaway")
    async def giveaway_reroll_autocomplete(self, interaction: discord.Interaction, current: str):
        return await self.giveaway_choices(interaction, current, active=False)

    # --- Ending ---

    @tasks.loop(seconds=10)
    async def giveaway_check_loop(self):
        try:
            active_giveaways = await self.bot.db.async_load_active_giveaways()
        except Exception:
            log.exception("Could not load giveaways")
            return
        now = int(time.time())
        for giveaway in active_giveaways:
            if giveaway.end_time > now:
                continue
            try:
                await self.finish_giveaway(giveaway, now)
            except Exception:
                log.exception("Error ending giveaway %s", giveaway.giveaway_id)

    @giveaway_check_loop.before_loop
    async def before_giveaway_check(self):
        await self.bot.wait_until_ready()

    def pick_winners(self, guild: discord.Guild, entries: list[int], count: int) -> list[int]:
        """Draws from the entrants who are still in the server."""
        if guild.chunked:
            entries = [user_id for user_id in entries if guild.get_member(user_id)]
        return random.sample(entries, k=min(len(entries), count))

    async def finish_giveaway(self, giveaway: Giveaway, now: int) -> bool:
        """Picks and announces winners, retrying later if Discord is temporarily unavailable. Returns whether it was announced."""
        giveaway_id, prize, end_time = giveaway.giveaway_id, giveaway.prize, giveaway.end_time
        db = self.bot.db

        guild = self.bot.get_guild(giveaway.guild_id)
        if not guild or guild.unavailable:
            # Probably an outage; give up only once it has clearly been removed from the server
            if now - end_time > GIVE_UP_ON_SERVER:
                await db.async_end_giveaway(giveaway_id)
            return False

        # Marked as ended first so neither a crash nor /giveaway_end can announce two sets of winners
        if not await db.async_end_giveaway(giveaway_id):
            return False

        channel = guild.get_channel_or_thread(giveaway.channel_id)
        if not channel:
            return False

        entries = await db.async_get_giveaway_entries(giveaway_id)
        winners = self.pick_winners(guild, entries, giveaway.winner_count)
        if winners:
            mentions = ", ".join(f"<@{user_id}>" for user_id in winners)
            result = f"**Prize**: **{prize}**\n\n**Winner(s)**: {mentions}\n**Entries**: {len(entries)}"
            announcement = f"🎉 **Congratulations** {mentions}! You won **{prize}**!"
            color = discord.Color.gold()
        else:
            problem = "everyone who entered has left the server" if entries else "nobody entered"
            result = f"**Prize**: **{prize}**\n\nNo winner: {problem}."
            announcement = f"😢 The giveaway for **{prize}** ended, but {problem}."
            color = discord.Color.red()

        # The announcement and the original message are updated independently: one failing must not stop the other
        delivered = temporary_failure = False
        try:
            await channel.send(announcement, allowed_mentions=WINNERS_ONLY)
            delivered = True
        except Exception as e:
            temporary_failure = isinstance(e, (discord.DiscordServerError, OSError, asyncio.TimeoutError))
            log.warning("Could not announce giveaway %s: %s", giveaway_id, e)

        # A late entry-count update would bring the old message back
        if task := self.footer_tasks.pop(giveaway_id, None):
            task.cancel()
        try:
            message = await channel.fetch_message(giveaway.message_id)
            embed = message.embeds[0] if message.embeds else discord.Embed()
            embed.title = "🎉 GIVEAWAY ENDED 🎉"
            embed.description = result
            embed.color = color
            embed.set_footer(text=f"Entries: {len(entries)}")
            await message.edit(embed=embed, view=None)
            delivered = True
        except Exception as e:
            log.warning("Could not update ended giveaway %s: %s", giveaway_id, e)

        if not delivered and temporary_failure and now - end_time < GIVE_UP_ON_ANNOUNCING:
            await db.async_reactivate_giveaway(giveaway_id)
        else:
            await db.async_save_giveaway_winners(giveaway_id, winners)
        return delivered

async def setup(bot):
    await bot.add_cog(GiveawaysCog(bot))
