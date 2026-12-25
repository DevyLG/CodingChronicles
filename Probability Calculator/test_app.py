"""Drives the real app through its keys. Run with: python -m pytest"""
import asyncio
import subprocess
import sys
from pathlib import Path

import pytest

import Probability as P

# Every shape older Windows console fonts can draw, beyond plain ASCII.
SAFE = set("▀▄█")


@pytest.fixture(autouse=True)
def own_save(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    return tmp_path


def drive(steps, size=(120, 30)):
    async def run():
        app = P.build_app()()
        async with app.run_test(size=size) as pilot:
            await pilot.pause(0.05)
            await steps(app, pilot)
    asyncio.run(run())


def screen(app):
    lines = app.screen._compositor.render_strips()
    return "\n".join("".join(seg.text for seg in line) for line in lines)


def test_typing_updates_the_answer():
    async def steps(app, pilot):
        assert app.runs == 45
        assert "3:45:00" in screen(app)
        await pilot.press(*"1/200", "down", *"99", "enter", "2", "down", *"90s")
        await pilot.pause(0.05)
        assert app.values == {"drop": 0.005, "target": 0.99, "copies": 2, "time": 90}
        assert app.runs == P.dm.runs_needed(0.005, 0.99, 2)
        assert "Epic drop" not in screen(app) and "Legendary drop" in screen(app)
        await pilot.press("ctrl+a", *"abc")
        await pilot.pause(0.05)
        assert "Try 5, 1:30 or 90s" in screen(app)
        assert app.values["time"] == 90
    drive(steps)


def test_tracking_runs_and_picking_up_later():
    async def farm(app, pilot):
        await pilot.press("f2", "space", "space", "space", "g")
        assert [got for _, got in app.tracker.runs] == [False, False, True]
        assert not app.tracker.running
        await pilot.press("u")
        assert len(app.tracker.runs) == 2 and app.tracker.drops == 0
        await pilot.press("g")  # nothing running, so it marks the last run
        assert app.tracker.runs[-1][1]
        await pilot.press("space", "p")
        assert not app.tracker.running
        banked = app.tracker.elapsed
        await pilot.pause(0.05)
        assert app.tracker.elapsed == banked
        await pilot.press("b", "ctrl+a", *"60", "enter")
        await pilot.pause(0.05)
        assert app.tracker.total == 62
        await pilot.press("t")
        await pilot.pause(0.05)
        assert app.page == "calculator" and app.values["time"] == 1

    async def return_later(app, pilot):
        assert app.tracker.total == 62 and app.tracker.drops == 1
        assert app.values["time"] == 1
        await pilot.press("f2", "r")
        assert app.tracker.total == 62  # one press only asks
        await pilot.press("r")
        await pilot.pause(0.05)
        assert app.tracker.total == 0

    drive(farm)
    drive(return_later)


def test_broken_save_starts_fresh(own_save):
    folder = own_save / "ProbabilityCalculator"
    folder.mkdir()
    for text in ("{", "[]", '{"fields": {"drop": "junk"}, "before": 1, "runs": [[1]]}'):
        (folder / "save.json").write_text(text)

        async def steps(app, pilot):
            assert app.runs == 45 and app.tracker.total == 0
        drive(steps)


def test_simulator():
    async def steps(app, pilot):
        await pilot.press("f3", "enter")
        for _ in range(400):
            if app.sim_timer is None:
                break
            await pilot.pause(0.05)
        assert len(app.results) == P.PLAYERS
        assert "10,000 players" in screen(app)
    drive(steps)


@pytest.mark.parametrize("size", [(160, 50), (120, 30), (80, 24), (60, 20), (30, 8)])
@pytest.mark.parametrize("fields", [("5", "90", "1", "5"), ("100", "50", "3", ""),
                                    ("0.0001", "99.9999", "500", "24h")])
def test_every_page_draws_with_safe_letters(size, fields):
    async def steps(app, pilot):
        for (name, *_), value in zip(P_FIELDS, fields):
            app.query_one(f"#{name}").value = value
        await pilot.pause(0.05)
        app.tracker.before = 700
        for key in ("f1", "f2", "f3"):
            await pilot.press(key)
            if key == "f3":
                await pilot.press("enter")
                await pilot.pause(0.2)
            await pilot.pause(0.05)
            odd = {c for c in screen(app) if ord(c) > 126} - SAFE
            assert not odd
    drive(steps, size)


P_FIELDS = (("drop",), ("target",), ("copies",), ("time",))


def one_line(*args):
    script = Path(__file__).with_name("Probability.py")
    return subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True)


def test_one_line_mode():
    done = one_line("-s", "90", "-d", "5", "-t", "7s")
    assert done.stdout == "Number of runs needed: 45\nTotal time needed: 00:05:15\n"
    assert one_line("-d", "1/200", "-c", "3").returncode == 0
    bad = one_line("-d", "150")
    assert bad.returncode == 2 and "more than 100%" in bad.stderr
    assert one_line("--help").returncode == 0
