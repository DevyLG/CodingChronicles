"""Bugs that were found and fixed. Each test failed before its fix."""

import datetime
import threading
import time

import numpy as np
import pytest

from stellar import engine, model, screen, winio
from stellar.model import action, condition, trigger
from test_engine import FakeWin, Rig, key, presses, rig  # noqa: F401


def noise(seed=1, h=20, w=30):
    return np.random.default_rng(seed).integers(60, 255, (h, w, 3), np.uint8)


def save(name, picture):
    screen.save_image(model.data_dir() / "images" / name, picture)


@pytest.fixture
def clock(monkeypatch):
    """Sets the time of day the engine sees."""
    class Clock(datetime.datetime):
        at = 0, 0

        @classmethod
        def now(cls, tz=None):
            return datetime.datetime.combine(datetime.date.today(), datetime.time(*cls.at))

    monkeypatch.setattr(engine.datetime, "datetime", Clock)
    return Clock


def test_two_times_of_day_both_fire(rig, clock):
    t = trigger("t", [condition("clock", time="08:00"), condition("clock", time="18:30")], [key()],
                match="any", cooldown=0)
    rig.prof["triggers"] = [t]
    clock.at = 8, 0
    rig.engine.start(rig.prof)
    time.sleep(0.2)
    assert presses(rig.win.did, "e") == 1
    clock.at = 18, 30
    time.sleep(0.2)
    assert presses(rig.win.did, "e") == 2


def test_not_at_a_time_of_day_stays_quiet_that_minute(rig, clock):
    t = trigger("t", [condition("clock", time="18:30", **{"not": True})], [key()], cooldown=0)
    rig.prof["triggers"] = [t]
    clock.at = 18, 29
    rig.engine.start(rig.prof)
    time.sleep(0.2)
    clock.at = 18, 30
    time.sleep(0.1)
    before = presses(rig.win.did, "e")
    time.sleep(0.2)
    assert before > 0 and presses(rig.win.did, "e") == before


def test_counting_two_triggers_keeps_them_apart(rig):
    slow = trigger("slow", [condition("timer", seconds=0.15)], [key("a")], cooldown=0)
    fast = trigger("fast", [condition("timer", seconds=0.03)], [key("b")], cooldown=0)
    both = trigger("both", [condition("count", trigger=slow["id"], times=1),
                            condition("count", trigger=fast["id"], times=1)], [key("c")], cooldown=0)
    assert presses(rig.run(1.0, slow, fast, both), "c") >= 5  # once for every slow one


def test_a_short_timer_does_not_starve_a_long_one(rig):
    t = trigger("t", [condition("timer", seconds=0.5, instant=False),
                      condition("variable", name="go", value="1")], [key()], match="any", cooldown=300)
    go = trigger("go", [condition("always")], [action("setvar", name="go", value="1"), action("wait", ms=350),
                 action("setvar", name="go", value="0")], cooldown=99999, lane="B")
    did = rig.run(0.65, go, t)
    assert presses(did, "e") == 3  # at 0 and 0.3 for the variable, at 0.6 for the timer


def test_own_click_does_not_count_as_movement(rig):
    class Win(FakeWin):
        def key_event(self, vk, down):
            super().key_event(vk, down)
            if down:  # the game reacts to every key by changing the picture
                rig.look.pixels[:] = 255 - rig.look.pixels
    rig.win = rig.engine.win = Win()
    t = trigger("m", [condition("change")], [key()], cooldown=60)
    rig.prof["triggers"] = [t]
    rig.engine.start(rig.prof)
    time.sleep(0.15)
    rig.look.pixels[:] = 200
    time.sleep(0.6)
    assert presses(rig.win.did, "e") == 1


def test_exact_picture_matches_at_100_percent(rig):
    for seed in range(8):
        picture = noise(seed, 23, 31)
        save("a.png", picture)
        rig.look.pixels[200:223, 300:331] = picture
        rig.engine.templates = {}
        ok, _, words = rig.engine.test_condition(rig.prof, condition("image", image="a.png", confidence=100), None)
        assert ok, words


def test_greyed_out_copy_does_not_hide_the_lit_one():
    picture = noise()
    frame = np.zeros((100, 200, 3), np.uint8)
    frame[10:30, 10:40] = np.round(picture * 0.5)
    lit = picture.astype(int) + np.random.default_rng(2).integers(-12, 12, picture.shape)
    frame[60:80, 110:140] = np.clip(lit, 0, 255)
    score, x, y = screen.find_image(frame, picture)
    assert score > 0.9 and (x, y) == (125, 70)


def test_pixel_off_the_screen_is_not_a_match(rig):
    rig.prof["window"] = {"exe": "game.exe", "title": "Game"}
    rig.win.rect = (-300, 50, 400, 300)
    t = trigger("p", [condition("pixel", point=[10, 10], color="#000000")], [key()], cooldown=0)
    rig.prof["triggers"] = [t]
    rig.engine.start(rig.prof)
    time.sleep(0.2)
    assert presses(rig.win.did, "e") == 0
    rig.win.rect = (100, 50, 400, 300)  # the window is dragged back
    time.sleep(0.2)
    assert presses(rig.win.did, "e") > 0


def test_a_failed_screen_grab_does_not_turn_the_trigger_off(rig):
    from mss.exception import ScreenShotError
    grab, broken = rig.look.grab, threading.Event()

    def flaky(region):
        if broken.is_set():
            raise ScreenShotError("gdi32.GetDIBits() failed.")
        return grab(region)
    rig.look.grab = flaky
    broken.set()  # what happens while Windows shows its lock or admin screen
    t = trigger("p", [condition("pixel", point=[10, 10], color="#000000")], [key()], cooldown=0)
    rig.prof["triggers"] = [t]
    rig.engine.start(rig.prof)
    time.sleep(0.2)
    broken.clear()
    time.sleep(0.5)
    assert presses(rig.win.did, "e") > 0


def test_try_steps_can_run_another_trigger(rig):
    b = trigger("b", [condition("timer", seconds=60)], [key("b")], enabled=False)
    a = trigger("a", [condition("timer", seconds=60)], [action("trigger", trigger=b["id"], op="run")])
    rig.prof["triggers"] = [a, b]
    rig.engine.start(rig.prof, only_trigger=a["id"])
    time.sleep(0.3)
    assert presses(rig.win.did, "b") == 1


def test_try_steps_ends_when_a_picture_is_damaged(rig):
    (model.data_dir() / "images" / "bad.png").write_bytes(b"not a picture")
    t = trigger("a", [condition("image", image="bad.png")], [action("click")])
    rig.prof["triggers"] = [t]
    rig.engine.start(rig.prof, only_trigger=t["id"])
    time.sleep(0.3)
    assert not rig.engine.running
    assert any("can't be opened" in text for _, text in rig.log)


def test_stopping_during_a_key_press_lets_the_key_go(rig):
    class Win(FakeWin):
        def key_event(self, vk, down):
            if down:
                rig.engine.stop()  # F7 lands at the worst moment
            super().key_event(vk, down)
    rig.win = rig.engine.win = Win()
    did = rig.run(0.2, trigger("w", [condition("always")], [action("keydown", keys="w")]))
    assert did[-1] == ("key", "w", False)


def test_another_group_cannot_pull_the_mouse_out_of_a_drag(rig):
    drag = trigger("d", [condition("always")], [action("drag", point=[10, 10], to=[90, 10], ms=300)],
                   lane="A", cooldown=9999)
    move = trigger("m", [condition("timer", seconds=0.05)], [action("move", point=[700, 500])],
                   lane="B", cooldown=0)
    did = rig.run(0.6, drag, move)
    held = did[did.index(("button", "left", True)):did.index(("button", "left", False))]
    assert ("move", 700, 500) not in held


def test_recorded_scroll_keeps_its_place():
    macro = {"name": "r", "events": [
        {"t": 0.0, "type": "down", "button": "left", "x": 5, "y": 5},
        {"t": 0.05, "type": "up", "button": "left", "x": 5, "y": 5},
        {"t": 0.06, "type": "move", "x": 300, "y": 200},
        {"t": 0.5, "type": "wheel", "amount": -1, "x": 300, "y": 200},
        {"t": 0.6, "type": "wheel", "amount": -1, "x": 300, "y": 200}]}
    steps = model.macro_to_trigger(macro)["actions"]
    assert [a["type"] for a in steps] == ["click", "wait", "move", "scroll", "wait", "scroll"]
    assert steps[2]["point"] == [300, 200]


@pytest.mark.parametrize("kind, value", [("Wait (ms)", ""), ("Left Click Custom (X,Y)", "5"),
                                         ("Mouse Scroll", "down"), ("Drag and Drop", "1, 2, 3")])
def test_old_step_with_a_bad_value_still_imports(tmp_path, kind, value):
    f = tmp_path / "flow.json"
    f.write_text(model.json.dumps({"rules": [{"name": "a", "data": {"type": "always"},
                                              "actions": [{"type": kind, "value": value}]}]}))
    prof = model.import_file(f)
    assert len(prof["triggers"][0]["actions"]) == 1
    model.describe_trigger(prof["triggers"][0], prof)
    model.problems(prof["triggers"][0], prof)


def test_stop_hotkey_works_while_ctrl_is_held():
    down = {0x11}  # the game, or a trigger, holds Ctrl
    hits = []

    class Hotkeys(winio.Hotkeys):
        _down = staticmethod(lambda vk: vk in down)
    keys = Hotkeys()
    keys.set({"stop": ("f7", lambda: hits.append("stop"), None),
              "run": ("f6", lambda: hits.append("run"), None)}, stops=lambda name: name == "stop")
    keys.start()
    down.update({0x75, 0x76})
    time.sleep(0.1)
    assert hits == ["stop"]  # Ctrl+F6 may be the game's own shortcut
