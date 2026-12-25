import datetime
import logging
import re
import time
from collections import deque
import discord
from discord import app_commands
from discord.ext import commands, tasks
from cogs.utils import apply_timeout, check_is_allowed, is_exempt, log_mod_action, send_log, truncate, try_send, user_label

log = logging.getLogger("bot.antispam")

# A member is spamming when they reach any of these
FLOOD_MESSAGES, FLOOD_SECONDS = 7, 5   # Many messages in a row
REPEAT_MESSAGES = 5                    # The same message again and again...
REPEAT_CHANNELS = 3                    # ...or in several channels, which is what hacked accounts do
MAX_MENTIONS = 8                       # Different people and roles pinged in one message
REMEMBER_SECONDS = 30                  # How far back repeated messages count
SHORT_MESSAGE = 10                     # Shorter ones, like "hello", may be posted in several channels

TIMEOUT = datetime.timedelta(hours=1)
CLEANUP_SECONDS = 15                   # Messages already on their way when someone is caught are deleted too

RAID_JOINS, RAID_SECONDS = 10, 60
RAID_PAUSE = datetime.timedelta(hours=1)
RAID_COOLDOWN = 600

INVITE = re.compile(r"(?:discord(?:app)?\.com/invite|discord\.gg)/([a-z0-9-]+)", re.IGNORECASE)

def message_key(message: discord.Message) -> str:
    """Identifies messages with the same text and attachments."""
    files = [f"{file.filename}:{file.size}" for file in message.attachments]
    return "\n".join([" ".join(message.content.lower().split()), *files]).strip()

def find_spam(message: discord.Message, recent: list[tuple[float, str, discord.Message]], now: float) -> str | None:
    """Why this message is spam, or None. recent holds the member's latest messages, including this one."""
    mentions = len({user.id for user in message.mentions}) + len(message.role_mentions)
    if mentions >= MAX_MENTIONS:
        return f"Pinged {mentions} people or roles in one message"
    key = message_key(message)
    if key:
        same = [m for _, k, m in recent if k == key]
        channels = len({m.channel.id for m in same})
        if channels >= REPEAT_CHANNELS and (message.attachments or len(key) >= SHORT_MESSAGE):
            return f"Posted the same message in {channels} channels. Their account may be hacked"
        if len(same) >= REPEAT_MESSAGES:
            return f"Posted the same message {len(same)} times"
    if sum(now - sent <= FLOOD_SECONDS for sent, _, _ in recent) >= FLOOD_MESSAGES:
        return f"Sent {FLOOD_MESSAGES} messages within {FLOOD_SECONDS} seconds"
    return None

class AntiSpamCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.recent: dict[tuple[int, int], deque] = {}   # {(guild, user): (time, key, message), ...}
        self.caught: dict[tuple[int, int], float] = {}   # When someone was last caught
        self.joins: dict[int, deque] = {}                # {guild: (time, member), ...}
        self.raids: dict[int, float] = {}                # When a raid was last noticed
        self.invites: dict[str, int | None] = {}         # {invite code: server it leads to}

    async def cog_load(self):
        self.forget_loop.start()

    async def cog_unload(self):
        self.forget_loop.cancel()

    @tasks.loop(minutes=1)
    async def forget_loop(self):
        """Keeps memory small by dropping members who went quiet."""
        now = time.monotonic()
        self.recent = {key: sent for key, sent in self.recent.items() if now - sent[-1][0] <= REMEMBER_SECONDS}
        self.caught = {key: when for key, when in self.caught.items() if now - when <= CLEANUP_SECONDS}
        self.joins = {guild_id: joined for guild_id, joined in self.joins.items() if now - joined[-1][0] <= RAID_SECONDS}
        if len(self.invites) > 1000:
            self.invites.clear()

    @forget_loop.before_loop
    async def before_forget_loop(self):
        await self.bot.wait_until_ready()

    # --- Command ---

    @app_commands.command(name="antispam", description="Times out spammers and pauses invites during raids (on/off).")
    @app_commands.describe(
        state="Turn protection on or off",
        block_invites="Also delete invite links to other servers. Stays as it was if left empty"
    )
    @app_commands.choices(state=[
        app_commands.Choice(name="On", value="on"),
        app_commands.Choice(name="Off", value="off")
    ])
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def antispam(self, interaction: discord.Interaction, state: str, block_invites: bool = None):
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild
        enabled = state == "on"
        await self.bot.set_flag("antispam_guilds", guild.id, enabled)
        if block_invites is not None:
            await self.bot.set_flag("invite_block_guilds", guild.id, block_invites)
        invites_blocked = guild.id in self.bot.invite_block_guilds

        if not enabled:
            await interaction.followup.send("🚨 Spam and raid protection is **off**.", ephemeral=True)
        else:
            lines = [
                "🚨 Spam and raid protection is **on**.",
                "• **Spam:** flooding, repeated messages and mass pings are deleted, and the member is timed out for 1 hour. `/unmute` lifts it.",
                f"• **Raids:** if {RAID_JOINS} people join within a minute, new invites are paused for 1 hour.",
                f"• **Invites to other servers:** {'deleted' if invites_blocked else 'allowed. Add `block_invites:True` to delete them'}.",
                "Anyone who can manage messages is ignored, and so are the roles and channels in `/filter exemptions`."
            ]
            needed = {"moderate_members": "Time Out Members", "manage_messages": "Manage Messages", "manage_guild": "Manage Server"}
            missing = [f"**{label}**" for name, label in needed.items() if not getattr(guild.me.guild_permissions, name)]
            if missing:
                lines.append(f"⚠️ I still need these permissions: {', '.join(missing)}.")
            if not self.bot.get_log_channel(guild):
                lines.append("⚠️ There is no log channel, so you won't be told about spam or raids. Set one with `/setlogchannel`.")
            await interaction.followup.send("\n".join(lines), ephemeral=True)
        await log_mod_action(interaction, "🚨 Spam Protection Changed", Protection="On" if enabled else "Off", Invite_Links="Deleted" if invites_blocked else "Allowed")

    # --- Spam ---

    def is_ignored(self, message: discord.Message) -> bool:
        guild, author = message.guild, message.author
        if author.bot or not isinstance(author, discord.Member) or message.is_system():
            return True
        # The honeypot and mutes deal with these themselves
        if message.channel.id == self.bot.honeypot_channels.get(guild.id) or self.bot.is_muted(guild.id, author.id):
            return True
        is_staff = author.id in (self.bot.dev_id, guild.owner_id) or author.guild_permissions.manage_messages or self.bot.has("bot_admins", guild.id, author.id)
        return is_staff or is_exempt(self.bot, message)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if not message.guild or message.guild.id not in self.bot.antispam_guilds or self.is_ignored(message):
            return
        now = time.monotonic()
        key = (message.guild.id, message.author.id)
        if now - self.caught.get(key, -CLEANUP_SECONDS) < CLEANUP_SECONDS:
            await self.delete([message])
            return

        recent = self.recent.setdefault(key, deque(maxlen=50))
        recent.append((now, message_key(message), message))
        while now - recent[0][0] > REMEMBER_SECONDS:
            recent.popleft()
        reason = find_spam(message, list(recent), now)
        if reason:
            self.caught[key] = now
            del self.recent[key]
            await self.punish(message.author, [m for _, _, m in recent], reason)
        elif message.guild.id in self.bot.invite_block_guilds:
            await self.check_invites(message)

    @commands.Cog.listener()
    async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent):
        """Catches invites that are added to a message after it was sent."""
        message = payload.message
        if not message.guild or message.guild.id not in self.bot.antispam_guilds or message.guild.id not in self.bot.invite_block_guilds:
            return
        # Link previews and pins also raise this event; only real edits set edited_at
        if message.edited_at is None or (payload.cached_message and payload.cached_message.content == message.content):
            return
        if not self.is_ignored(message):
            await self.check_invites(message)

    async def delete(self, messages: list[discord.Message]) -> bool:
        """Returns False if any message couldn't be deleted."""
        by_channel = {}
        for message in messages:
            by_channel.setdefault(message.channel, []).append(message)
        success = True
        for channel, found in by_channel.items():
            try:
                await channel.delete_messages(found, reason="Spam protection")
            except discord.NotFound:
                pass  # Already deleted, e.g. by the word filter
            except discord.HTTPException as e:
                success = False
                log.warning("Could not delete spam in #%s in %s: %s", channel, channel.guild.name, e)
        return success

    async def punish(self, member: discord.Member, messages: list[discord.Message], reason: str):
        until = discord.utils.utcnow() + TIMEOUT
        # First, so they can't keep going while their messages are being deleted
        timed_out = await apply_timeout(member, until, f"Spam protection: {reason}")
        deleted = await self.delete(messages)
        await self.bot.db.async_add_warning(member.guild.id, member.id, self.bot.user.id, f"Auto-Mod: {reason}")
        if timed_out:
            await try_send(member, embed=discord.Embed(
                title="🚨 Timed Out for Spam",
                description=(
                    f"You can't talk in **{member.guild.name}** until {discord.utils.format_dt(until, 't')}.\n**Reason:** {reason}.\n\n"
                    "If you didn't send those messages, someone else has access to your account: change your Discord password now."
                ),
                color=discord.Color.red()
            ))

        embed = discord.Embed(title="🚨 Spam Stopped" if timed_out else "🚨 Spam Detected", color=discord.Color.red(), timestamp=discord.utils.utcnow())
        embed.add_field(name="User", value=user_label(member), inline=False)
        embed.add_field(name="Reason", value=reason, inline=False)
        embed.add_field(name="Channels", value=truncate(", ".join({m.channel.mention: None for m in messages}), 1024), inline=False)
        embed.add_field(name="Last Message", value=truncate(messages[-1].content or "(no text)", 1024), inline=False)
        embed.add_field(
            name="Result",
            value=f"✅ Timed out until {discord.utils.format_dt(until, 't')}. Use `/unmute` if this was a mistake." if timed_out
            else "❌ I couldn't time them out. Check my **Time Out Members** permission and role position.",
            inline=False
        )
        if not deleted:
            embed.add_field(name="⚠️ Not everything was deleted", value="I need the **Manage Messages** permission there.", inline=False)
        await send_log(self.bot, member.guild, embed)

    # --- Invite links ---

    async def leads_elsewhere(self, code: str, guild: discord.Guild) -> bool:
        if code not in self.invites:
            try:
                invite = await self.bot.fetch_invite(code, with_counts=False)
                self.invites[code] = invite.guild.id if invite.guild else None
            except discord.NotFound:
                self.invites[code] = None  # Expired or made up, so it leads nowhere
            except discord.HTTPException:
                return False
        return self.invites[code] not in (None, guild.id)

    async def check_invites(self, message: discord.Message):
        codes = list(dict.fromkeys(INVITE.findall(message.content)))[:5]
        for code in codes:
            if await self.leads_elsewhere(code, message.guild):
                break
        else:
            return
        deleted = await self.delete([message])
        if deleted:
            await try_send(message.author, f"🔗 Your message in **{message.guild.name}** was deleted, because invites to other servers aren't allowed there.")
        embed = discord.Embed(title="🔗 Invite Link Deleted" if deleted else "🔗 Invite Link Found", color=discord.Color.orange(), timestamp=discord.utils.utcnow())
        embed.add_field(name="User", value=user_label(message.author), inline=False)
        embed.add_field(name="Channel", value=message.channel.mention, inline=False)
        embed.add_field(name="Message", value=truncate(message.content, 1024), inline=False)
        if not deleted:
            embed.add_field(name="⚠️ Not deleted", value="I need the **Manage Messages** permission there.", inline=False)
        await send_log(self.bot, message.guild, embed)

    # --- Raids ---

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        guild = member.guild
        if member.bot or guild.id not in self.bot.antispam_guilds:
            return
        now = time.monotonic()
        joined = self.joins.setdefault(guild.id, deque(maxlen=50))
        joined.append((now, member))
        while now - joined[0][0] > RAID_SECONDS:
            joined.popleft()
        if len(joined) < RAID_JOINS or now - self.raids.get(guild.id, -RAID_COOLDOWN) < RAID_COOLDOWN:
            return
        self.raids[guild.id] = now
        await self.stop_raid(guild, [m for _, m in joined])

    async def stop_raid(self, guild: discord.Guild, members: list[discord.Member]):
        until = discord.utils.utcnow() + RAID_PAUSE
        try:
            # Don't cut short a longer pause that staff set themselves
            if not guild.invites_paused_until or guild.invites_paused_until < until:
                await guild.edit(invites_disabled_until=until, reason="Raid protection")
            else:
                until = guild.invites_paused_until
            result = f"✅ Nobody new can join until {discord.utils.format_dt(until, 't')}. You can allow it sooner in Server Settings, under Invites."
        except discord.HTTPException as e:
            log.warning("Could not pause invites in %s: %s", guild.name, e)
            result = "❌ I couldn't pause invites. Check my **Manage Server** permission, or pause them yourself in Server Settings, under Invites."
        log.warning("Possible raid in %s: %d joins within %d seconds", guild.name, len(members), RAID_SECONDS)
        embed = discord.Embed(
            title="🚨 Possible Raid",
            description=f"**{len(members)} people** joined within {RAID_SECONDS} seconds.",
            color=discord.Color.dark_red(),
            timestamp=discord.utils.utcnow()
        )
        embed.add_field(name="Result", value=result, inline=False)
        embed.add_field(name="Who joined", value=truncate("\n".join(f"{m.mention} (account made {discord.utils.format_dt(m.created_at, 'R')})" for m in members), 1024), inline=False)
        embed.set_footer(text="Nobody was kicked, in case this is just a busy moment.")
        await send_log(self.bot, guild, embed)

async def setup(bot):
    await bot.add_cog(AntiSpamCog(bot))
