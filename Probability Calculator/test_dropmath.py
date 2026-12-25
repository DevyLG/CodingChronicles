import math
import random
from decimal import Decimal, getcontext
from fractions import Fraction

import pytest

import dropmath as dm

getcontext().prec = 60


def exact(runs, drop, copies):
    drop = Fraction(drop)
    return 1 - sum(
        math.comb(runs, i) * drop**i * (1 - drop) ** (runs - i) for i in range(copies)
    )


@pytest.mark.parametrize("drop", ["0.9", "0.5", "0.25", "0.05", "0.013", "0.001"])
@pytest.mark.parametrize("target", ["0.1", "0.5", "0.75", "0.9", "0.99", "0.9999"])
@pytest.mark.parametrize("copies", [1, 2, 7])
def test_runs_needed_is_the_smallest_that_reaches_the_target(drop, target, copies):
    runs = dm.runs_needed(float(drop), float(target), copies)
    if runs > 3000:
        pytest.skip("exact fractions get slow")
    assert exact(runs, drop, copies) >= Fraction(target)
    if runs > copies:
        assert exact(runs - 1, drop, copies) < Fraction(target)


def test_known_answers():
    assert dm.runs_needed(0.05, 0.90) == 45
    assert dm.runs_needed(0.90, 0.99) == 2
    assert dm.runs_needed(1.0, 0.9) == 1
    assert dm.runs_needed(1.0, 0.9, 4) == 4
    want = math.ceil(Decimal("0.0001").ln() / Decimal("0.999999").ln())
    assert dm.runs_needed(1e-6, 0.9999) == want


def test_many_copies_of_a_rare_drop_stays_accurate():
    runs = dm.runs_needed(0.001, 0.9, 500)
    assert 0.9 <= dm.chance_after(runs, 0.001, 500) < 0.9005
    assert 500_000 < runs < 560_000


def test_simulated_players_match_the_maths():
    rng = random.Random(7)
    for drop, copies in ((0.05, 1), (0.2, 3), (1.0, 2)):
        runs = dm.runs_needed(drop, 0.9, copies)
        got = sum(dm.simulate(drop, copies, rng) <= runs for _ in range(20000)) / 20000
        assert abs(got - dm.chance_after(runs, drop, copies)) < 0.01


def test_reading_drop_chances():
    for text in ("5", "5%", " 5 % ", "1/20", "1 in 20", "1in20", "5.0"):
        assert dm.parse_drop(text) == pytest.approx(0.05)
    assert dm.parse_drop("1/1,000") == pytest.approx(0.001)
    assert dm.parse_drop("0.0001") == pytest.approx(1e-6)
    for bad in ("", "0", "101", "abc", "1/0", "-5", "nan", "1e3", "1/2/3", "."):
        with pytest.raises(ValueError):
            dm.parse_drop(bad)


def test_a_decimal_comma_is_not_read_as_a_bigger_number():
    for bad in ("0,5", "1,5%", "1/2,5", "0,0001", "0,100"):
        with pytest.raises(ValueError, match="Use a dot"):
            dm.parse_drop(bad)
    assert dm.parse_drop("1 in 1,000,000") == pytest.approx(1e-6)


def test_reading_the_rest():
    assert dm.parse_target("99.9%") == pytest.approx(0.999)
    for bad in ("100", "0", "", "x"):
        with pytest.raises(ValueError):
            dm.parse_target(bad)
    assert dm.parse_copies("3") == 3
    for bad in ("0", "1.5", "501", "", "²"):
        with pytest.raises(ValueError):
            dm.parse_copies(bad)
    times = {"": 0, "5": 300, "1.5": 90, "1:30": 90, "1:02:03": 3723,
             "90s": 90, "1h 5m": 3900, "2m30s": 150, "0": 0}
    for text, seconds in times.items():
        assert dm.parse_time(text) == seconds
    for bad in ("1:2:3:4", "abc", "1:", "5x", "1.2.3m", "25h"):
        with pytest.raises(ValueError):
            dm.parse_time(bad)


def test_showing_numbers():
    assert dm.clock(45 * 300) == "03:45:00"
    assert dm.clock(45 * 7) == "00:05:15"  # the first version said 00:05:00
    assert dm.short_time(13500) == "3h 45m"
    assert dm.short_time(3600) == "1h"
    assert dm.short_time(100 * 3600) == "4d 4h"
    assert dm.percent(0.999999) == ">99.99%"
    assert dm.percent(0.05) == "5%"
    assert dm.percent(0.0005) == "0.05%"
    assert dm.one_in(0.05) == "1 in 20"
    assert dm.one_in(0.3) == "1 in 3.3"
    assert dm.rarity(0.05) == "Rare"
