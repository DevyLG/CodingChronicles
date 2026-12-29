"""The rules for active players: exploring, the team boost, boosters, crates and quests.

These are a part of the pet's saved state too (see cogs/pet.py), these keys of the same dict:
explored: when the owner last explored, event: the one that waits for a choice (or None), rallied: when the team boost started,
boosts: {what is boosted: until when}, boosters: {kind: how many wait to be used}, crates: {kind: how many wait to be opened},
quests: {day, week, daily: [[kind, goal, done, paid]], weekly: the same for one}, bought: the last day a crate was bought in the shop,
gifts: [day, crates that others gave that day], bets: [day, coins that were lost that day in cogs/luck.py],
week: {id: the week, did: {kind: how often}, paid: [guild quests they were paid for]}. The keys of the games are explained in cogs/pet_play.py.
"""
import random
import time
from cogs import pet_adventure as rules
from cogs.live import ActionError

EXPLORE_WAIT = 5 * 60
RALLY_WAIT, RALLY_LASTS = 4 * 3600, 3600
BOOSTER_LASTS = 3600
# booster -> (emoji, name, what it does). The numbers are BOOSTS in cogs/pet_adventure.py
BOOSTERS = {
    "loot": ("🧲", "Loot booster", "2x materials when you unload, for an hour"),
    "speed": ("⚡", "Speed booster", "2x faster collecting, for an hour"),
    "luck": ("🍀", "Luck booster", "2x better odds for rare and legendary pets, for an hour"),
}
# crate -> (emoji, name, coins, hours of collecting, chance of each egg, chance of a booster)
CRATES = {
    "crate": ("📦", "Crate", (60, 140), 1.5, (0.5,), 0.35),
    "golden": ("🎁", "Golden crate", (250, 450), 5, (1, 1, 0.5), 1),
}
CRATE_PRICE = 250
MAX_GIFTS = 3  # A day, for each person who gets them. Otherwise friends with many coins could skip most of the game

# quest -> (what to do, today's goal, this week's goal). Hours of collecting for materials
QUESTS = {
    "unload": ("🎒 Unload {} materials", 4, 40),
    "hatch": ("🥚 Hatch {} eggs", 3, 25),
    "explore": ("🧭 Explore {} times", 6, 50),
    "care": ("🍖 Feed, wash or play with your main pet {} times", 3, 20),
    "level": ("⬆️ Level up pets {} times", 15, 120),
    "rally": ("📣 Use the team boost {} times", 2, 10),
}
DAILY_COUNT, DAILY_REWARD, WEEKLY_REWARD = 3, 40, 300

def fill_in(state: dict):
    """Adds what a pet from an older version doesn't have yet, and brings it up to date."""
    fresh = {"explored": 0, "event": None, "rallied": 0, "boosts": {}, "boosters": {}, "crates": {}, "quests": {}, "bought": "", "gifts": ["", 0], "bets": ["", 0], "week": {},
             "copies": {}, "porter": 0, "carried": 0, "guild": 0, "trades": ["", 0], "fishing": {}, "puzzle": {}, "dungeon": {}, "battles": {}, "coop": None}
    for key, value in fresh.items():
        state.setdefault(key, value)
    rules.rescale(state)

def today(now: int) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(now))

def next_day(now: int, days: int = 1) -> int:
    """When a day starts, this many days from now."""
    day = time.localtime(now)
    return int(time.mktime((day.tm_year, day.tm_mon, day.tm_mday + days, 0, 0, 0, 0, 0, -1)))

def next_week(now: int) -> int:
    return next_day(now, 7 - time.localtime(now).tm_wday)

def coins_for(state: dict, coins: int) -> int:
    return round(coins * (1 + rules.RANK_COINS * state["rank"]))

# --- Quests ---

def new_quests(state: dict, now: int):
    """Hands out new ones when a day or week starts. The same day always gives a pet the same ones, so nobody can roll again."""
    quests = state["quests"]

    def quest(kind: str, column: int) -> list:
        goal = QUESTS[kind][column]
        if kind == "unload":
            goal = max(10, round(goal * rules.rate(state), -1))
        return [kind, int(goal), 0, False]
    day, week = today(now), time.strftime("%G-%V", time.localtime(now))
    if quests.get("day") != day:
        kinds = random.Random(f"{day} {state['born']}").sample(list(QUESTS), DAILY_COUNT)
        quests.update(day=day, daily=[quest(kind, 1) for kind in kinds])
    if quests.get("week") != week:
        quests.update(week=week, weekly=quest(random.Random(f"{week} {state['born']}").choice(list(QUESTS)), 2))

def quest_text(quest: list) -> str:
    return QUESTS[quest[0]][0].format(f"{quest[1]:,}")

def settle(state: dict, wallet: dict) -> str:
    """Pays for the quests that were just finished. Returns what to tell their owner."""
    news, quests = "", state["quests"]
    for quest in quests["daily"]:
        if quest[2] >= quest[1] and not quest[3]:
            quest[3] = True
            coins = coins_for(state, DAILY_REWARD)
            wallet["coins"] += coins
            news += f"\n📜 Quest done: {quest_text(quest)} · +{coins} 🪙"
            if all(paid for *_, paid in quests["daily"]):
                give(state, "crate")
                news += "\n📦 That was the last one for today, so you get a **Crate**!"
    quest = quests["weekly"]
    if quest[2] >= quest[1] and not quest[3]:
        quest[3] = True
        coins = coins_for(state, WEEKLY_REWARD)
        wallet["coins"] += coins
        give(state, "golden")
        news += f"\n🏅 Weekly quest done: {quest_text(quest)} · +{coins} 🪙 and a 🎁 **Golden crate**!"
    return news

# --- Boosts ---

def rally(state: dict, now: int):
    """The team boost, which is free."""
    if now - state["rallied"] < RALLY_WAIT:
        raise ActionError(f"📣 Your team needs a rest first. You can boost it again <t:{state['rallied'] + RALLY_WAIT}:R>.")
    state["rallied"], state["boosts"]["rally"] = now, now + RALLY_LASTS
    rules.count(state, "rally")

def use_booster(state: dict, kind: str, now: int) -> int:
    """Returns until when it works. A second one adds an hour."""
    if not state["boosters"].get(kind):
        raise ActionError("❌ You don't have that booster.")
    state["boosters"][kind] -= 1
    state["boosts"][kind] = max(now, state["boosts"].get(kind, 0)) + BOOSTER_LASTS
    return state["boosts"][kind]

# --- Crates ---

def give(state: dict, what: str, amount: int = 1):
    """A crate or a booster."""
    fill_in(state)
    kept = state["crates" if what in CRATES else "boosters"]
    kept[what] = kept.get(what, 0) + amount

def name_of(what: str) -> str:
    emoji, name, *_ = (CRATES if what in CRATES else BOOSTERS)[what]
    return f"{emoji} **{name}**"

def buy_crate(state: dict, now: int):
    """Only checks and gives. The shop takes the coins."""
    if state["bought"] == today(now):
        raise ActionError(f"📦 The shop has one crate a day for you. The next one comes <t:{next_day(now)}:R>.")
    state["bought"] = today(now)
    give(state, "crate")

def gifts_left(state: dict, now: int) -> int:
    day, count = state.get("gifts", ("", 0))
    return MAX_GIFTS - count if day == today(now) else MAX_GIFTS

def receive_gift(state: dict, amount: int, now: int):
    left = gifts_left(state, now)
    if amount > left:
        raise ActionError(f"❌ Everybody can get {MAX_GIFTS} crates a day as gifts, and there's room for {left} more today.")
    give(state, "crate", amount)
    state["gifts"] = [today(now), MAX_GIFTS - left + amount]

def open_crate(state: dict, wallet: dict, kind: str) -> str:
    """Returns what was inside."""
    if not state["crates"].get(kind):
        raise ActionError("❌ You don't have that crate.")
    state["crates"][kind] -= 1
    _, _, coins, hours, eggs, booster = CRATES[kind]
    found = [
        gain(state, wallet, "coins", random.randint(*coins)), gain(state, wallet, "materials", hours),
        *(gain(state, wallet, "egg", 1, state["open"]) for chance in eggs if random.random() < chance)
    ]
    if random.random() < booster:
        found.append(gain(state, wallet, random.choice(list(BOOSTERS)), 1))
    return f"{name_of(kind)}\n" + "\n".join(found)

def gain(state: dict, wallet: dict, what: str, amount: float, world: int = None) -> str:
    """Gives something and returns how to say it. For materials the amount is in hours of collecting."""
    world = world or state["trip"]["world"]
    place = rules.WORLDS[world - 1]
    if what == "coins":
        coins = coins_for(state, amount)
        wallet["coins"] += coins
        return f"+{coins:,} 🪙"
    if what == "materials":
        count = max(1, round(rules.rate(state) * amount))
        rules.add(state["materials"], world, count)
        return f"+{count:,} {place.emoji} {place.material}"
    if what == "egg":
        rules.add(state["eggs"], world, amount)
        return f"+{amount} 🥚 egg from {place.name}"
    if what in state["needs"]:
        state["needs"][what] = min(100, state["needs"][what] + amount)
        return f"{state['name']} feels better"
    give(state, what, amount)
    return f"+{amount} {name_of(what)}"

# --- Exploring ---

# What a normal walk finds: (chance compared to the others, what, least, most, the story)
FINDS = (
    (30, "materials", 0.05, 0.12, "{pet} dug around for a bit."),
    (25, "materials", 0.05, 0.12, "Your team found a hidden corner of {world}."),
    (25, "coins", 3, 8, "Something was shining between the stones."),
    (3, "egg", 1, 1, "There was a nest that nobody was looking after."),
    (1, "crate", 1, 1, "Somebody left a crate behind!"),
)
EVENT_CHANCE = 0.16
NOTHING = ("nothing", 0)
# event -> (emoji, what happens, ((button, ((chance, what, how much, the story), ...)), ...))
EVENTS = {
    "fork": ("🌫️", "The path splits in the fog.", (
        ("Follow the lantern", ((1, "materials", 0.3, "It leads to a safe camp with leftovers."),)),
        ("Follow the footprints", ((45, "egg", 1, "They end at a warm nest."), (55, *NOTHING, "They were your own. You walked in a circle."))),
    )),
    "chest": ("🗝️", "{pet} finds a chest with a rusty lock.", (
        ("Break it open", ((12, "crate", 1, "The lock gives up. There's a crate inside!"), (38, "coins", 50, "The lid flies off."), (50, *NOTHING, "It's empty, and now it's broken too."))),
        ("Look for the key", ((1, "coins", 18, "It was under the doormat. It always is."),)),
    )),
    "merchant": ("🧳", "A traveling merchant wants to sell you an egg for 60 coins.", (
        ("Buy it", ((1, "egg", 1, "The merchant winks and is gone."),)),
        ("Tell a story instead", ((1, "coins", 12, "The merchant laughs and tips you."),)),
    )),
    "beast": ("💤", "A huge beast sleeps on a pile of treasure.", (
        ("Sneak up to it", ((50, "materials", 0.8, "You fill your bags without a sound."), (50, *NOTHING, "It opens one eye. Everybody runs."))),
        ("Walk around it", ((1, "materials", 0.25, "Some of it had rolled away."),)),
    )),
    "cards": ("🃏", "Someone in a mask offers {pet} a card.", (
        ("Draw one", ((15, "luck", 1, "The Wheel! Luck is on your side."), (20, "egg", 1, "The Sun! It feels warm."), (30, "coins", 40, "The Magician! Coins fall out of your sleeve."), (35, *NOTHING, "The Fool. The table is suddenly gone."))),
        ("Bow and leave", ((1, "coins", 12, "Good manners are paid for here."),)),
    )),
    "cub": ("🐾", "A lost cub is crying by the road.", (
        ("Bring it home", ((1, "coins", 25, "Its family thanks you."),)),
        ("Play with it", ((1, "fun", 25, "They play until its family comes."),)),
    )),
    "dojo": ("🥋", "An old master challenges your team.", (
        ("Accept", ((25, "speed", 1, "You win! The master shows you a trick."), (75, *NOTHING, "You lose in three seconds. Maybe next time."))),
        ("Watch and learn", ((1, "materials", 0.3, "You carry the bags and may keep some."),)),
    )),
    "shadow": ("🌑", "A shadow without an owner wants to trade.", (
        ("Trade", ((35, "egg", 1, "It hands you something round."), (15, "loot", 1, "It gives you a strange magnet."), (50, *NOTHING, "It takes the deal and vanishes."))),
        ("Hold up a light", ((1, "materials", 0.3, "It flees and drops what it carried."),)),
    )),
    "contest": ("🍜", "A noodle stall holds an eating contest.", (
        ("Join in", ((50, "coins", 45, "{pet} wins by one bowl!"), (50, "food", 40, "Second place, and very full."))),
        ("Just have a snack", ((1, "food", 25, "Delicious."),)),
    )),
    "star": ("🌠", "A star falls right behind the next hill.", (
        ("Make a wish", ((25, "luck", 1, "It heard you."), (75, "coins", 15, "It wasn't what you wished for, but still."))),
        ("Catch it", ((1, "coins", 25, "It was still hot, but it sells well."),)),
    )),
}
EVENT_PRICES = {("merchant", 0): 60}

def explore(state: dict, wallet: dict, now: int) -> str | None:
    """Returns what was found, or None if there is an event now."""
    if state["event"] in EVENTS:
        return None
    if now - state["explored"] < EXPLORE_WAIT:
        raise ActionError(f"🧭 Your team is catching its breath. Explore again <t:{state['explored'] + EXPLORE_WAIT}:R>.")
    state["explored"] = now
    rules.count(state, "explore")
    if random.random() < EVENT_CHANCE:
        state["event"] = random.choice(list(EVENTS))
        return None
    _, what, least, most, story = pick(FINDS)
    amount = random.uniform(least, most) if what == "materials" else random.randint(least, most)
    return f"🧭 {tell(state, story)}\n{gain(state, wallet, what, amount)}"

def pick(options):
    return random.choices(options, [option[0] for option in options])[0]

def tell(state: dict, story: str) -> str:
    return story.format(pet=f"**{state['name']}**", world=rules.WORLDS[state["trip"]["world"] - 1].name)

def choose(state: dict, wallet: dict, event: str, choice: int) -> str:
    """Returns how the event ended."""
    if state["event"] != event:
        raise ActionError("🧭 That's already over. Press Explore for something new.")
    price = EVENT_PRICES.get((event, choice), 0)
    if wallet["coins"] < price:
        raise ActionError(f"❌ That costs {price} 🪙 and you have {wallet['coins']}.")
    wallet["coins"] -= price
    state["event"] = None
    emoji, _, choices = EVENTS[event]
    _, what, amount, story = pick(choices[choice][1])
    return f"{emoji} {tell(state, story)}" + (f"\n{gain(state, wallet, what, amount)}" if what != "nothing" else "")
