"""The rules of the weekend boss. Everybody with a pet fights the same one, in every server."""
import random
import time
from cogs import pet_adventure as rules
from cogs import pet_rewards as rewards
from cogs.pet_creatures import CREATURES

STARTS, LASTS = (4, 18), (2, 2)  # Friday at 18:00, for two days and two hours. In the time zone of the bot's computer
HIT_WAIT = 2 * 3600
HITS_EACH = 8           # How often everybody has to attack to beat it. There is time for 25
ACTIVE = 7 * 86400      # Whoever was here in the last week counts for its health
WIN_COINS = 200         # For everybody who helped, if it is beaten
GUILD_SIZE = 5

def moment(now: float, days: int, hour: int) -> int:
    day = time.localtime(now)
    return int(time.mktime((day.tm_year, day.tm_mon, day.tm_mday + days, hour, 0, 0, 0, 0, -1)))

def weekend(now: float) -> tuple[str, int, int]:
    """(name, start, end) of the boss that is here now, or of the next one."""
    friday = STARTS[0] - time.localtime(now).tm_wday
    for days in (friday if friday <= 0 else friday - 7, friday if friday > 0 else friday + 7):
        start, end = moment(now, days, STARTS[1]), moment(now, days + LASTS[0], STARTS[1] + LASTS[1])
        if now < end:
            break
    return time.strftime("%Y-%m-%d", time.localtime(start)), start, end

def pick_boss(name: str) -> str:
    """Which legendary pet lost itself this weekend."""
    return random.Random(name).choice([key for key, creature in CREATURES.items() if creature.rarity == "legendary"])

def boss_name(species: str) -> str:
    return "Nightmare " + CREATURES[species].name.removeprefix("The ")

def power(state: dict) -> float:
    """A normal hit. A team that is a thousand times stronger hits four times as hard, so everybody's help counts."""
    return 100 * max(1, rules.strength(state)) ** 0.2

def damage(state: dict) -> int:
    return round(power(state) * random.uniform(0.8, 1.2))

def health(states, now: float) -> int:
    """Depends on how many people played lately, and on how strong they are."""
    return round(HITS_EACH * max(100, sum(power(state) for state in states if now - state["at"] < ACTIVE)))

def by_guild(hits: dict[int, tuple]) -> list[tuple[int, int]]:
    """[(pet guild, damage)], most first. Only guilds with two or more people who helped."""
    totals = {}
    for amount, _, _, guild in hits.values():
        if guild:
            totals.setdefault(guild, []).append(amount)
    return sorted(((guild, sum(amounts)) for guild, amounts in totals.items() if len(amounts) > 1), key=lambda entry: (-entry[1], entry[0]))

def reward(hits: dict[int, tuple], states: dict[int, dict], beaten: bool) -> dict[int, int]:
    """Hands out the crates. Returns {user: coins}."""
    best = next(iter(by_guild(hits)), (None, 0))[0]
    for user_id, state in states.items():
        rewards.give(state, "golden" if best and hits[user_id][3] == best else "crate")
    return {user_id: rewards.coins_for(state, WIN_COINS) for user_id, state in states.items()} if beaten else {}
