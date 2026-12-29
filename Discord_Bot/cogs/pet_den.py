"""The rules of the den: an idle game that the server plays with its pet. Creatures move in and gather essence, also while everyone is away.

The den is a part of the pet's saved state (see cogs/pet.py), a dict with:
essence, total (gathered since the last advance), rank, creatures: {creature: how many live here}, pats: {user ID: how often since the last
advance}, found: [every creature that was ever called], finds: {user ID: how many they found first}, dry: {set: calls in a row without a new one}.
A set is written as "world:tier", like "fog:3".
"""
import math
import random
from cogs.live import ActionError
from cogs.pet_creatures import CREATURES, RARITIES, SETS, TIERS, WORLDS

# For each tier: the price of the first call, and the essence per second of a common creature
TIER_VALUES = (
    (15, 0.1), (100, 1), (1_100, 8), (12_000, 47), (130_000, 260), (1.4e6, 1_400), (20e6, 7_800), (330e6, 44_000), (5.1e9, 260_000), (75e9, 1.6e6)
)
PRICE_GROWTH = 1.15
MOOD_SPEED = {"happy": 1.5, "okay": 1, "sad": 0.5}
# rarity -> (chance compared to the others, how much faster it gathers, how it is shown)
RARITY = {"common": (10, 1, "⚪"), "rare": (4, 3, "🔵"), "legendary": (1, 10, "🟡")}
LUCKY_CALL = 12     # After this many calls in a row without something new, the next one is new

FIND_SPEED, SET_SPEED = 0.01, 0.10  # Every creature found makes everything this much faster forever, and every full set
FIND_COINS, SET_COINS = 25, 100     # Times the tier. For whoever found it, and for everyone who helped with a full set

RANKS = ("Sleeper", *(f"Sequence {number}" for number in range(9, -1, -1)))
# (essence gathered, different creatures found) for each advance. Tried out with a simulation: the first takes about a day,
# the last two weeks or more, and all of them two to three months for a group that visits every day
ADVANCES = (
    (2e6, 25), (4e8, 50), (2e10, 72), (5e11, 92), (1e13, 112), (1.5e14, 132), (2e15, 152), (3.5e16, 172), (5e17, 190), (1.5e18, 200)
)
FIRST_TIERS = 2     # How many tiers can be called from at the start. Each rank opens one more
RANK_SPEED = 2      # Everything is this much faster with each rank
RANK_COINS = 0.05   # And everyone earns this much more coins
ADVANCE_COINS = 200 # Times the new rank, for everyone who patted the pet since the last advance
# rank -> what the pet can wear or visit from then on. Names from cogs/pet_art.py
REWARDS = {1: "tophat", 3: "fogpalace", 5: "halo", 7: "shadowrealm", 9: "eclipse", 10: "throne"}

PAT_SECONDS = 20
OMEN_CHANCE, OMEN_SECONDS = 0.01, 1800
SUFFIXES = ("", "K", "M", "B", "T", "Qa", "Qi", "Sx", "Sp")

def new_den() -> dict:
    return {"essence": 0, "total": 0, "rank": 0, "creatures": {}, "pats": {}, "found": [], "finds": {}, "dry": {}}

def short(number: float) -> str:
    """1234567 as 1.23M."""
    if number < 1000:
        return f"{number:.1f}".removesuffix(".0") if number < 100 else f"{int(number)}"
    size = 0
    while number >= 999.995 and size < len(SUFFIXES) - 1:
        number /= 1000
        size += 1
    return f"{number:,.2f}{SUFFIXES[size]}"

# --- Speed ---

def full_sets(den: dict) -> int:
    found = set(den["found"])
    return sum(found.issuperset(members) for members in SETS.values())

def boost(den: dict) -> float:
    """How much faster everything is because of the rank and the collection."""
    return RANK_SPEED ** den["rank"] * (1 + FIND_SPEED * len(den["found"]) + SET_SPEED * full_sets(den))

def each(key: str) -> float:
    """Essence per second of one creature, without any boost."""
    creature = CREATURES[key]
    return TIER_VALUES[creature.tier - 1][1] * RARITY[creature.rarity][1]

def speed(den: dict, mood: str) -> float:
    """Essence per second."""
    return sum(each(key) * count for key, count in den["creatures"].items()) * boost(den) * MOOD_SPEED[mood]

def gain(den: dict, essence: float):
    den["essence"] += essence
    den["total"] += essence

def pat_value(den: dict, mood: str) -> float:
    """A pat stays useful, because it also brings some seconds of what the creatures gather."""
    return boost(den) + PAT_SECONDS * speed(den, mood)

def pat(den: dict, mood: str, user_id: int) -> float | None:
    """Returns what an omen brought, if one came."""
    gain(den, pat_value(den, mood))
    den["pats"][str(user_id)] = den["pats"].get(str(user_id), 0) + 1
    if random.random() >= OMEN_CHANCE:
        return None
    found = max(speed(den, mood) * OMEN_SECONDS, 50 * boost(den))
    gain(den, found)
    return found

# --- Calling creatures ---

def living(den: dict, tier: int) -> int:
    """How many creatures of this tier live here, from both worlds."""
    return sum(count for key, count in den["creatures"].items() if CREATURES[key].tier == tier)

def price(den: dict, tier: int, count: int = 1) -> int:
    start = living(den, tier)
    return math.ceil(sum(TIER_VALUES[tier - 1][0] * PRICE_GROWTH ** (start + step) for step in range(count)))

def open_tiers(den: dict) -> int:
    return min(TIERS, FIRST_TIERS + den["rank"])

def known_tiers(den: dict) -> int:
    """The highest tier people can call from: one above what lives here, if the rank allows it."""
    highest = max((CREATURES[key].tier for key in den["creatures"]), default=0)
    return min(highest + 1, open_tiers(den))

def draw(den: dict, world: str, tier: int) -> str:
    """A random creature from a set. Rare ones are harder to get, but a long dry spell always ends."""
    members, name = SETS[world, tier], f"{world}:{tier}"
    missing = [key for key in members if key not in den["found"]]
    pool = missing if missing and den["dry"].get(name, 0) >= LUCKY_CALL else members
    key = random.choices(pool, [RARITY[CREATURES[key].rarity][0] for key in pool])[0]
    den["dry"][name] = 0 if key in missing or not missing else den["dry"].get(name, 0) + 1
    return key

def call(den: dict, world: str, tier: int, count: int, user_id: int) -> tuple[list[str], list[str]]:
    """Calls creatures into the den. Returns (all of them, the ones never seen before)."""
    if world not in WORLDS or not 1 <= tier <= known_tiers(den) or count not in (1, 10):
        raise ActionError("❌ The den can't reach that far yet.")
    cost = price(den, tier, count)
    if den["essence"] < cost:
        raise ActionError(f"❌ That takes {short(cost)} 🔮 and the den has {short(den['essence'])}.")
    den["essence"] -= cost
    came, new = [], []
    for _ in range(count):
        key = draw(den, world, tier)
        came.append(key)
        den["creatures"][key] = den["creatures"].get(key, 0) + 1
        if key not in den["found"]:
            den["found"].append(key)
            den["finds"][str(user_id)] = den["finds"].get(str(user_id), 0) + 1
            new.append(key)
    return came, new

def is_full(den: dict, world: str, tier: int) -> bool:
    return set(den["found"]).issuperset(SETS[world, tier])

# --- Advancing ---

def goal(den: dict) -> tuple[float, int] | None:
    """The essence and the different creatures the next rank takes. None at the last one."""
    return ADVANCES[den["rank"]] if den["rank"] < len(ADVANCES) else None

def can_advance(den: dict) -> bool:
    needed = goal(den)
    return needed is not None and den["total"] >= needed[0] and len(den["found"]) >= needed[1]

def advance(den: dict, mood: str) -> list[int]:
    """Starts over at the next rank, but keeps the collection. Returns who helped since the last one."""
    if goal(den) is None:
        raise ActionError("❌ This is the highest rank there is.")
    if not can_advance(den):
        essence, finds = goal(den)
        raise ActionError(f"❌ That takes {short(essence)} 🔮 gathered and {finds} different creatures found.")
    if mood != "happy":
        raise ActionError("💧 The ritual only works while the pet is happy. Take care of it first.")
    helpers = [int(user_id) for user_id in den["pats"]]
    den.update(essence=0, total=0, rank=den["rank"] + 1, creatures={}, pats={})
    return helpers
