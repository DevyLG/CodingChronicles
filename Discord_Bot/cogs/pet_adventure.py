"""The rules of adventures: a team of pets collects materials in a world, also while its owner is away, and those make the pets stronger.

An adventure is a part of the pet's saved state (see cogs/pet.py), these keys of the same dict:
pets: {creature: [level, stars, color]} of everyone who lives with the owner, team: [who goes along with the main pet],
trip: {world, bag (materials collected so far), egg (0 to 1, how close the next egg is)}, open: the highest world, bag_level,
materials: {world: how many}, eggs: {world: how many}, dry: {world: eggs in a row without a new pet}, rank,
grown: {creature: the stage it had when its owner last started over}, scale: how many levels there were when this was saved,
copies: {creature: how many extra ones hatched, for a star or a trade}, porter: how many full backpacks are carried home by themselves,
carried: how many were since the owner last unloaded, guild: the level of their pet guild (0 without one).
A shiny pet has a * behind its color.
Worlds are text in these dicts, because JSON has no number keys.
"""
import math
import random
import time
from typing import NamedTuple
from cogs.live import ActionError
from cogs.pet_creatures import CREATURES, SETS, WORLDS as GROUPS

class World(NamedTuple):
    name: str
    emoji: str      # Of its material
    material: str
    needs: int      # Team strength that opens it
    worth: float    # Coins for one of its materials

# The pets of tier 3 live in the third world, and so on
WORLDS = (
    World("Lantern Harbor", "🐚", "Shells", 0, 0.10),
    World("Mushroom Hollow", "🍄", "Spores", 90, 0.15),
    World("Bone Dunes", "🦴", "Bone Dust", 260, 0.20),
    World("Frozen Library", "📜", "Old Pages", 700, 0.25),
    World("Ember Caldera", "🔥", "Embers", 1_800, 0.30),
    World("Sunken Cathedral", "🔔", "Drowned Bells", 4_500, 0.35),
    World("Moonlit Festival", "🏮", "Paper Lights", 11_000, 0.40),
    World("Shattered Sky", "🪶", "Sky Feathers", 26_000, 0.45),
    World("Crimson Tower", "💎", "Red Crystals", 60_000, 0.50),
    World("Edge of Dreams", "✨", "Stardust", 130_000, 0.60),
)

# --- Numbers ---

# rarity -> (chance compared to the others, how strong it is, its power, how it is shown)
RARITY = {"common": (10, 1, 0.10, "⚪"), "rare": (5, 1.5, 0.20, "🔵"), "legendary": (2.5, 2.5, 0.35, "🟡")}
STRENGTH, TIER_STRENGTH, LEVEL_STRENGTH, STAR_STRENGTH = 10, 1.6, 1.045, 0.10
LEAD = 1.5              # The main pet counts for this much more
MAX_LEVEL, MAX_STARS = 100, 5
LEVEL_COST, LEVEL_GROWTH = 4.5, 1.074
# A pet grows up at these levels. Each stage looks better, and makes its strength and power this much bigger
STAGES = (("Baby", 1), ("Kid", 10), ("Teen", 25), ("Adult", 50), ("Champion", 75), ("Mythic", 100))
STAGE_BONUS = 0.06
TEAM_SIZES = {0: 3, 2: 4, 5: 5}  # rank -> how many can go, with the main pet
RATE = 60               # Materials per hour
BAG, BAG_STEP = 360, 120
BAG_COST, BAG_GROWTH, MAX_BAG = 40, 1.2, 30
EGG_HOURS = 3
LUCKY_EGG = 4           # After this many eggs in a row without someone new, the next one has someone new
SPARE = 25              # Materials for letting an extra pet go
SHINY_CHANCE, SHINY_BONUS = 0.01, 0.10  # For every egg. A shiny pet is this much stronger
PORTER_PRICES = (1_000, 2_500, 6_000, 12_000, 25_000)  # Each one carries one more full backpack home while the owner is away
GUILD_SPEED = 0.02      # Everything is this much faster for each guild level after the first
MOOD_SPEED = {"happy": 1.25, "okay": 1, "sad": 0.6}
FIND_COINS, SET_COINS = 10, 100  # Times the world
BOOSTS = {"loot": 2, "speed": 2, "luck": 2, "rally": 1.5}  # While they last. How to get them is in cogs/pet_rewards.py

RANKS = ("Sleeper", *(f"Sequence {number}" for number in range(9, -1, -1)))
# (team strength, different pets) for each time someone starts over. Tried out with a simulation
ADVANCES = ((800, 16), (2_500, 36), (7_500, 58), (21_000, 82), (60_000, 108), (150_000, 135), (330_000, 160), (650_000, 185), (1_100_000, 210), (1_700_000, 240))
RANK_SPEED = 0.20       # Everything is this much faster with each rank, and the backpack this much bigger, so it takes as long to fill
RANK_COINS = 0.05       # And its owner earns this much more coins
ADVANCE_COINS = 200     # Times the new rank
# rank -> what the main pet can wear or visit from then on. Names from cogs/pet_art.py
REWARDS = {1: "tophat", 3: "fogpalace", 5: "halo", 7: "shadowrealm", 9: "eclipse", 10: "throne"}

# --- Powers ---

# power -> (emoji, name, what it does)
POWERS = {
    "loot": ("📦", "Gatherer", "more materials when you unload"),
    "speed": ("👟", "Runner", "faster collecting"),
    "bag": ("🎒", "Packer", "more room in the backpack"),
    "eggs": ("🪺", "Nester", "finds eggs faster"),
    "luck": ("🍀", "Charm", "better odds for rare and legendary pets"),
    "sell": ("💰", "Trader", "more coins for materials"),
    "cheap": ("📚", "Teacher", "cheaper levels"),
    "strength": ("⚔️", "Fighter", "more team strength"),
    "care": ("🧸", "Friend", "the main pet stays happy longer"),
    "cheer": ("📣", "Cheerleader", "makes every other power stronger"),
}
# condition -> (how it reads, whether it holds right now). A test gets (state, its species, the whole team, how full the backpack is)
TESTS = {
    "always": ("", lambda s, me, team, full: True),
    "happy": ("while your main pet is happy", lambda s, me, team, full: feeling(s) == "happy"),
    "gloomy": ("while your main pet isn't happy", lambda s, me, team, full: feeling(s) != "happy"),
    "home": ("in its home world", lambda s, me, team, full: s["trip"]["world"] == CREATURES[me].tier),
    "away": ("outside its home world", lambda s, me, team, full: s["trip"]["world"] != CREATURES[me].tier),
    "deep": ("in worlds 8 to 10", lambda s, me, team, full: s["trip"]["world"] >= 8),
    "shallow": ("in worlds 1 to 3", lambda s, me, team, full: s["trip"]["world"] <= 3),
    "fresh": ("while the backpack is less than a third full", lambda s, me, team, full: full < 1 / 3),
    "heavy": ("while the backpack is more than half full", lambda s, me, team, full: full > 1 / 2),
    "fog": ("next to a pet from The Gray Fog", lambda s, me, team, full: any(CREATURES[p].world == "fog" for p in team if p != me)),
    "realm": ("next to a pet from The Dream Realm", lambda s, me, team, full: any(CREATURES[p].world == "realm" for p in team if p != me)),
    "arc": ("next to a pet from The Endless Arc", lambda s, me, team, full: any(CREATURES[p].world == "arc" for p in team if p != me)),
    "mixed": ("when the team has pets from all three groups", lambda s, me, team, full: {CREATURES[p].world for p in team} >= set(GROUPS)),
    "pure": ("when the whole team is from its group", lambda s, me, team, full: {CREATURES[p].world for p in team} == {CREATURES[me].world}),
    "commons": ("with two or more common pets", lambda s, me, team, full: sum(CREATURES[p].rarity == "common" for p in team) >= 2),
    "legends": ("next to another legendary pet", lambda s, me, team, full: any(CREATURES[p].rarity == "legendary" for p in team if p != me)),
    "only": ("as the only legendary pet in the team", lambda s, me, team, full: sum(CREATURES[p].rarity == "legendary" for p in team) == 1),
    "solo": ("when it goes alone", lambda s, me, team, full: len(team) == 1),
    "weekend": ("on weekends", lambda s, me, team, full: time.localtime(s["at"]).tm_wday >= 5),
    "dressed": ("while your main pet wears a hat", lambda s, me, team, full: s["hat"] is not None),
    "trained": ("from level 30", lambda s, me, team, full: s["pets"][me][0] >= 30),
    "starred": ("with 3 or more stars", lambda s, me, team, full: s["pets"][me][1] >= 3),
    "collector": ("once you have 100 pets", lambda s, me, team, full: len(s["pets"]) >= 100),
    "lead": ("as your main pet", lambda s, me, team, full: team[0] == me),
    "follow": ("when another pet leads", lambda s, me, team, full: team[0] != me),
}
# One for each legendary pet: creature: title, power, how much, condition. No two do the same
SPECIALS_TEXT = """
tarot_hare: Lucky Draw, luck 60 fresh
lucky_clown: Bad Jokes, cheer 60 gloomy
secret_prayer: Whispered Name, eggs 50 fog
fog_dweller: Lost Trail, loot 40 shallow
psychic_jelly: Shared Dream, speed 50 pure
midnight_poet: Verse for Two, care 80 legends
rose_bishop: Thorned Garden, eggs 55 pure
living_grimoire: Marginal Notes, cheap 25 home
parasite_worm: Stolen Hour, speed 60 heavy
desire_apostle: Tempting Offer, sell 70 gloomy
hanged_acolyte: Upside Down, loot 70 solo
mirror_maiden: Double Image, loot 45 legends
time_worm: Yesterday's Egg, eggs 60 trained
scholar_of_yore: Lecture, cheap 20 commons
attendant_of_mysteries: Pulled Strings, strength 40 follow
queen_of_red_moon: Red Bloom, eggs 70 weekend
chained_moon: Locked Vault, bag 60 home
angel_of_imagination: Daydream, luck 50 happy
lord_in_the_fog: Above the Fog, cheer 50 lead
the_fool: Zero to Ten, luck 90 only
glass_moth: Fragile Luck, luck 45 commons
marvelous_chest: Room Inside, bag 40 always
echo_shade: Second Echo, loot 35 follow
lost_sleeper: Deep Sleep, care 120 lead
silent_puppet: Quiet Work, speed 70 solo
weaver_hatchling: First Thread, eggs 40 shallow
obsidian_panther: Night Prowl, speed 55 dressed
memory_keeper: Kept Lesson, cheap 25 starred
lord_of_ash: From the Embers, loot 65 heavy
mimic_library: Eaten Shelf, bag 80 only
black_knight: Oathbound, strength 50 lead
soul_eating_tree: Deep Roots, loot 55 home
shadow_fiend: Last One Standing, strength 90 solo
winter_beast: Frozen Coin, sell 50 weekend
dragon_of_dread: Terror, strength 55 deep
moonlight_huntress: Moon Hunt, luck 55 weekend
king_of_swords: Court of Blades, strength 65 legends
queen_of_shadows: Royal Purse, sell 80 dressed
weaver_of_fate: Woven Fate, luck 65 collector
lord_of_shadows: Shadow Legion, strength 45 collector
ninja_fox_kit: Shadow Steps, speed 45 arc
straw_hat_monkey: Big Crew, cheer 45 mixed
thunderclap_squirrel: One Strike, speed 80 fresh
magical_lamb: Friendship, care 90 mixed
little_hero_hare: Go Beyond, strength 50 trained
blindfold_snow_leopard: Untouchable, strength 70 only
golden_aura_monkey: Power Up, strength 75 starred
odd_jobs_samurai_pup: Side Job, sell 40 commons
moonfang_wolf: Crescent Slash, speed 50 realm
steel_arm_lion: Equal Trade, sell 55 trained
blazing_heart_owl: Set Your Heart, cheer 55 happy
devil_contract_fox: Fine Print, loot 80 gloomy
fire_fist_phoenix: Rise Again, eggs 55 deep
moon_princess_rabbit: Moonlight, care 100 weekend
seven_wish_serpent: Seven Wishes, luck 70 mixed
cursed_king_tiger: Cursed Realm, strength 85 home
nine_tailed_kitsune: Nine Tails, cheer 65 starred
rumbling_bear: Heavy Steps, bag 70 deep
sun_god_monkey: Drums of Joy, cheer 75 collector
silver_instinct_dragon: No Thinking, speed 65 deep
oni_tiger: Oni Boss, strength 60 commons
"""

class Special(NamedTuple):
    title: str
    power: str
    amount: float
    test: str

def read_specials(text: str) -> dict[str, Special]:
    specials = {}
    for line in text.strip().splitlines():
        key, rest = line.split(": ")
        title, effect = rest.rsplit(", ", 1)
        power, amount, test = effect.split()
        specials[key] = Special(title, power, int(amount) / 100, test)
    return specials

SPECIALS = read_specials(SPECIALS_TEXT)

def deal_powers() -> dict[str, str]:
    """Every set of ten has each power once, and it is another pet's turn in every world."""
    names = list(POWERS)
    powers = {key: names[place] for place, key in enumerate(key for key, creature in CREATURES.items() if not creature.world)}
    for (group, tier), keys in SETS.items():
        for place, key in enumerate(keys):
            powers[key] = names[(place + 3 * tier + 7 * list(GROUPS).index(group)) % len(names)]
    return powers

POWER_OF = deal_powers()

def power_amount(state: dict, key: str) -> float:
    """How much its power gives, or would give if it is somebody new."""
    stars = state["pets"].get(key, (1, 0))[1]
    return RARITY[CREATURES[key].rarity][2] * (1 + STAR_STRENGTH * stars) * (1 + STAGE_BONUS * stage(state, key))

def stage(state: dict, key: str) -> int:
    """A place in STAGES. Starting over takes the levels, but nobody gets younger."""
    level = state["pets"].get(key, (1,))[0]
    return max(state.get("grown", {}).get(key, 0), max(index for index, (_, needed) in enumerate(STAGES) if level >= needed))

def is_shiny(state: dict, key: str) -> bool:
    return str(state["pets"][key][2]).endswith("*")

def make_shiny(state: dict, key: str, shiny: bool = True):
    state["pets"][key][2] = str(state["pets"][key][2]).rstrip("*") + "*" * shiny

def home(key: str) -> int:
    """The world whose materials it needs. The four starters live in the first one."""
    return max(1, CREATURES[key].tier)

# --- The state ---

def new_adventure(species: str) -> dict:
    return {
        "pets": {species: [1, 0, random.choice(CREATURES[species].colors)]}, "team": [], "trip": {"world": 1, "bag": 0, "egg": 0}, "open": 1,
        "bag_level": 0, "materials": {}, "eggs": {}, "dry": {}, "rank": 0, "grown": {}, "scale": MAX_LEVEL,
        "copies": {}, "porter": 0, "carried": 0, "guild": 0
    }

def rescale(state: dict):
    """Pets had 50 levels before, and one of those is worth three now."""
    if state.get("scale") != MAX_LEVEL:
        state["scale"] = MAX_LEVEL
        state.setdefault("grown", {})
        for pet in state["pets"].values():
            pet[0] = min(MAX_LEVEL, 1 + 3 * (pet[0] - 1))

def combine(saves: list[dict]) -> dict:
    """One save out of the ones someone had in different servers. The furthest one leads, and nothing the others found is lost."""
    best, *others = sorted(saves, key=lambda state: (state["rank"], state["open"], state["xp"]), reverse=True)
    for state in others:
        trip = state["trip"]
        add(state["materials"], trip["world"], int(trip["bag"]))
        for key, (level, stars, color) in state["pets"].items():
            mine = best["pets"].setdefault(key, [level, stars, color])
            mine[:2] = max(mine[0], level), max(mine[1], stars)
        for kind in ("materials", "eggs"):
            for world, amount in state[kind].items():
                best[kind][world] = best[kind].get(world, 0) + amount
        best["owned"] += [key for key in state["owned"] if key not in best["owned"]]
    return best

def boost(state: dict, kind: str, at: float = None) -> float:
    """How many times better something is because of a boost, at this moment or another one."""
    return BOOSTS[kind] if state.get("boosts", {}).get(kind, 0) > (state["at"] if at is None else at) else 1

def speed_boost(state: dict, at: float = None) -> float:
    return boost(state, "speed", at) * boost(state, "rally", at)

def count(state: dict, kind: str, amount: int = 1):
    """Counts something for the quests that are about it."""
    quests = state.get("quests") or {"daily": (), "weekly": None}
    for quest in (*quests["daily"], quests["weekly"]):
        if quest and quest[0] == kind:
            quest[2] += amount
    # And for the guild's quests, which add up what everyone in it did this week
    week = time.strftime("%G-%V", time.localtime(state["at"]))
    if state.get("week", {}).get("id") != week:
        state["week"] = {"id": week, "did": {}, "paid": []}
    state["week"]["did"][kind] = state["week"]["did"].get(kind, 0) + amount

HAPPY, SAD = 70, 35 # Average of the main pet's needs

def feeling(state: dict) -> str:
    needs = state["needs"].values()
    average = sum(needs) / len(needs)
    if average < SAD or min(needs) < 10:
        return "sad"
    return "happy" if average >= HAPPY else "okay"

def whole_team(state: dict) -> list[str]:
    return [state["species"], *state["team"]]

def team_size(state: dict) -> int:
    return max(size for rank, size in TEAM_SIZES.items() if state["rank"] >= rank)

def bonuses(state: dict, full: float = 0) -> dict[str, float]:
    """What the team's powers add up to right now, like {"loot": 0.3} for 30% more."""
    team = whole_team(state)
    total = dict.fromkeys(POWERS, 0.0)
    for key in team:
        total[POWER_OF[key]] += power_amount(state, key)
        special = SPECIALS.get(key)
        if special and TESTS[special.test][1](state, key, team, full):
            total[special.power] += special.amount
    cheer = total.pop("cheer")
    return {power: amount * (1 + cheer) for power, amount in total.items()} | {"cheer": cheer}

def fight(state: dict, key: str) -> float:
    """How strong one pet is by itself."""
    creature, (level, stars, _) = CREATURES[key], state["pets"][key]
    return STRENGTH * TIER_STRENGTH ** (home(key) - 1) * RARITY[creature.rarity][1] * LEVEL_STRENGTH ** (level - 1) * (1 + STAR_STRENGTH * stars) * (1 + STAGE_BONUS * stage(state, key)) * (1 + SHINY_BONUS * is_shiny(state, key))

def strength(state: dict) -> int:
    alone = sum(fight(state, key) for key in whole_team(state)) + (LEAD - 1) * fight(state, state["species"])
    return round(alone * (1 + bonuses(state)["strength"]))

def capacity(state: dict) -> int:
    return round((BAG + BAG_STEP * state["bag_level"]) * (1 + bonuses(state)["bag"]) * (1 + RANK_SPEED * state["rank"]))

def rate(state: dict, extra: dict = None) -> float:
    """Materials per hour, without boosts. A team that is much stronger than its world needs is up to twice as fast."""
    extra = extra or bonuses(state, state["trip"]["bag"] / capacity(state))
    ease = min(2, max(1, strength(state) / max(35, WORLDS[state["trip"]["world"] - 1].needs)) ** 0.5)
    return RATE * ease * (1 + extra["speed"]) * (1 + RANK_SPEED * state["rank"]) * (1 + GUILD_SPEED * max(0, state.get("guild", 0) - 1)) * MOOD_SPEED[feeling(state)]

def travel(state: dict, seconds: float) -> float:
    """Collects for this long, or until the backpack is full. Returns how long that took."""
    trip, room = state["trip"], capacity(state)
    if trip["bag"] >= room:
        if state.get("carried", 0) >= state.get("porter", 0):
            return seconds
        unload(state)
        state["carried"] += 1
    extra = bonuses(state, trip["bag"] / room)
    speed = rate(state, extra) * speed_boost(state) / 3600
    spent = min(seconds, (room - trip["bag"]) / speed)
    trip["bag"] = min(room, trip["bag"] + speed * spent) if spent == seconds else room
    trip["egg"] += spent / 3600 / EGG_HOURS * (1 + extra["eggs"])
    whole = int(trip["egg"])
    if whole:
        trip["egg"] -= whole
        add(state["eggs"], trip["world"], whole)
    return spent

def add(counts: dict, world: int, amount: int):
    counts[str(world)] = counts.get(str(world), 0) + amount

def seconds_left(state: dict) -> float:
    """About how long until the backpack is full."""
    missing, speed, at = max(0, capacity(state) - state["trip"]["bag"]), rate(state) / 3600, state["at"]
    for end in sorted(state.get("boosts", {}).get(kind, 0) for kind in ("speed", "rally")):
        if end > at and missing:
            found = min(missing, (end - at) * speed * speed_boost(state, at))
            at, missing = at + found / speed / speed_boost(state, at), missing - found
    return at - state["at"] + missing / speed

# --- What people do ---

def unload(state: dict) -> tuple[int, int]:
    """Returns (how many materials, from which world)."""
    trip = state["trip"]
    amount = int(trip["bag"] * (1 + bonuses(state, trip["bag"] / capacity(state))["loot"]) * boost(state, "loot"))
    if amount:
        add(state["materials"], trip["world"], amount)
        count(state, "unload", amount)
        trip["bag"] = 0
    return amount, trip["world"]

def unload_by_hand(state: dict) -> tuple[int, int]:
    """The porter only works this often until the owner comes back, so there is a reason to."""
    state["carried"] = 0
    return unload(state)

def upgrade_porter(state: dict) -> int:
    """Returns how many backpacks it carries now. The owner pays before this."""
    if state["porter"] >= len(PORTER_PRICES):
        raise ActionError("❌ Your porter can't carry any more.")
    state["porter"] += 1
    return state["porter"]

def go_to(state: dict, world: int):
    if not 1 <= world <= state["open"]:
        raise ActionError("🔒 That world isn't open yet. Make your team stronger first.")
    unload(state)
    state["trip"]["world"] = world

def explore_further(state: dict) -> list[int]:
    """Opens every world the team is strong enough for. Returns the new ones."""
    before, now = state["open"], strength(state)
    while state["open"] < len(WORLDS) and now >= WORLDS[state["open"]].needs:
        state["open"] += 1
    return list(range(before + 1, state["open"] + 1))

def hatch(state: dict, world: int) -> tuple[str, str, bool]:
    """Opens an egg. Returns (who was inside, "new" or "copy", whether it is shiny)."""
    eggs, name = state["eggs"], str(world)
    if eggs.get(name, 0) < 1:
        raise ActionError("🥚 There's no egg to hatch.")
    eggs[name] -= 1
    if not eggs[name]:
        del eggs[name]
    count(state, "hatch")
    inside = [key for group in GROUPS for key in SETS[group, world]]
    missing = [key for key in inside if key not in state["pets"]]
    pool = missing if missing and state["dry"].get(name, 0) >= LUCKY_EGG else inside
    luck = (1 + bonuses(state)["luck"]) * boost(state, "luck")
    chances = [RARITY[CREATURES[key].rarity][0] * (1 if CREATURES[key].rarity == "common" else luck) for key in pool]
    key = random.choices(pool, chances)[0]
    state["dry"][name] = 0 if key in missing else state["dry"].get(name, 0) + 1
    if key in missing:
        receive(state, key)
    else:
        state["copies"][key] = state["copies"].get(key, 0) + 1
    shiny = random.random() < SHINY_CHANCE
    if shiny:  # A shiny copy makes the one they have shiny
        make_shiny(state, key)
    return key, "new" if key in missing else "copy", shiny

def use_copies(state: dict, key: str, amount: int):
    if state["copies"].get(key, 0) < amount or amount < 1:
        raise ActionError(f"❌ There's no extra {CREATURES[key].name} for that. You get one when it hatches again.")
    state["copies"][key] -= amount
    if not state["copies"][key]:
        del state["copies"][key]

def can_fuse(state: dict, key: str) -> int:
    """How many extra ones can become stars."""
    return min(state["copies"].get(key, 0), MAX_STARS - state["pets"][key][1]) if key in state["pets"] else 0

def fuse(state: dict, key: str) -> int:
    """Turns an extra one into a star. Returns how many stars it has now."""
    if key in state["pets"] and state["pets"][key][1] >= MAX_STARS:
        raise ActionError(f"❌ It already has all {MAX_STARS} stars. You can still trade the extra ones.")
    use_copies(state, key, 1)
    state["pets"][key][1] += 1
    count(state, "fuse")
    return state["pets"][key][1]

def fuse_all(state: dict) -> int:
    """Returns how many stars that gave."""
    total = 0
    for key in list(state["copies"]):
        for _ in range(can_fuse(state, key)):
            fuse(state, key)
            total += 1
    if not total:
        raise ActionError("❌ There's nothing to fuse right now. Hatch more eggs to find a pet twice.")
    return total

def release(state: dict, key: str) -> int:
    """Lets all extra ones go. Returns the materials that gives."""
    amount = state["copies"].get(key, 0)
    use_copies(state, key, amount)
    add(state["materials"], home(key), SPARE * amount)
    return SPARE * amount

def full_set(state: dict, group: str, world: int) -> bool:
    return all(key in state["pets"] for key in SETS[group, world])

def level_cost(state: dict, key: str, levels: int = 1) -> int:
    level = state["pets"][key][0]
    whole = sum(LEVEL_COST * LEVEL_GROWTH ** (level - 1 + step) for step in range(levels))
    return math.ceil(whole / (1 + bonuses(state)["cheap"]))

def level_up(state: dict, key: str, levels: int = 1) -> int:
    """Returns the new level."""
    if key not in state["pets"]:
        raise ActionError("❌ You don't have that pet.")
    if state["pets"][key][0] + levels > MAX_LEVEL:
        raise ActionError(f"❌ Level {MAX_LEVEL} is the highest there is.")
    world, cost = WORLDS[home(key) - 1], level_cost(state, key, levels)
    have = state["materials"].get(str(home(key)), 0)
    if have < cost:
        raise ActionError(f"❌ That takes {cost:,} {world.emoji} {world.material} and you have {have:,}. They come from {world.name}.")
    state["materials"][str(home(key))] = have - cost
    state["pets"][key][0] += levels
    count(state, "level", levels)
    return state["pets"][key][0]

def join(state: dict, key: str):
    """Adds a pet to the team, or sends it home."""
    if key == state["species"] or key not in state["pets"]:
        raise ActionError("❌ Your main pet always goes along.")
    if key in state["team"]:
        state["team"].remove(key)
    elif len(state["team"]) + 1 >= team_size(state):
        raise ActionError(f"❌ Your team is full. {team_size(state)} pets can go right now, so send one home first.")
    else:
        state["team"].append(key)

def lead(state: dict, key: str):
    """Makes another pet the main pet. The two trade places if it was in the team."""
    if key not in state["pets"]:
        raise ActionError("❌ You don't have that pet.")
    if key in state["team"]:
        state["team"][state["team"].index(key)] = state["species"]
    state["species"] = key

# --- What the developer can do ---

def receive(state: dict, key: str, level: int = 1, stars: int = 0, color: str = None):
    state["pets"][key] = [level, stars, color or random.choice(CREATURES[key].colors)]

def edit(state: dict, key: str, level: int = None, stars: int = None, color: str = None):
    """Only changes what is given."""
    pet = state["pets"][key]
    if level is not None:
        state["grown"].pop(key, None)  # So a lower level also makes it younger
    shiny = is_shiny(state, key)
    pet[:] = [new if new is not None else old for old, new in zip(pet, (level, stars, color))]
    make_shiny(state, key, shiny)

def take_away(state: dict, key: str):
    """The strongest pet of the team takes over if it was the main pet."""
    if key not in state["pets"]:
        raise ActionError("❌ They don't have that pet.")
    if len(state["pets"]) == 1:
        raise ActionError("❌ That's their only pet. Use `/petadmin reset` to let them start over.")
    if key == state["species"]:
        lead(state, max(state["team"] or [other for other in state["pets"] if other != key], key=lambda other: fight(state, other)))
    if key in state["team"]:
        state["team"].remove(key)
    del state["pets"][key]
    state["grown"].pop(key, None)
    state["copies"].pop(key, None)

def strongest_team(state: dict):
    others = sorted((key for key in state["pets"] if key != state["species"]), key=lambda key: -fight(state, key))
    state["team"] = others[:team_size(state) - 1]

def worth(state: dict, world: int, amount: int) -> int:
    return int(amount * WORLDS[world - 1].worth * (1 + bonuses(state)["sell"]))

def sell(state: dict, worlds: list[int]) -> int:
    """Sells everything from these worlds. Returns the coins."""
    coins = sum(worth(state, world, state["materials"].pop(str(world), 0)) for world in worlds)
    if not coins:
        raise ActionError("❌ There's nothing to sell.")
    return coins

def bag_cost(state: dict) -> int:
    return round(BAG_COST * BAG_GROWTH ** state["bag_level"])

# --- Starting over ---

def goal(state: dict) -> tuple[int, int] | None:
    """The team strength and different pets the next rank takes. None at the last one."""
    return ADVANCES[state["rank"]] if state["rank"] < len(ADVANCES) else None

def can_advance(state: dict) -> bool:
    needed = goal(state)
    return needed is not None and strength(state) >= needed[0] and len(state["pets"]) >= needed[1]

def advance(state: dict):
    """Starts over at the next rank. Every pet stays as grown up as it is, but back at level 1."""
    if goal(state) is None:
        raise ActionError("❌ This is the highest rank there is.")
    if not can_advance(state):
        needed, pets = goal(state)
        raise ActionError(f"❌ That takes a team strength of {needed:,} and {pets} different pets.")
    if feeling(state) != "happy":
        raise ActionError("💧 The ritual only works while your main pet is happy. Take care of it first.")
    state["grown"] = {key: grown for key in state["pets"] if (grown := stage(state, key))}
    for pet in state["pets"].values():
        pet[0] = 1
    state.update(rank=state["rank"] + 1, materials={}, bag_level=0, open=1, trip={"world": 1, "bag": 0, "egg": state["trip"]["egg"]})
