"""The people in a squad or a tournament, as {key: name}.

A key is someone's user ID, or "name:<name>" if the host typed them in because they can't press Join.
What joining or leaving does to the teams is up to the feature.
"""
import discord
from cogs.live import ActionError
from cogs.utils import SafeModal, clean_name, number_repeats, respond, split_names

MAX_PLAYERS = 100
NAME_LENGTH = 32

def guest_key(name: str) -> str:
    return f"name:{name}"

def is_guest(key: str) -> bool:
    return key.startswith("name:")

def player(user: discord.abc.User) -> tuple[str, str]:
    """Someone's key and name."""
    return str(user.id), clean_name(user.display_name, NAME_LENGTH) or str(user.id)

def add(players: dict[str, str], key: str, name: str):
    if len(players) >= MAX_PLAYERS:
        raise ActionError(f"❌ It's full. The limit is {MAX_PLAYERS} players.")
    players[key] = name

def shown_names(players: dict[str, str], limit: int = NAME_LENGTH) -> dict[str, str]:
    """What to call each player, keeping people with the same name apart."""
    return dict(zip(players, number_repeats([name[:limit] for name in players.values()], NAME_LENGTH)))

def edits(players: dict[str, str], typed: list[str], removed: list[str]) -> tuple[list[str], dict[str, str]]:
    """What the host changed in the form: the keys to take out, and the typed-in people to add. Everyone else stays where they are."""
    wanted = {guest_key(name): name for name in typed}
    gone = [key for key in players if key in removed or (is_guest(key) and key not in wanted)]
    return gone, {key: name for key, name in wanted.items() if key not in players}

async def gather_players(interaction: discord.Interaction, typed: str | None, use_voice: bool) -> dict[str, str] | None:
    """The players named in a command, or None after telling the user what went wrong."""
    players = {}
    if use_voice:
        if not interaction.guild_id or not interaction.client.get_guild(interaction.guild_id):
            await respond(interaction, "❌ I can only see voice channels in servers I'm in. Leave that option off and let people press **Join**.")
            return None
        member = interaction.guild.get_member(interaction.user.id)
        if not member or not member.voice or not member.voice.channel:
            await respond(interaction, "❌ Join a voice channel in this server first, then try again.")
            return None
        players = dict(player(m) for m in member.voice.channel.members if not m.bot)
    # Skip names typed twice and people already added from voice
    in_voice = set(players.values())
    for name in (clean_name(name, NAME_LENGTH) for name in split_names(typed or "")):
        if name not in in_voice:
            players[guest_key(name)] = name
    if len(players) > MAX_PLAYERS:
        await respond(interaction, f"❌ That's too many. The limit is {MAX_PLAYERS} players.")
        return None
    return players

class PlayersModal(SafeModal, title="Edit players"):
    """Lets the host change who is playing. Calls submit(interaction, (typed names, keys to take out))."""
    def __init__(self, players: dict[str, str], submit):
        super().__init__()
        self.submit = submit
        self.names = discord.ui.TextInput(
            style=discord.TextStyle.paragraph, required=False, max_length=4000, placeholder="Ann, Bob, Cat",
            default=", ".join(name for key, name in players.items() if is_guest(key))
        )
        self.add_item(discord.ui.Label(
            text="Players who can't press Join", description="Names, separated by commas. Delete a name to take them out.",
            component=self.names
        ))
        # A menu holds 25 people at most
        options = [discord.SelectOption(label=name, value=key) for key, name in shown_names(players).items() if not is_guest(key)][:25]
        self.removed = None
        if options:
            self.removed = discord.ui.Select(options=options, required=False, min_values=0, max_values=len(options), placeholder="Nobody")
            self.add_item(discord.ui.Label(text="Take out", description="For someone who left without pressing Leave.", component=self.removed))

    async def on_submit(self, interaction: discord.Interaction):
        names = [clean_name(name, NAME_LENGTH) for name in split_names(self.names.value)]
        await self.submit(interaction, (names, self.removed.values if self.removed else []))
