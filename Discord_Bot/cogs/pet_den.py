"""The rules of the den: an idle game that the server plays with its pet. Creatures move in and gather essence, also while everyone is away.

The den is a part of the pet's saved state (see cogs/pet.py), a dict with:
essence, total (gathered since the last advance), rank, creatures: {species: how many}, pats: {user ID: how often since the last advance}.
"""
import random
from cogs.live import ActionError

# species -> (name, price of the first one, essence per second). Must be the species in cogs/pet_art.py
CREATURES = {
    "cat": ("Alley Cat", 15, 0.1),
    "crow": ("Monocle Crow", 100, 1),
    "fox": ("Lantern Fox", 1_100, 8),
    "serpent": ("Shadow Serpent", 12_000, 47),
    "axolotl": ("Moon Axolotl", 130_000, 260),
    "figurine": ("Paper Figurine", 1.4e6, 1_400),
    "hound": ("Seer Hound", 20e6, 7_800),
    "mimic": ("Marvelous Chest", 330e6, 44_000),
    "steed": ("Dream Steed", 5.1e9, 260_000),
    "squid": ("Fog Dweller", 75e9, 1.6e6),
    "knight": ("Stone Saint", 1e12, 10e6),
    "dragon": ("Elder Dragon", 14e12, 65e6),
}
PRICE_GROWTH = 1.15
MOOD_SPEED = {"happy": 1.5, "okay": 1, "sad": 0.5}

RANKS = ("Sleeper", *(f"Sequence {number}" for number in range(9, -1, -1)))
FIRST_ADVANCE, ADVANCE_GROWTH = 1e6, 25  # Essence for the first advance, and how much more each next one takes
RANK_SPEED = 2      # Everything is this much faster with each rank
RANK_COINS = 0.05   # And everyone earns this much more coins
ADVANCE_COINS = 200 # For everyone who patted the pet since the last advance

OMEN_CHANCE, OMEN_SECONDS = 0.01, 600
SUFFIXES = ("", "K", "M", "B", "T", "Qa", "Qi", "Sx", "Sp")

def new_den() -> dict:
    return {"essence": 0, "total": 0, "rank": 0, "creatures": {}, "pats": {}}

def short(number: float) -> str:
    """1234567 as 1.23M."""
    if number < 1000:
        return f"{number:.1f}".removesuffix(".0") if number < 100 else f"{int(number)}"
    size = 0
    while number >= 999.995 and size < len(SUFFIXES) - 1:
        number /= 1000
        size += 1
    return f"{number:,.2f}{SUFFIXES[size]}"

def boost(den: dict) -> int:
    return RANK_SPEED ** den["rank"]

def speed(den: dict, mood: str) -> float:
    """Essence per second."""
    return sum(CREATURES[species][2] * count for species, count in den["creatures"].items()) * boost(den) * MOOD_SPEED[mood]

def gain(den: dict, essence: float):
    den["essence"] += essence
    den["total"] += essence

def pat_value(den: dict, mood: str) -> float:
    """A pat stays useful, because it also brings one second of what the creatures gather."""
    return boost(den) + speed(den, mood)

def pat(den: dict, mood: str, user_id: int) -> float | None:
    """Returns what an omen brought, if one came."""
    gain(den, pat_value(den, mood))
    den["pats"][str(user_id)] = den["pats"].get(str(user_id), 0) + 1
    if random.random() >= OMEN_CHANCE:
        return None
    found = max(speed(den, mood) * OMEN_SECONDS, 50 * boost(den))
    gain(den, found)
    return found

def price(den: dict, species: str, count: int = 1) -> int:
    owned = den["creatures"].get(species, 0)
    first = CREATURES[species][1]
    return round(sum(first * PRICE_GROWTH ** (owned + step) for step in range(count)))

def known(den: dict) -> list[str]:
    """The creatures people can see: the ones that live here and the next two."""
    order = list(CREATURES)
    last = max((order.index(species) for species in den["creatures"]), default=-1)
    return order[:last + 3]

def invite(den: dict, species: str, count: int):
    if species not in known(den):
        raise ActionError("❌ That creature hasn't been found yet.")
    cost = price(den, species, count)
    if den["essence"] < cost:
        raise ActionError(f"❌ That takes {short(cost)} 🔮 and the den has {short(den['essence'])}.")
    den["essence"] -= cost
    den["creatures"][species] = den["creatures"].get(species, 0) + count

def goal(den: dict) -> float | None:
    """What the den has to gather for the next rank. None at the last one."""
    return FIRST_ADVANCE * ADVANCE_GROWTH ** den["rank"] if den["rank"] + 1 < len(RANKS) else None

def advance(den: dict) -> list[int]:
    """Starts over at the next rank. Returns who helped since the last one."""
    needed = goal(den)
    if needed is None:
        raise ActionError("❌ This is the highest rank there is.")
    if den["total"] < needed:
        raise ActionError(f"❌ The den has gathered {short(den['total'])} of the {short(needed)} 🔮 it takes to advance.")
    helpers = [int(user_id) for user_id in den["pats"]]
    den.update(new_den() | {"rank": den["rank"] + 1})
    return helpers
