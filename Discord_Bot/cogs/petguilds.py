import logging
import time
import discord
from discord import app_commands
from discord.ext import commands
from cogs import pet as pets
from cogs import pet_adventure, pet_play
from cogs.filter import find_blocked_words
from cogs.live import ActionError
from cogs.pet_boss import GUILD_SIZE
from cogs.pet_rewards import coins_for, next_week
from cogs.utils import explain_error, respond, shown_name

log = logging.getLogger("bot.petguilds")

GUILD_PRICE = 200
INVITE_LASTS = 86400
NO_PINGS = discord.AllowedMentions.none()
NO_GUILD = "❌ You're not in a guild. Start one with `/guild create`, or ask a friend to invite you."

def shown(name: str) -> str:
    return f"**{discord.utils.escape_markdown(name)}**"

class InviteButton(discord.ui.DynamicItem[discord.ui.Button], template=r"petguild:join:(?P<guild>\d+):(?P<user>\d+)"):
    """Only works for the person who was invited. The invitation itself is saved, so it can run out."""
    def __init__(self, guild: int, user_id: int):
        super().__init__(discord.ui.Button(label="Join", emoji="🤝", style=discord.ButtonStyle.success, custom_id=f"petguild:join:{guild}:{user_id}"))
        self.guild, self.user_id = guild, user_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["guild"]), int(match["user"]))

    async def callback(self, interaction: discord.Interaction):
        try:
            await interaction.client.get_cog("guild").accept(interaction, self.guild, self.user_id)
        except ActionError as e:
            await respond(interaction, str(e))
        except Exception as e:
            log.error("Error joining a pet guild", exc_info=e)
            await respond(interaction, explain_error(e))

@app_commands.allowed_installs(guilds=True, users=True)
@app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
class PetGuildsCog(commands.GroupCog, name="guild", description="Small teams of friends who fight the weekend boss together."):
    """A guild here is 2 to 5 people from any server. It has nothing to do with discord.Guild, so in code it is a pet guild."""
    def __init__(self, bot):
        self.bot = bot

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id in self.bot.pet_owners:
            return True
        await respond(interaction, pets.NO_PET)
        return False

    def allowed_name(self, interaction: discord.Interaction, text: str) -> str:
        name = pets.tidy_name(text)
        if len(name) < 2 or find_blocked_words(name, self.bot.blocked_words.get(interaction.guild_id, ())):
            raise ActionError("❌ That name doesn't work here. Try another one.")
        return name

    async def mine(self, interaction: discord.Interaction, leading: bool = False) -> dict:
        guild = await self.bot.db.async_get_pet_guild(user_id=interaction.user.id)
        if not guild:
            raise ActionError(NO_GUILD)
        if leading and guild["leader"] != interaction.user.id:
            raise ActionError(f"❌ Only {shown_name(self.bot, guild['leader'])}, who leads {shown(guild['name'])}, can do that.")
        return guild

    @app_commands.command(name="show", description="Shows your guild, or another one.")
    @app_commands.describe(name="The name of another guild")
    async def show(self, interaction: discord.Interaction, name: str = None):
        await interaction.response.defer()
        guild = await self.bot.db.async_get_pet_guild(name=name) if name else await self.mine(interaction)
        if not guild:
            raise ActionError("❌ There's no guild with that name.")
        lines, total = [], 0
        for user_id in guild["members"]:
            state = await self.bot.db.async_get_pet(user_id)
            strength = pet_adventure.strength(state) if state else 0
            total += strength
            rank = pet_adventure.RANKS[state["rank"]] if state else ""
            lines.append(f"{'👑' if user_id == guild['leader'] else '🐾'} {shown_name(self.bot, user_id)} · {rank} · ⚔️ {strength:,}")
        embed = discord.Embed(title=f"🤝 {discord.utils.escape_markdown(guild['name'])}", color=discord.Color.teal(), description="\n".join(lines))
        level = pet_play.guild_level(guild["xp"])
        higher = f" · {guild['xp']:,} of {pet_play.GUILD_LEVELS[level]:,} XP" if level < len(pet_play.GUILD_LEVELS) else ""
        embed.description = f"⭐ **Level {level}**{higher} · everybody is {pet_adventure.GUILD_SPEED * (level - 1):.0%} faster\n\n" + embed.description
        embed.set_footer(text=f"{len(lines)} of {GUILD_SIZE} people · {total:,} strength together" + (" · Two or more of you have to fight the boss to win" if len(lines) < 2 else ""))
        await interaction.followup.send(embed=embed, allowed_mentions=NO_PINGS)

    @app_commands.command(name="create", description=f"Starts a guild for {GUILD_PRICE} coins.")
    @app_commands.describe(name="What it's called. Everybody can see it, in every server")
    async def create(self, interaction: discord.Interaction, name: app_commands.Range[str, 2, pets.NAME_LENGTH]):
        name = self.allowed_name(interaction, name)
        await interaction.response.defer()
        problem = await self.bot.db.async_create_pet_guild(name, interaction.user.id, GUILD_PRICE, int(time.time()))
        if problem:
            raise ActionError({
                "member": "❌ You're already in a guild. Leave it first with `/guild leave`.", "taken": "❌ There's already a guild with that name.",
                "poor": f"❌ That costs {GUILD_PRICE} 🪙, and you don't have enough."
            }[problem])
        await interaction.followup.send(f"🤝 {interaction.user.mention} started the guild {shown(name)}! Invite up to {GUILD_SIZE - 1} friends with `/guild invite`.", allowed_mentions=NO_PINGS)

    @app_commands.command(name="invite", description="Invites a friend to the guild you lead.")
    @app_commands.describe(member="Who to invite")
    async def invite(self, interaction: discord.Interaction, member: discord.User):
        if member.id not in self.bot.pet_owners:
            raise ActionError(f"🥚 {member.mention} doesn't have a pet yet.")
        await interaction.response.defer()
        guild = await self.mine(interaction, leading=True)
        if member.id in guild["members"]:
            raise ActionError(f"❌ {member.mention} is already in {shown(guild['name'])}.")
        if len(guild["members"]) >= GUILD_SIZE:
            raise ActionError(f"❌ {shown(guild['name'])} is full. A guild has at most {GUILD_SIZE} people.")
        await self.bot.db.async_invite_to_pet_guild(guild["id"], member.id, int(time.time()))
        view = discord.ui.View(timeout=None)
        view.add_item(InviteButton(guild["id"], member.id))
        await interaction.followup.send(
            f"🤝 {member.mention}, {interaction.user.mention} wants you in the guild {shown(guild['name'])}! You can join until <t:{int(time.time()) + INVITE_LASTS}:f>.",
            view=view, allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=[member])
        )

    async def set_level(self, members: list[int], level: int):
        """Everybody's pets know the level, so their speed can be worked out without looking up the guild."""
        def work(states, wallet):
            for state in states.values():
                pets.catch_up(state, int(time.time()))  # What they collected so far was at the old speed
                state["guild"] = level
        await self.bot.db.async_visit_pets(members, work)

    @app_commands.command(name="quests", description="This week's quests for your whole guild, and your rewards for them.")
    async def quests(self, interaction: discord.Interaction):
        await interaction.response.defer()
        guild, db, now = await self.mine(interaction), self.bot.db, int(time.time())
        week = pet_play.this_week(now)
        states = [state for user_id in guild["members"] if (state := await db.async_get_pet(user_id))]
        found = pet_play.guild_quests(guild["id"], week, states)
        done = [place for place, (_, goal, count) in enumerate(found) if count >= goal]
        for place in done:
            await db.async_finish_guild_quest(guild["id"], week, place, pet_play.GUILD_XP)

        def work(state, wallet):
            pets.catch_up(state, now)
            return pet_play.guild_pay(state, wallet, week, done), state
        paid, state = await db.async_visit_pet(interaction.user.id, work)
        before, level = pet_play.guild_level(guild["xp"]), pet_play.guild_level((await self.mine(interaction))["xp"])
        if level != before or level != state["guild"]:
            await self.set_level(guild["members"], level)
        from cogs.polls import draw_bar  # See build_card() in cogs/pet.py
        lines = [
            f"{'✅' if place in done else '▫️'} {pet_play.GUILD_QUESTS[kind][0].format(f'{goal:,}')} · **{min(count, goal):,}** of {goal:,}\n{draw_bar(min(1, count / goal), 0)}"
            for place, (kind, goal, count) in enumerate(found)
        ]
        embed = discord.Embed(title=f"📜 {discord.utils.escape_markdown(guild['name'])}'s quests", color=discord.Color.teal(), description="\n".join(lines))
        embed.add_field(name="For each quest", value=f"📦 A crate and {pet_play.GUILD_COINS} 🪙 for everyone who helped this week, and {pet_play.GUILD_XP} XP for the guild. Use this command again to get yours. New quests come <t:{next_week(now)}:R>.")
        if paid:
            embed.add_field(name="🎉 You got", value=f"{paid} 📦 and {coins_for(state, pet_play.GUILD_COINS) * paid:,} 🪙", inline=False)
        if level > before:
            embed.add_field(name="⭐ Guild level up!", value=f"{shown(guild['name'])} is level {level} now. Everybody is {pet_adventure.GUILD_SPEED * (level - 1):.0%} faster.", inline=False)
        await interaction.followup.send(embed=embed, allowed_mentions=NO_PINGS)

    async def accept(self, interaction: discord.Interaction, guild: int, user_id: int):
        if interaction.user.id != user_id:
            raise ActionError("❌ This invitation is for someone else.")
        await interaction.response.defer()
        problem = await self.bot.db.async_join_pet_guild(guild, user_id, GUILD_SIZE, int(time.time()), INVITE_LASTS)
        if problem:
            raise ActionError({
                "invite": "❌ This invitation doesn't work anymore. Ask for a new one.", "member": "❌ You're already in a guild. Leave it first with `/guild leave`.",
                "full": "❌ This guild is full now."
            }[problem])
        joined = await self.bot.db.async_get_pet_guild(user_id=user_id)
        await self.set_level([user_id], pet_play.guild_level(joined["xp"]))
        await interaction.edit_original_response(content=f"🤝 {interaction.user.mention} joined {shown(joined['name'])}!", view=None, allowed_mentions=NO_PINGS)

    @app_commands.command(name="leave", description="Leaves your guild. If you lead it, the person who joined first takes over.")
    async def leave(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        guild = await self.mine(interaction)
        await self.bot.db.async_leave_pet_guild(guild["id"], interaction.user.id)
        await self.set_level([interaction.user.id], 0)
        await interaction.followup.send(f"👋 You left {shown(guild['name'])}." + (" It's gone now, because nobody was left." if len(guild["members"]) == 1 else ""), ephemeral=True)

    @app_commands.command(name="kick", description="Removes someone from the guild you lead.")
    @app_commands.describe(member="Who has to go")
    async def kick(self, interaction: discord.Interaction, member: discord.User):
        await interaction.response.defer(ephemeral=True)
        guild = await self.mine(interaction, leading=True)
        if member.id == interaction.user.id or member.id not in guild["members"]:
            raise ActionError("❌ Pick someone else from your guild.")
        await self.bot.db.async_leave_pet_guild(guild["id"], member.id)
        await self.set_level([member.id], 0)
        await interaction.followup.send(f"👋 {member.mention} isn't in {shown(guild['name'])} anymore.", ephemeral=True, allowed_mentions=NO_PINGS)

    @app_commands.command(name="rename", description="Renames the guild you lead.")
    @app_commands.describe(name="The new name", guild="Only for the bot's developer: another guild to rename")
    async def rename(self, interaction: discord.Interaction, name: app_commands.Range[str, 2, pets.NAME_LENGTH], guild: str = None):
        name = self.allowed_name(interaction, name)
        await interaction.response.defer(ephemeral=True)
        if guild and interaction.user.id != self.bot.dev_id:
            raise ActionError("❌ You can only rename your own guild.")
        found = await self.bot.db.async_get_pet_guild(name=guild) if guild else await self.mine(interaction, leading=True)
        if not found:
            raise ActionError("❌ There's no guild with that name.")
        if not await self.bot.db.async_rename_pet_guild(found["id"], name):
            raise ActionError("❌ There's already a guild with that name.")
        await interaction.followup.send(f"✅ {shown(found['name'])} is called {shown(name)} now.", ephemeral=True)

async def setup(bot):
    bot.add_dynamic_items(InviteButton)
    await bot.add_cog(PetGuildsCog(bot))
