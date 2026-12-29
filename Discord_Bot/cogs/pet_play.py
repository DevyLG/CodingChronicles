"""The rules of the games around the pets: fishing, the daily puzzle, the dungeon, battles, trips together, trading, badges and guild quests.

What they keep is a part of the pet's saved state too (see cogs/pet.py), these keys of the same dict:
trades: [day, how many that day], fishing: {day, casts, rod, caught: {fish: [how many, the longest in cm]}, line: {world, pull} while one is on it},
puzzle: {day, streak, right}, dungeon: {day, runs, best, run: {floor, health, coins} during one},
battles: {day, paid, won, lost}, coop: {with, ends, mixed} during a trip together.
"""
import random
import time
from typing import NamedTuple
from cogs import pet_adventure as rules
from cogs import pet_rewards as rewards
from cogs.live import ActionError
from cogs.pet_creatures import CREATURES, SETS, WORLDS as GROUPS

def start_day(kept: dict, now: int, **counts):
    """Sets the counts of a day back when a new one starts."""
    if kept.get("day") != rewards.today(now):
        kept.update(day=rewards.today(now), **counts)

def find_creature(text: str) -> str:
    """Discord sends the key of what was picked from the list, but people can also type a name themselves."""
    wanted = text.strip().lower()
    for key, creature in CREATURES.items():
        if wanted in (key, creature.name.lower()):
            return key
    raise ActionError("❌ I don't know that pet. Pick one from the list that shows up while you type.")

# --- Fishing ---

BAIT = 20  # Casts a day
ESCAPES, ROD_HELP = 0.28, 0.035  # The chance that a fish gets away each time someone waits, and how much less with each rod
ROD_PRICES = (200, 500, 1_000, 2_500, 5_000)
MAX_PULL = 3
WAITING = 2.2  # How much likelier rare and legendary fish get with every wait
FISH_COINS, NEW_FISH_COINS = {"common": 4, "rare": 14, "legendary": 45}, 20
FISH_ODDS = {"common": 10, "rare": 3, "legendary": 0.6}
# Four for each world, in the order of the worlds: two common ones, a rare one and a legendary one
FISH_NAMES = """
Harbor Herring, Lantern Sardine, Rope Eel, Golden Anchor Fish
Spore Minnow, Puffcap Guppy, Glowgill, Mushroom Emperor
Sand Skipper, Bone Perch, Dune Ray, Fossil Shark
Frost Smelt, Inkfin, Bookworm Eel, Frozen Oracle
Cinder Carp, Soot Goby, Magma Pike, Phoenix Koi
Bell Bream, Candle Tetra, Choir Squid, Cathedral Whale
Paper Goldfish, Festival Betta, Firework Puffer, Moon Dragonfish
Cloud Trout, Breeze Dart, Thunder Marlin, Sky Leviathan
Crimson Crab, Thorn Bass, Ruby Lionfish, Blood Moon Ray
Dream Darter, Stardust Shrimp, Nebula Jelly, Fish of Destiny
"""

class Fish(NamedTuple):
    name: str
    world: int
    rarity: str

FISH = {
    name.lower().replace(" ", "_"): Fish(name, world, rarity)
    for world, line in enumerate(FISH_NAMES.strip().splitlines(), 1) for name, rarity in zip(line.split(", "), ("common", "common", "rare", "legendary"))
}

def fishing(state: dict, now: int) -> dict:
    kept = state["fishing"]
    start_day(kept, now, casts=0)
    for key, value in {"rod": 0, "caught": {}, "line": None}.items():
        kept.setdefault(key, value)
    return kept

def cast(state: dict, now: int):
    kept = fishing(state, now)
    if kept["line"]:
        raise ActionError("🎣 There's already something on your line!")
    if kept["casts"] >= BAIT:
        raise ActionError(f"🪱 You're out of bait. You get {BAIT} more <t:{rewards.next_day(now)}:R>.")
    kept["casts"] += 1
    kept["line"] = {"world": state["trip"]["world"], "pull": 0}

def escape_chance(state: dict) -> float:
    return ESCAPES - ROD_HELP * state["fishing"].get("rod", 0)

def wait_longer(state: dict, now: int) -> bool:
    """Returns False if it got away."""
    kept = fishing(state, now)
    if not kept["line"]:
        raise ActionError("🎣 Nothing is on your line. Cast it first.")
    if kept["line"]["pull"] >= MAX_PULL:
        raise ActionError("🎣 It won't get any better than this. Reel it in!")
    if random.random() < escape_chance(state):
        kept["line"] = None
        return False
    kept["line"]["pull"] += 1
    return True

def reel_in(state: dict, wallet: dict, now: int) -> tuple[str, int, int, bool, bool]:
    """Returns (the fish, how long it is, coins, whether it's the first of its kind, whether that was the last one of its world)."""
    kept = fishing(state, now)
    line, kept["line"] = kept["line"], None
    if not line:
        raise ActionError("🎣 Nothing is on your line. Cast it first.")
    inside = [key for key, fish in FISH.items() if fish.world == line["world"]]
    odds = [FISH_ODDS[FISH[key].rarity] * (1 if FISH[key].rarity == "common" else WAITING ** line["pull"]) for key in inside]
    key = random.choices(inside, odds)[0]
    rarity = FISH[key].rarity
    length = round({"common": 15, "rare": 50, "legendary": 160}[rarity] * random.uniform(0.6, 1.6))
    count, longest = kept["caught"].get(key, (0, 0))
    kept["caught"][key] = [count + 1, max(longest, length)]
    coins = round(FISH_COINS[rarity] * (0.9 + line["world"] / 10))
    done = not count and all(fish in kept["caught"] for fish in inside)
    if not count:
        coins += NEW_FISH_COINS * line["world"]
    if done:
        rewards.give(state, "golden")
    coins = rewards.coins_for(state, coins)
    wallet["coins"] += coins
    rules.count(state, "fish")
    return key, length, coins, not count, done

# --- The daily puzzle ---

PUZZLE_COINS, PUZZLE_STREAK, PUZZLE_DAYS = 60, 10, 5  # For a right answer, and more for each day in a row up to this many
# The right answer comes first
TRIVIA = """
How many legs does a spider have? | 8 | 6 | 10 | 12
Which planet is the largest in our solar system? | Jupiter | Saturn | Neptune | Earth
What is the largest animal that ever lived? | Blue whale | Elephant | Megalodon | T. rex
How many hearts does an octopus have? | 3 | 1 | 2 | 8
What do pandas eat most? | Bamboo | Fish | Honey | Apples
Which bird can fly backwards? | Hummingbird | Penguin | Eagle | Owl
What is a group of wolves called? | Pack | Herd | School | Flock
What is a baby kangaroo called? | Joey | Cub | Calf | Kit
Which planet is known as the Red Planet? | Mars | Venus | Mercury | Uranus
How many sides does a hexagon have? | 6 | 5 | 7 | 8
What gas do plants take in from the air? | Carbon dioxide | Oxygen | Helium | Nitrogen
What is the fastest land animal? | Cheetah | Lion | Horse | Ostrich
Which ocean is the largest? | Pacific | Atlantic | Indian | Arctic
How many bones does an adult human have? | 206 | 106 | 306 | 412
What is the hardest natural material? | Diamond | Gold | Iron | Quartz
Which animal is known for changing its color? | Chameleon | Zebra | Beaver | Moose
What do bees make? | Honey | Milk | Silk | Pearls
What is frozen water called? | Ice | Steam | Fog | Dew
How many colors are usually named in a rainbow? | 7 | 5 | 6 | 9
Which metal is liquid at room temperature? | Mercury | Silver | Copper | Tin
What is the tallest animal? | Giraffe | Elephant | Camel | Moose
Which country is home to the kiwi bird? | New Zealand | Brazil | Canada | Egypt
What is a young swan called? | Cygnet | Gosling | Duckling | Chick
How many strings does a standard guitar have? | 6 | 4 | 5 | 8
What is the closest star to Earth? | The Sun | Sirius | Polaris | Vega
How many minutes are in a full day? | 1,440 | 1,240 | 2,400 | 3,600
Which instrument has 88 keys? | Piano | Guitar | Flute | Violin
What do caterpillars turn into? | Butterflies or moths | Beetles | Bees | Spiders
Which sea creature has five arms and no brain? | Starfish | Dolphin | Shark | Seal
What is the capital of Japan? | Tokyo | Kyoto | Osaka | Seoul
What is the capital of Australia? | Canberra | Sydney | Melbourne | Perth
Which animal sleeps hanging upside down? | Bat | Koala | Fox | Otter
How many teeth does an adult human usually have, wisdom teeth included? | 32 | 28 | 24 | 36
What is the smallest prime number? | 2 | 1 | 3 | 0
Which planet spins on its side? | Uranus | Mars | Earth | Jupiter
What is the longest side of a right triangle called? | Hypotenuse | Radius | Diameter | Base
What do you call an animal that eats only plants? | Herbivore | Carnivore | Omnivore | Insectivore
What color do you get from mixing blue and yellow paint? | Green | Purple | Orange | Brown
How many pieces does each player start with in chess? | 16 | 12 | 8 | 20
Which mammal can truly fly? | Bat | Flying squirrel | Lemur | Sloth
What is the chemical symbol for gold? | Au | Ag | Go | Gd
How many zeros are in one million? | 6 | 5 | 7 | 9
Which sense do dogs use most to explore? | Smell | Taste | Touch | Sight
What is a female fox called? | Vixen | Doe | Ewe | Sow
What is molten rock called once it reaches the surface? | Lava | Magma | Ash | Basalt
Which animal's black and white stripes are different on every one? | Zebra | Skunk | Badger | Panda
What is the largest desert in the world, counting cold ones? | Antarctica | Sahara | Gobi | Kalahari
How many players of one team are on a soccer field? | 11 | 9 | 10 | 12
What is the freezing point of water in Fahrenheit? | 32 | 0 | 100 | 212
Which reptile carries its home on its back? | Turtle | Gecko | Snake | Crocodile
"""

def numbers(rng: random.Random) -> tuple[str, str, list[str]]:
    start, step = rng.randint(2, 9), rng.randint(2, 9)
    kind = rng.choice(("add", "double", "squares", "growing"))
    row = {
        "add": [start + step * n for n in range(6)], "double": [start * 2 ** n for n in range(6)],
        "squares": [(start + n) ** 2 for n in range(6)], "growing": [start + step * n + n * (n - 1) // 2 for n in range(6)]
    }[kind]
    right = row[5]
    wrong = [right + off for off in rng.sample([-7, -4, -2, -1, 1, 2, 3, 5, 8], 3)]
    return f"Which number comes next? **{', '.join(map(str, row[:5]))}, ...**", str(right), list(map(str, wrong))

def letters(rng: random.Random) -> tuple[str, str, list[str]]:
    names = [CREATURES[key].name for key in CREATURES if " " in CREATURES[key].name and len(CREATURES[key].name) <= 16]
    right, *wrong = rng.sample(names, 4)
    mixed = []
    for word in right.lower().split():
        shuffled = list(word)
        rng.shuffle(shuffled)
        mixed.append("".join(shuffled))
    return f"Whose name got mixed up? **{' '.join(mixed)}**", right, wrong

def lives_in(rng: random.Random) -> tuple[str, str, list[str]]:
    group, world = rng.choice(list(SETS))
    places = [place.name for number, place in enumerate(rules.WORLDS, 1) if number != world]
    return f"In which world does the **{CREATURES[rng.choice(SETS[group, world])].name}** live?", rules.WORLDS[world - 1].name, rng.sample(places, 3)

def odd_one(rng: random.Random) -> tuple[str, str, list[str]]:
    inside, outside = rng.sample(list(GROUPS), 2)
    pick = lambda group, count: rng.sample([CREATURES[key].name for key, creature in CREATURES.items() if creature.world == group], count)
    return f"Three of these belong to **{GROUPS[inside][1]}**. Who doesn't?", pick(outside, 1)[0], pick(inside, 3)

def trivia(rng: random.Random) -> tuple[str, str, list[str]]:
    question, right, *wrong = rng.choice(TRIVIA.strip().splitlines()).split(" | ")
    return question, right, wrong

def puzzle(day: str) -> tuple[str, list[str], int]:
    """Everybody gets the same one. Returns (the question, four answers, which one is right)."""
    rng = random.Random(f"puzzle {day}")
    question, right, wrong = rng.choice((trivia, trivia, trivia, numbers, letters, lives_in, odd_one))(rng)
    answers = [right, *wrong]
    rng.shuffle(answers)
    return question, answers, answers.index(right)

def answered(state: dict, now: int) -> bool:
    return state["puzzle"].get("day") == rewards.today(now)

def answer(state: dict, wallet: dict, day: str, picked: int, now: int) -> tuple[bool, str, int]:
    """Returns (whether it was right, the right answer, coins)."""
    kept = state["puzzle"]
    if day != rewards.today(now):
        raise ActionError("🧩 That was the puzzle of another day. Use `/puzzle` for the new one.")
    if answered(state, now):
        raise ActionError(f"🧩 You already answered today. The next puzzle comes <t:{rewards.next_day(now)}:R>.")
    _, answers, right = puzzle(day)
    in_a_row = kept.get("day") == rewards.today(rewards.next_day(now) - 86400 - 43200)  # Yesterday, also when the clocks change
    kept["streak"] = (kept.get("streak", 0) if in_a_row else 0) + 1 if picked == right else 0
    kept["day"] = day
    coins = 0
    if picked == right:
        kept["right"] = kept.get("right", 0) + 1
        coins = rewards.coins_for(state, PUZZLE_COINS + PUZZLE_STREAK * min(PUZZLE_DAYS, kept["streak"] - 1))
        wallet["coins"] += coins
    return picked == right, answers[right], coins

# --- The dungeon ---

DUNGEON_RUNS = 2       # A day
FLOOR_STRENGTH, FLOOR_GROWTH = 40, 1.32
FLOOR_HARM = 18        # What a fight costs when the team is exactly as strong as the floor
BOSS_FLOORS = 5        # Every fifth floor has a boss, and the first time someone beats it there is a crate

def floor_strength(floor: int) -> float:
    return FLOOR_STRENGTH * FLOOR_GROWTH ** (floor - 1)

def dungeon(state: dict, now: int) -> dict:
    kept = state["dungeon"]
    start_day(kept, now, runs=0)
    kept.setdefault("best", 0)
    kept.setdefault("run", None)
    return kept

def first_floor(state: dict) -> int:
    """People who came far take the stairs to a floor that is still easy for them."""
    floors = [floor for floor in range(1, state["dungeon"].get("best", 0) + 1, BOSS_FLOORS) if floor_strength(floor) <= rules.strength(state) / 4]
    return max(floors, default=1)

def enter(state: dict, now: int):
    kept = dungeon(state, now)
    if kept["run"]:
        return
    if kept["runs"] >= DUNGEON_RUNS:
        raise ActionError(f"🏰 The gate is closed. You can go in {DUNGEON_RUNS} times a day, so come back <t:{rewards.next_day(now)}:R>.")
    kept["runs"] += 1
    kept["run"] = {"floor": first_floor(state), "health": 100, "coins": 0}

def guard(floor: int, day: str) -> str:
    """Who waits on a floor. Bosses are legendary."""
    wanted = [key for key, creature in CREATURES.items() if (creature.rarity == "legendary") == (floor % BOSS_FLOORS == 0)]
    return random.Random(f"{day} {floor}").choice(wanted)

def step(state: dict, wallet: dict, door: str, now: int) -> str:
    """Goes through a door, "fight" or "mystery", or leaves with "leave". Returns what happened."""
    kept = dungeon(state, now)
    run = kept["run"]
    if not run:
        raise ActionError("🏰 That run is over. Use `/dungeon` to go in again.")
    if door == "leave":
        return finish(state, wallet, run["coins"], "🚪 Your team walks out with everything it found.")
    floor, boss = run["floor"], run["floor"] % BOSS_FLOORS == 0
    who, prize, harder = CREATURES[guard(floor, kept["day"])].name, 3 + floor // 4, 1.5 if boss else 1
    if door == "mystery" and not boss:
        luck = random.random()
        if luck < 0.35:
            healed = min(30, 100 - run["health"])
            run["health"] += healed
            return climb(state, f"⛲ A quiet fountain. Your team rests and gets {healed} health back.")
        if luck < 0.65:
            run["coins"] += prize * 3
            return climb(state, f"💰 A treasure room! You find {prize * 3} coins.")
        harder, who = 1.4, f"{who} jumps out of the dark! It"
    harm = max(3, round(FLOOR_HARM * (floor_strength(floor) / max(1, rules.strength(state))) ** 0.7 * harder * random.uniform(0.8, 1.2)))
    run["health"] -= harm
    if run["health"] <= 0:
        return finish(state, wallet, run["coins"] // 2, f"💀 {who} was too strong on floor {floor}. Your team runs, and drops half of the coins.")
    run["coins"] += prize * (3 if boss else 1)
    story = f"⚔️ {who} is beaten! It cost {harm} health, and you find {prize * (3 if boss else 1)} coins."
    if boss and floor > kept["best"]:
        crate = "golden" if floor % (2 * BOSS_FLOORS) == 0 else "crate"
        rewards.give(state, crate)
        story += f"\n🏆 That's your first time past floor {floor}: you get a {rewards.name_of(crate)}!"
    return climb(state, story)

def climb(state: dict, story: str) -> str:
    kept = state["dungeon"]
    kept["best"] = max(kept["best"], kept["run"]["floor"])
    kept["run"]["floor"] += 1
    rules.count(state, "floor")
    return story

def finish(state: dict, wallet: dict, coins: int, story: str) -> str:
    coins = rewards.coins_for(state, coins)
    wallet["coins"] += coins
    state["dungeon"]["run"] = None
    return f"{story}\n🪙 You get **{coins:,}** coins."

# --- Battles ---

BEATS = {"fog": "realm", "realm": "arc", "arc": "fog"}  # Each group is stronger against another one
EDGE = 1.2
BATTLE_COINS, BATTLE_LOST_COINS, PAID_BATTLES = 25, 10, 5  # For the winner, for the other one, and how many a day pay
BLOWS = ("{} pounces", "{} strikes fast", "{} throws everything it has", "{} spins around and hits", "{} attacks from above", "{} headbutts")

def battle(one: dict, two: dict) -> tuple[int, list[str]]:
    """A friendly fight. A stronger team wins more often, but not always. Returns (0 or 1 for who won, what happened)."""
    sides, health, story = (one, two), [100, 100], []
    turn = random.randrange(2)
    ratio = (max(1, rules.strength(one)) / max(1, rules.strength(two))) ** 0.15
    while min(health) > 0:
        me, other = sides[turn], sides[1 - turn]
        key = random.choice(rules.whole_team(me))
        edge = BEATS.get(CREATURES[key].world) == CREATURES[other["species"]].world and CREATURES[key].world is not None
        lucky = random.random() < 0.12
        harm = round(22 * (ratio if turn == 0 else 1 / ratio) * random.uniform(0.6, 1.4) * (EDGE if edge else 1) * (2 if lucky else 1))
        health[1 - turn] = max(0, health[1 - turn] - harm)
        story.append(f"{'🔵' if turn == 0 else '🔴'} {random.choice(BLOWS).format('**' + CREATURES[key].name + '**')}: **-{harm}**{' 💥 Critical!' if lucky else ''}{' 🎯' if edge else ''} · {health[1 - turn]} left")
        turn = 1 - turn
    return (0 if health[0] else 1), story

def battle_result(state: dict, won: bool, now: int) -> int:
    """Returns the coins for it."""
    kept = state["battles"]
    start_day(kept, now, paid=0)
    kept["won" if won else "lost"] = kept.get("won" if won else "lost", 0) + 1
    rules.count(state, "battle")
    if kept["paid"] >= PAID_BATTLES:
        return 0
    kept["paid"] += 1
    return rewards.coins_for(state, BATTLE_COINS if won else BATTLE_LOST_COINS)

# --- Trips together ---

COOP_LASTS, COOP_WAIT = 4 * 3600, 12 * 3600  # From start to end, and from start to start
COOP_HOURS, COOP_MIXED = 3, 1.25  # Hours of collecting for each of them, and more if their main pets are from different groups
COOP_CRATE = 0.35

def coop_problem(state: dict, now: int, name: str) -> str | None:
    trip = state["coop"]
    if trip and not trip.get("done"):
        return f"❌ {name} still {'has a trip to finish' if trip['ends'] > now else 'has to collect from the last trip'} with `/coop`."
    if trip and trip["ends"] - COOP_LASTS + COOP_WAIT > now:
        return f"⏳ {name} can start another trip together <t:{trip['ends'] - COOP_LASTS + COOP_WAIT}:R>."
    return None

def coop_start(states: dict[int, dict], one: int, two: int, now: int):
    mixed = CREATURES[states[one]["species"]].world != CREATURES[states[two]["species"]].world
    for me, other in ((one, two), (two, one)):
        states[me]["coop"] = {"with": other, "ends": now + COOP_LASTS, "mixed": mixed, "world": min(states[one]["open"], states[two]["open"]), "done": False}

def coop_collect(state: dict, wallet: dict, now: int) -> list[str]:
    trip = state["coop"]
    if not trip or trip["done"]:
        raise ActionError("🧭 There's no trip to collect from. Start one with `/coop` and a friend.")
    if trip["ends"] > now:
        raise ActionError(f"🧭 Your teams are still on their way. They're back <t:{trip['ends']}:R>.")
    trip["done"] = True
    found = [rewards.gain(state, wallet, "materials", COOP_HOURS * (COOP_MIXED if trip["mixed"] else 1)), rewards.gain(state, wallet, "egg", 1, trip["world"])]
    if random.random() < COOP_CRATE:
        found.append(rewards.gain(state, wallet, "crate", 1))
    rules.count(state, "coop")
    return found

# --- Trading ---

TRADES = 5  # A day for each of them

def far_enough(state: dict, key: str) -> bool:
    """Pets from the last worlds are so strong that a new player would skip most of the game with one."""
    return rules.home(key) <= max(state["open"], *(rules.home(pet) for pet in state["pets"]))

def trade_problem(giver: dict, taker: dict, key: str, giver_name: str, taker_name: str) -> str | None:
    if not giver["copies"].get(key):
        return f"❌ {giver_name} has no extra {CREATURES[key].name}. Only pets that hatched more than once can be traded."
    if not far_enough(taker, key):
        return f"❌ {CREATURES[key].name} lives in {rules.WORLDS[rules.home(key) - 1].name}, and {taker_name} hasn't been that far yet."
    return None

def trade(giver: dict, taker: dict, give: str, want: str | None, names: tuple[str, str], now: int):
    for state, name in zip((giver, taker), names):
        if state["trades"][0] != rewards.today(now):
            state["trades"] = [rewards.today(now), 0]
        if state["trades"][1] >= TRADES:
            raise ActionError(f"❌ {name} already traded {TRADES} times today.")
    if problem := trade_problem(giver, taker, give, *names) or (want and trade_problem(taker, giver, want, *names[::-1])):
        raise ActionError(problem)
    for source, target, key in ((giver, taker, give), (taker, giver, want)):
        if not key:
            continue
        rules.use_copies(source, key, 1)
        if key in target["pets"]:
            target["copies"][key] = target["copies"].get(key, 0) + 1
        else:
            rules.receive(target, key)
    for state in (giver, taker):
        state["trades"][1] += 1

# --- Guild quests ---

GUILD_XP, GUILD_COINS = 100, 100  # For the guild once, and for everyone in it
GUILD_LEVELS = (0, 200, 500, 900, 1_400, 2_000, 2_700, 3_500, 4_400, 5_400)
# what is counted -> (what to do, how often for each person in a week)
GUILD_QUESTS = {
    "hatch": ("🥚 Hatch {} eggs", 15), "explore": ("🧭 Explore {} times", 30), "care": ("🍖 Feed, wash or play with your main pets {} times", 14),
    "level": ("⬆️ Level up pets {} times", 80), "rally": ("📣 Use the team boost {} times", 7), "fish": ("🎣 Catch {} fish", 40),
    "floor": ("🏰 Clear {} dungeon floors", 30), "battle": ("⚔️ Fight {} friendly battles", 5),
}

def this_week(now: int) -> str:
    return time.strftime("%G-%V", time.localtime(now))

def guild_level(xp: int) -> int:
    return sum(xp >= needed for needed in GUILD_LEVELS)

def guild_quests(guild: int, week: str, states: list[dict]) -> list[tuple[str, int, int]]:
    """[(kind, goal, how much everyone did together)] of three quests."""
    kinds = random.Random(f"{guild} {week}").sample(list(GUILD_QUESTS), 3)
    did = [state["week"].get("did", {}) for state in states if state.get("week", {}).get("id") == week]
    return [(kind, GUILD_QUESTS[kind][1] * max(2, len(states)), sum(counts.get(kind, 0) for counts in did)) for kind in kinds]

def guild_pay(state: dict, wallet: dict, week: str, done: list[int]) -> int:
    """Pays someone for the quests of this week that are done and that they weren't paid for. Returns how many."""
    if state["week"].get("id") != week or not state["week"]["did"]:
        return 0  # They have to have done something themselves
    fresh = [quest for quest in done if quest not in state["week"]["paid"]]
    state["week"]["paid"] += fresh
    for _ in fresh:
        rewards.give(state, "crate")
        wallet["coins"] += rewards.coins_for(state, GUILD_COINS)
    return len(fresh)

# --- Badges ---

def stats(state: dict) -> dict[str, int]:
    pets = state["pets"]
    return {
        "pets": len(pets), "legendary": sum(CREATURES[key].rarity == "legendary" for key in pets), "shiny": sum(rules.is_shiny(state, key) for key in pets),
        "stars": sum(pet[1] >= rules.MAX_STARS for pet in pets.values()), "mythic": sum(rules.stage(state, key) == len(rules.STAGES) - 1 for key in pets),
        "sets": sum(rules.full_set(state, *place) for place in SETS), "rank": state["rank"], "fish": len(state["fishing"].get("caught", {})),
        "floor": state["dungeon"].get("best", 0), "won": state["battles"].get("won", 0), "right": state["puzzle"].get("right", 0), "xp": state["xp"],
    }

# (emoji, name, which of the stats, how much)
BADGES = (
    ("🐣", "First steps", "pets", 10), ("🐾", "Collector", "pets", 100), ("📚", "Living library", "pets", 250), ("👑", "Pet professor", "pets", len(CREATURES)),
    ("🟡", "Legend hunter", "legendary", 10), ("💫", "Lucky star", "shiny", 1), ("🌈", "Shiny squad", "shiny", 5), ("⭐", "Perfect pet", "stars", 1),
    ("🔥", "Mythic", "mythic", 1), ("📖", "Page complete", "sets", 1), ("🌙", "Halfway to a god", "rank", 5), ("🌌", "Sequence 0", "rank", 10),
    ("🎣", "Angler", "fish", 12), ("🐋", "Master of the sea", "fish", len(FISH)), ("🏰", "Dungeon diver", "floor", 15), ("🗝️", "Deepest dark", "floor", 40),
    ("⚔️", "Champion", "won", 10), ("🏆", "Undefeated spirit", "won", 100), ("🧩", "Clever", "right", 7), ("🦉", "Wise owl", "right", 50), ("💞", "Soulmate", "xp", 4000),
)

def badges(state: dict) -> list[tuple[str, str]]:
    have = stats(state)
    return [(emoji, name) for emoji, name, what, needed in BADGES if have[what] >= needed]
