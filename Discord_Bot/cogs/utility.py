import random
import discord
from discord import app_commands
from discord.ext import commands
from cogs.utils import split_names, truncate

MAX_TEAMS = 25
MAX_PLAYERS = 200

KEY_PERMISSIONS = (
    "manage_guild", "manage_roles", "manage_channels", "manage_messages", "kick_members", "ban_members",
    "moderate_members", "mute_members", "deafen_members", "move_members", "mention_everyone"
)

class UtilityCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="roll", description="Rolls dice, e.g. 2d6 or 1d20+5.")
    @app_commands.choices(rule=[
        app_commands.Choice(name="Normal", value="normal"), 
        app_commands.Choice(name="Advantage", value="adv"), 
        app_commands.Choice(name="Disadvantage", value="dis")
    ])
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def roll(self, interaction: discord.Interaction, expression: str, rule: app_commands.Choice[str] = None):
        # Developer-only test override: a bare number (e.g. 20 or 15+5) sets the result.
        # Output must match a normal roll; everyone else gets the usual syntax error.
        clean_expr = expression.replace("+", "").replace("-", "")

        if clean_expr.isdigit() and interaction.user.id == self.bot.dev_id:
            try:
                modifier = 0
                if '+' in expression:
                    parts = expression.split('+')
                    base = int(parts[0])
                    modifier = int(parts[1])
                elif '-' in expression:
                    parts = expression.split('-')
                    base = int(parts[0])
                    modifier = -int(parts[1])
                else:
                    base = int(expression)

                embed = discord.Embed(title="🎲 Dice Roll", color=discord.Color.green())
                embed.add_field(name="Result", value=f"**{base + modifier}**")
                embed.set_footer(text=f"Rolls: [{base}]")
                await interaction.response.send_message(embed=embed)
                return
            except ValueError:
                pass 

        # Standard Expression Parsing
        try:
            roll_type = rule.value if rule else "normal"
            expression = expression.lower().strip()
            modifier = 0
            
            if '+' in expression: 
                parts = expression.split('+')
                expression = parts[0]
                modifier = int(parts[1])
            elif '-' in expression: 
                parts = expression.split('-')
                expression = parts[0]
                modifier = -int(parts[1])

            if 'd' not in expression: 
                await interaction.response.send_message("Syntax error. Expected format: XdY", ephemeral=True)
                return
                
            num_dice, die_type = map(int, expression.split('d'))
            
            # Enforce constraints to prevent performance degradation
            if num_dice < 1 or die_type < 2:
                await interaction.response.send_message("❌ Invalid dice parameters. Count must be >= 1 and sides must be >= 2.", ephemeral=True)
                return
                
            if num_dice > 100 or die_type > 1000: 
                await interaction.response.send_message("Threshold exceeded. Reduce dice count.", ephemeral=True)
                return

            def roll_dice(): 
                return [random.randint(1, die_type) for _ in range(num_dice)]

            rolls1 = roll_dice()
            total1 = sum(rolls1) + modifier
            
            embed = discord.Embed(color=discord.Color.green())
            
            if roll_type == "normal":
                embed.title = "🎲 Dice Roll"
                embed.add_field(name="Result", value=f"**{total1}**")
                embed.set_footer(text=f"Rolls: {rolls1}")
            else:
                rolls2 = roll_dice()
                total2 = sum(rolls2) + modifier
                final = max(total1, total2) if roll_type == "adv" else min(total1, total2)
                
                embed.title = f"🎲 Roll ({'Advantage' if roll_type=='adv' else 'Disadvantage'})"
                embed.add_field(name="Final", value=f"**{final}**")
                embed.add_field(name="Roll 1", value=f"{total1} {rolls1}", inline=True)
                embed.add_field(name="Roll 2", value=f"{total2} {rolls2}", inline=True)
                
            await interaction.response.send_message(embed=embed)
            
        except ValueError: 
            await interaction.response.send_message("Syntax error during evaluation.", ephemeral=True)

    @app_commands.command(name="whois", description="Shows information about someone.")
    @app_commands.describe(member="Who to look up (yourself if left empty)")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def whois(self, interaction: discord.Interaction, member: discord.User = None):
        user = member or interaction.user
        if interaction.guild and not isinstance(user, discord.Member):
            user = interaction.guild.get_member(user.id) or user
        is_member = isinstance(user, discord.Member)

        embed = discord.Embed(title=f"👤 {user.name}", color=user.color if is_member else discord.Color.blurple())
        embed.set_thumbnail(url=user.display_avatar.url)
        embed.add_field(name="User", value=user.mention)
        embed.add_field(name="ID", value=f"`{user.id}`")
        created = int(user.created_at.timestamp())
        embed.add_field(name="Account Created", value=f"<t:{created}:D>\n(<t:{created}:R>)")
        if is_member:
            if user.joined_at:
                joined = int(user.joined_at.timestamp())
                embed.add_field(name="Joined Server", value=f"<t:{joined}:D>\n(<t:{joined}:R>)")
            roles = [role.mention for role in reversed(user.roles) if not role.is_default()]
            embed.add_field(name=f"Roles ({len(roles)})", value=truncate(" ".join(roles) or "None", 1024), inline=False)
            permissions = user.guild_permissions
            if permissions.administrator:
                held = "Administrator (everything)"
            else:
                held = ", ".join(name.replace("_", " ").replace("guild", "server").title() for name in KEY_PERMISSIONS if getattr(permissions, name))
            embed.add_field(name="Key Permissions", value=held or "None", inline=False)
        embed.set_footer(text=f"Requested by {interaction.user}")
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="serverinfo", description="Shows information about this server.")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def serverinfo(self, interaction: discord.Interaction):
        guild = interaction.guild
        # Without the bot in the server, Discord only shares the server's ID
        if not guild or guild.member_count is None:
            await interaction.response.send_message("❌ This only works in servers I've been added to.", ephemeral=True)
            return

        statuses = {status: 0 for status in (discord.Status.online, discord.Status.idle, discord.Status.dnd)}
        bots = 0
        for member in guild.members:
            bots += member.bot
            if member.status in statuses:
                statuses[member.status] += 1
        online, idle, dnd = statuses.values()
        total = guild.member_count
        created = int(guild.created_at.timestamp())

        embed = discord.Embed(title=f"🏰 {guild.name}", color=discord.Color.gold())
        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)
        if guild.banner:
            embed.set_image(url=guild.banner.url)
        embed.add_field(name="Owner", value=f"<@{guild.owner_id}>")
        embed.add_field(name="ID", value=f"`{guild.id}`")
        embed.add_field(name="Created", value=f"<t:{created}:D> (<t:{created}:R>)", inline=False)
        embed.add_field(
            name=f"Members ({total})",
            value=f"👤 {total - bots} people • 🤖 {bots} bots\n🟢 {online} online • 🌙 {idle} idle • 🔴 {dnd} do not disturb • ⚫ {total - online - idle - dnd} offline",
            inline=False
        )
        embed.add_field(
            name="Channels",
            value=f"💬 {len(guild.text_channels)} text\n🔊 {len(guild.voice_channels)} voice\n🎙️ {len(guild.stage_channels)} stage\n📁 {len(guild.categories)} categories"
        )
        embed.add_field(
            name="Details",
            value=f"🚀 {guild.premium_subscription_count} boosts (level {guild.premium_tier})\n🎭 {len(guild.roles)} roles\n🛡️ {guild.verification_level.name.title()} verification"
        )
        embed.set_footer(text=f"Requested by {interaction.user}")
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="choose", description="Picks one of your options at random.")
    @app_commands.describe(choices="The options, separated by commas")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def choose(self, interaction: discord.Interaction, choices: str):
        options = [option.strip() for option in choices.split(",") if option.strip()]
        if len(options) < 2:
            await interaction.response.send_message("❌ Give me at least 2 options, separated by commas.", ephemeral=True)
            return
        embed = discord.Embed(title="🤔 I choose...", description=f"**{truncate(random.choice(options), 4000)}**", color=discord.Color.blurple())
        embed.set_footer(text=f"Out of {len(options)} options")
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="coin", description="Flips a coin.")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def coin(self, interaction: discord.Interaction):
        embed = discord.Embed(title="🪙 Coin Flip", description=f"**{random.choice(['Heads', 'Tails'])}**", color=discord.Color.gold())
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="teams", description="Splits players into random, even teams.")
    @app_commands.describe(
        players="Player names, separated by commas",
        team_count="How many teams to make (2 if left empty)",
        team_size="Most players per team. Used instead of team_count",
        use_voice="Add everyone in your current voice channel"
    )
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def teams(
        self,
        interaction: discord.Interaction,
        players: str = None,
        team_count: app_commands.Range[int, 2, MAX_TEAMS] = 2,
        team_size: app_commands.Range[int, 1, 100] = None,
        use_voice: bool = False
    ):
        roster = []
        if use_voice:
            member = interaction.guild.get_member(interaction.user.id) if interaction.guild else None
            if not member or not member.voice or not member.voice.channel:
                await interaction.response.send_message("❌ Join a voice channel in this server first, then try again.", ephemeral=True)
                return
            roster = [m.display_name for m in member.voice.channel.members if not m.bot]
        # Skip names typed twice, but keep two people in voice who share a name
        roster += [name for name in dict.fromkeys(split_names(players or "")) if name not in roster]

        problem = None
        if len(roster) < 2:
            problem = "❌ I need at least 2 players. Type their names or use the voice option."
        elif len(roster) > MAX_PLAYERS:
            problem = f"❌ That's too many. The limit is {MAX_PLAYERS} players."
        elif team_size:
            team_count = -(-len(roster) // team_size)
            if team_count < 2:
                problem = f"❌ {len(roster)} players all fit in one team of {team_size}. Choose a smaller team size."
            elif team_count > MAX_TEAMS:
                problem = f"❌ That would make {team_count} teams. The limit is {MAX_TEAMS}."
        if problem:
            await interaction.response.send_message(problem, ephemeral=True)
            return

        random.shuffle(roster)
        team_count = min(team_count, len(roster))
        embed = discord.Embed(title="⚔️ Teams", description=f"{len(roster)} players in {team_count} teams", color=discord.Color.gold())
        # Shorten long names only as much as needed to fit Discord's limits
        for name_length in (40, 25, 15, 10):
            teams = [
                "\n".join(f"• {discord.utils.escape_markdown(truncate(name, name_length))}" for name in roster[i::team_count])
                for i in range(team_count)
            ]
            if max(map(len, teams)) <= 1024 and sum(map(len, teams)) <= 5000:
                break
        for i, team in enumerate(teams):
            embed.add_field(name=f"Team {i + 1} ({len(roster[i::team_count])})", value=truncate(team, 1024))
        await interaction.response.send_message(embed=embed)

async def setup(bot):
    await bot.add_cog(UtilityCog(bot))
