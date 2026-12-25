"""The maths behind the Probability Calculator. No screen code in here."""
import math
import random
import re

MAX_COPIES = 500
MIN_DROP = 1e-6  # 0.0001%, the same floor the first version had
# Decimals like 0.9 are stored slightly off. Without this slack, a 90% drop
# rate would "need" 3 runs to reach 99% when 2 runs reach it exactly.
SLACK = 1e-12

RARITIES = (
    (0.25, "Common"),
    (0.10, "Uncommon"),
    (0.03, "Rare"),
    (0.01, "Epic"),
    (0.001, "Legendary"),
    (0.0, "Mythic"),
)


def rarity(drop):
    return next(name for floor, name in RARITIES if drop >= floor)


def chance_after(runs, drop, copies=1):
    """Chance of having at least `copies` drops after `runs` runs."""
    if copies <= 0:
        return 1.0
    if runs < copies:
        return 0.0
    if drop >= 1:
        return 1.0
    log_miss = math.log1p(-drop)
    if copies == 1:
        return -math.expm1(runs * log_miss)
    log_odds = math.log(drop) - log_miss
    log_term = runs * log_miss  # chance of exactly 0 drops
    terms = [math.exp(log_term)]
    for got in range(1, copies):
        log_term += math.log((runs - got + 1) / got) + log_odds
        terms.append(math.exp(log_term))
    return min(1.0, max(0.0, 1.0 - math.fsum(terms)))


def runs_needed(drop, target, copies=1):
    """Fewest runs that give at least a `target` chance of `copies` drops."""
    if not 0 < drop <= 1:
        raise ValueError("Drop chance must be above 0% and at most 100%.")
    if not 0 < target < 1:
        raise ValueError("Target must be between 0% and 100%.")
    if copies <= 0:
        return 0
    low, high = copies - 1, copies
    while chance_after(high, drop, copies) < target - SLACK:
        low, high = high, high * 2
    while high - low > 1:
        mid = (low + high) // 2
        if chance_after(mid, drop, copies) >= target - SLACK:
            high = mid
        else:
            low = mid
    return high


def simulate(drop, copies=1, rng=random):
    """How many runs one made-up player needed to get `copies` drops."""
    if drop >= 1:
        return copies
    log_miss = math.log1p(-drop)
    return sum(
        max(1, math.ceil(math.log(1.0 - rng.random()) / log_miss))
        for _ in range(copies)
    )


# ---- reading what people type ----

def _number(text):
    if re.fullmatch(r"[1-9]\d{0,2}(,\d{3})+(\.\d*)?", text):
        text = text.replace(",", "")
    elif "," in text:  # 0,5 means a half in many countries, never 5
        raise ValueError("Use a dot, like 0.5")
    if not re.fullmatch(r"\d+\.?\d*|\.\d+", text):
        raise ValueError("Type a number, like 5 or 0.5")
    return float(text)


def parse_drop(text):
    """'5', '5%', '1/20' and '1 in 20' all mean a 5% chance."""
    text = text.strip().lower()
    parts = re.split(r"\s*(?:/|in)\s*", text)
    if len(parts) == 2:
        top, bottom = _number(parts[0]), _number(parts[1])
        if bottom == 0:
            raise ValueError("Can't be out of 0")
        drop = top / bottom
    else:
        drop = _number(text.removesuffix("%").strip()) / 100
    if drop > 1:
        raise ValueError("Can't be more than 100%")
    if drop < MIN_DROP * (1 - 1e-9):
        raise ValueError("Has to be at least 0.0001%")
    return drop


def parse_target(text):
    target = _number(text.strip().removesuffix("%").strip()) / 100
    if target >= 1:
        raise ValueError("Never 100% certain. Try 99.9")
    if target < 0.01:
        raise ValueError("Has to be at least 1%")
    if target > 0.999999:
        raise ValueError("Highest is 99.9999%")
    return target


def parse_copies(text):
    text = text.strip()
    if not re.fullmatch(r"[0-9]+", text) or not 1 <= int(text) <= MAX_COPIES:
        raise ValueError(f"A whole number, 1 to {MAX_COPIES}")
    return int(text)


def parse_time(text):
    """Seconds from '5' (minutes), '1:30', '1:02:03', '90s' or '1h 5m'."""
    text = text.strip().lower()
    if not text:
        return 0
    if ":" in text:
        parts = text.split(":")
        if len(parts) > 3 or not all(re.fullmatch(r"[0-9]+", p) for p in parts):
            raise ValueError("Try 5, 1:30 or 90s")
        seconds = 0
        for part in parts:
            seconds = seconds * 60 + int(part)
    elif re.fullmatch(r"(?:[\d.]+\s*[hms]\s*)+", text):
        seconds = sum(
            _number(n) * {"h": 3600, "m": 60, "s": 1}[unit]
            for n, unit in re.findall(r"([\d.]+)\s*([hms])", text)
        )
    else:
        try:
            seconds = _number(text) * 60
        except ValueError:
            raise ValueError("Try 5, 1:30 or 90s") from None
    if seconds > 86400:
        raise ValueError("Longest is 24 hours")
    return round(seconds)


# ---- showing numbers ----

def clock(seconds):
    seconds = int(seconds)
    return f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"


def short_time(seconds):
    """The two biggest units: '3h 45m', '12d 4h', '2y 40d'."""
    seconds = int(seconds)
    units = (("y", 31536000), ("d", 86400), ("h", 3600), ("m", 60), ("s", 1))
    for i, (name, size) in enumerate(units):
        if seconds >= size:
            text = f"{seconds // size:,}{name}"
            if i + 1 < len(units):
                next_name, next_size = units[i + 1]
                rest = seconds % size // next_size
                if rest:
                    text += f" {rest}{next_name}"
            return text
    return "0s"


def percent(chance):
    """A percentage that never rounds up to 100% or down to 0%."""
    value = chance * 100
    if value <= 0:
        return "0%"
    if value >= 100:
        return "100%"
    if value > 99.99:
        return ">99.99%"
    if value < 0.0001:
        return "<0.0001%"
    places = 2 if value > 99 else 1 if value >= 1 else 4
    return f"{value:.{places}f}".rstrip("0").rstrip(".") + "%"


def one_in(chance):
    odds = 1 / chance
    if odds >= 100 or abs(odds - round(odds)) < 0.05:
        return f"1 in {round(odds):,}"
    return f"1 in {odds:.1f}"
