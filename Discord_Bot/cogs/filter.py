import discord
from discord import app_commands
from discord.ext import commands
import logging
import re
import time
import unicodedata
from functools import lru_cache
from itertools import groupby
from cogs.utils import check_is_allowed, is_exempt, send_log, truncate, try_send, user_label

log = logging.getLogger("bot.filter")

MAX_WORD_LENGTH = 100
BURST_SECONDS = 30  # Blocked words this soon after a warning don't add another one

# Lookalike characters accepted for each letter
LEET = {
    'a': 'a4@', 'b': 'b8', 'e': 'e3', 'g': 'g9', 'i': 'i1!|',
    'o': 'o0', 's': 's5$', 't': 't7', 'u': 'uv'
}
LEET_TO_LETTER = {c: letter for letter, chars in LEET.items() for c in chars}

# Separators people insert between letters. Lookalike symbols are left out so that no
# character can be both a letter and a separator (keeps matching fast and unambiguous).
JOINER = r"(?:[^\w\s@$!|'’]|_)*+"      # inside a word; apostrophes excluded so "he'll" isn't "hell"
SPACER = r"(?:[^\w@$!|]|_){1,3}+"       # between single letters, e.g. "b a d"
PHRASE_GAP = r"(?:[^\w@$!|]|_){0,3}+"   # between the words of a blocked phrase

# Scripts normally written without spaces (or with attached particles), where word boundaries don't apply
UNSPACED_SCRIPTS = re.compile(r'[\u0e00-\u0eff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]')

# Any 1-2 character unit repeated past MAX_WORD_LENGTH characters
LONG_REPEAT = re.compile(r'((.{1,2}?)\2{%d})\2+' % MAX_WORD_LENGTH, re.DOTALL)

def clean_text(text: str) -> str:
    """Folds case, accents, stylised letters and invisible characters."""
    text = unicodedata.normalize('NFKD', text)
    text = ''.join(c for c in text if not '\u0300' <= c <= '\u036f' and unicodedata.category(c) != 'Cf')
    return unicodedata.normalize('NFKC', text).casefold()

@lru_cache(maxsize=4096)
def compile_blocked_word(entry: str) -> re.Pattern | None:
    """Builds the pattern for a blocked word or phrase. A leading/trailing * also matches inside longer words."""
    text = clean_text(entry).strip()
    open_start, open_end = text.startswith('*'), text.endswith('*')
    text = text.strip('*').strip()
    if not text:
        return None

    has_letters = any(c.isalpha() for c in text)
    words = []
    for part in text.split():
        # Purely numeric entries are matched literally
        chars = [LEET_TO_LETTER.get(c, c) if has_letters else c for c in part]
        chars = [c for c in chars if c.isalnum()]
        if chars:
            words.append(chars)
    if not words:
        return re.compile(re.escape(text))  # Emoji or symbols only
    if sum(map(len, words)) == 1 and len(text) > 1:
        # Like "c++" or "<3": without its symbols, this would block every single "c" or "3"
        before = r'(?<![^\W_])' if text[0].isalnum() and not open_start else ''
        after = r'(?![^\W_])' if text[-1].isalnum() and not open_end else ''
        return re.compile(before + re.escape(text) + after)

    def letter(c: str, digits: bool = True) -> str:
        options = LEET.get(c, c) if has_letters else c
        if not digits:
            options = ''.join(o for o in options if not o.isdigit()) or c
        return '[' + re.escape(options) + ']'

    # A letter may be repeated more often than in the blocked word, but never less ("ass" is not "as")
    def joined(chars: list[str]) -> str:
        runs = []
        for c, group in groupby(chars):
            extra = len(list(group)) - 1
            runs.append(f"{letter(c)}(?:{JOINER}{letter(c)}){{{extra},}}+")
        return JOINER.join(runs)

    pattern = PHRASE_GAP.join(joined(chars) for chars in words)
    if len(words) == 1 and len(words[0]) >= 3:
        # Every letter spaced out; digits are ignored here so "a 5 5" isn't read as a word
        pattern += '|' + SPACER.join(letter(c, digits=False) + '++' for c in words[0])

    unspaced = bool(UNSPACED_SCRIPTS.search(text))
    before = '' if open_start or unspaced else r'(?<![^\W_])'
    after = '' if open_end or unspaced else r'(?![^\W_])'
    return re.compile(f"{before}(?:{pattern}){after}")

def find_blocked_words(content: str, words) -> list[str]:
    # Shorten repeats like "aaaa..." so spam can't slow matching down
    text = LONG_REPEAT.sub(r'\1', clean_text(content))
    return [w for w in sorted(words) if (p := compile_blocked_word(w)) and p.search(text)]

class FilterCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.recently_warned: dict[tuple[int, int], float] = {}

    filter_group = app_commands.Group(
        name="filter",
        description="Block words in chat.",
        allowed_installs=app_commands.AppInstallationType(guild=True, user=False),
        allowed_contexts=app_commands.AppCommandContext(guild=True, dm_channel=False, private_channel=False)
    )

    @filter_group.command(name="add", description="Blocks a word or phrase. Messages with it are deleted.")
    @app_commands.describe(word="What to block. Add * to also match inside longer words, e.g. word* or *word*")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def filter_add(self, interaction: discord.Interaction, word: str):
        word = word.lower().strip()
        if len(word) > MAX_WORD_LENGTH or compile_blocked_word(word) is None:
            await interaction.response.send_message(f"❌ Enter a word or phrase of 1 to {MAX_WORD_LENGTH} characters.", ephemeral=True)
            return
        await self.bot.add_to("blocked_words", interaction.guild_id, word)
        await interaction.response.send_message(f"✅ ||{word}|| is now blocked.", ephemeral=True)

    @filter_group.command(name="remove", description="Unblocks a word or phrase.")
    @app_commands.describe(word="The word or phrase to unblock")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def filter_remove(self, interaction: discord.Interaction, word: str):
        word = word.lower().strip()
        if await self.bot.remove_from("blocked_words", interaction.guild_id, word):
            await interaction.response.send_message(f"✅ ||{word}|| is no longer blocked.", ephemeral=True)
        else:
            await interaction.response.send_message("❌ That isn't on the blocked list. Type it exactly as `/filter list` shows it, including any `*`.", ephemeral=True)

    @filter_remove.autocomplete("word")
    async def filter_remove_autocomplete(self, interaction: discord.Interaction, current: str):
        if not self.bot.is_allowed(interaction):
            return []
        matches = [w for w in sorted(self.bot.blocked_words.get(interaction.guild_id, ())) if current.lower().strip() in w]
        return [app_commands.Choice(name=w, value=w) for w in matches[:25]]

    @filter_group.command(name="list", description="Shows all blocked words.")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def filter_list(self, interaction: discord.Interaction):
        words = sorted(self.bot.blocked_words.get(interaction.guild_id, ()))
        if not words:
            await interaction.response.send_message("ℹ️ No words are blocked in this server.", ephemeral=True)
            return
        embed = discord.Embed(
            title=f"🛡️ Blocked Words ({len(words)})",
            description="Messages with these are deleted, and the author gets a warning.\n\n",
            color=discord.Color.red()
        )
        shown = 0
        for word in words:
            entry = f"||{word}||, "
            if len(embed.description) + len(entry) > 4000:
                embed.set_footer(text=f"Showing {shown} of {len(words)}.")
                break
            embed.description += entry
            shown += 1
        embed.description = embed.description.removesuffix(", ")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    async def set_exemption(self, interaction: discord.Interaction, name: str, target, action: str):
        if action == "add":
            await self.bot.add_to(name, interaction.guild_id, target.id)
            reply = f"✅ The word filter and spam protection now ignore {target.mention}."
        else:
            await self.bot.remove_from(name, interaction.guild_id, target.id)
            reply = f"✅ The word filter and spam protection now apply to {target.mention} again."
        await interaction.response.send_message(reply, ephemeral=True)

    @filter_group.command(name="exempt_role", description="Lets a role bypass the word filter and spam protection.")
    @app_commands.describe(action="Add or remove the exemption", role="Which role")
    @app_commands.choices(action=[
        app_commands.Choice(name="Add", value="add"),
        app_commands.Choice(name="Remove", value="remove")
    ])
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def exempt_role(self, interaction: discord.Interaction, action: str, role: discord.Role):
        await self.set_exemption(interaction, "filter_exempt_roles", role, action)

    @filter_group.command(name="exempt_channel", description="Turns the word filter and spam protection off in one channel.")
    @app_commands.describe(action="Add or remove the exemption", channel="Which channel")
    @app_commands.choices(action=[
        app_commands.Choice(name="Add", value="add"),
        app_commands.Choice(name="Remove", value="remove")
    ])
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def exempt_channel(self, interaction: discord.Interaction, action: str, channel: discord.TextChannel):
        await self.set_exemption(interaction, "filter_exempt_channels", channel, action)

    @filter_group.command(name="exemptions", description="Shows which roles and channels bypass the word filter and spam protection.")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def exemptions(self, interaction: discord.Interaction):
        roles = [f"<@&{role_id}>" for role_id in self.bot.filter_exempt_roles.get(interaction.guild_id, ())]
        channels = [f"<#{channel_id}>" for channel_id in self.bot.filter_exempt_channels.get(interaction.guild_id, ())]
        embed = discord.Embed(title="🛡️ Word Filter Exemptions", color=discord.Color.blue())
        embed.add_field(name="Roles", value=truncate(", ".join(roles) or "None", 1024), inline=False)
        embed.add_field(name="Channels", value=truncate(", ".join(channels) or "None", 1024), inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="setlogchannel", description="Chooses where staff actions and alerts are logged.")
    @app_commands.describe(channel="A private channel for logs. They can contain deleted messages and ticket transcripts")
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @check_is_allowed()
    async def setlogchannel(self, interaction: discord.Interaction, channel: discord.TextChannel):
        await self.bot.set_value("mod_log_channels", interaction.guild_id, channel.id)
        reply = f"📝 Logs will be posted in {channel.mention}."
        if channel.permissions_for(interaction.guild.default_role).view_channel:
            reply += "\n⚠️ Everyone can see that channel. Logs can contain deleted messages and ticket transcripts, so a private channel is better."
        await interaction.response.send_message(reply, ephemeral=True)

    # --- Scanning ---

    async def check_message(self, message: discord.Message) -> bool:
        """Deletes messages with blocked words and warns the author. Returns whether there was one."""
        guild, author = message.guild, message.author
        if author.bot:
            return False
        words = self.bot.blocked_words.get(guild.id)
        if not words or is_exempt(self.bot, message):
            return False
        matched = find_blocked_words(message.content, words)
        if not matched:
            return False

        # A burst gets one warning. Decided before anything is awaited, because messages can arrive at the same time
        now = time.monotonic()
        self.recently_warned = {key: warned for key, warned in self.recently_warned.items() if now - warned < BURST_SECONDS}
        key = (guild.id, author.id)
        is_repeat = key in self.recently_warned
        if not is_repeat:
            self.recently_warned[key] = now

        deleted = True
        try:
            await message.delete()
        except discord.NotFound:
            pass
        except discord.HTTPException as e:
            deleted = False
            log.warning("Could not delete a filtered message in %s: %s", guild.name, e)

        if not is_repeat:
            await self.bot.db.async_add_warning(guild.id, author.id, self.bot.user.id, truncate(f"Auto-Mod: used blocked word(s): {', '.join(matched)}", 1000))
            await try_send(author, embed=discord.Embed(
                title="⚠️ Message Deleted" if deleted else "⚠️ Blocked Word",
                description=truncate(f"Your message in **{guild.name}** contained blocked words: {', '.join(f'||{w}||' for w in matched)}\nThis was added to your warnings.", 4096),
                color=discord.Color.red()
            ))

        embed = discord.Embed(title="🛡️ Word Filter", color=discord.Color.red(), timestamp=discord.utils.utcnow())
        embed.add_field(name="User", value=user_label(author), inline=False)
        embed.add_field(name="Channel", value=message.channel.mention, inline=False)
        embed.add_field(name="Blocked Word(s)", value=truncate(", ".join(matched), 1024), inline=False)
        embed.add_field(name="Message", value=truncate(message.content, 1024), inline=False)
        if not deleted:
            embed.add_field(name="⚠️ Not deleted", value="I need the **Manage Messages** permission there.", inline=False)
        if is_repeat:
            embed.set_footer(text="No new warning, because they were just warned for this.")
        await send_log(self.bot, guild, embed)
        return True

async def setup(bot):
    await bot.add_cog(FilterCog(bot))
