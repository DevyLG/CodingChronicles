import random
import re
import discord
from discord import app_commands
from discord.ext import commands
from cogs.utils import truncate

DICE = re.compile(r"([0-9]{0,9})d([0-9]{1,9})((?:[+-][0-9]{1,9})*)")  # d20, 2d6, 1d20+5-2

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
            match = DICE.fullmatch("".join(expression.lower().split()))
            if not match:
                await interaction.response.send_message("❌ I don't understand that. Try something like `d20`, `2d6` or `1d20+5`.", ephemeral=True)
                return
            num_dice, die_type = int(match[1] or 1), int(match[2])
            modifier = sum(map(int, re.findall(r"[+-][0-9]+", match[3])))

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

async def setup(bot):
    await bot.add_cog(UtilityCog(bot))
