"""Engine tests with a pretend screen and mouse, so they run anywhere."""

import json
import threading
import time

import numpy as np
import pytest

from stellar import model, screen, winio
from stellar.engine import Clicker, Engine
from stellar.model import action, condition, trigger


class FakeWin:
    InputBlocked = winio.InputBlocked
    parse_keys = staticmethod(winio.parse_keys)

    def __init__(self):
        self.did = []
        self.front = True
        self.rect = (100, 50, 400, 300)
        self.mouse = (500, 500)

    def mouse_position(self): return self.mouse
    def window_exists(self, hwnd): return bool(hwnd)
    def window_ok(self, hwnd): return True
    def find_window(self, wanted): return 7
    def is_foreground(self, hwnd): return self.front
    def client_rect(self, hwnd): return self.rect
    def mouse_over_us(self): return False
    def move_mouse(self, x, y): self.did.append(("move", x, y))
    def mouse_button(self, b, down): self.did.append(("button", b, down))
    def key_event(self, vk, down): self.did.append(("key", winio.NAMES[vk], down))
    def type_char(self, ch): self.did.append(("char", ch))
    def scroll(self, n): self.did.append(("scroll", n))
    def play_sound(self, s): self.did.append(("sound", s))

    def blur_click(self, cancel, *, pos=None, clicks=0, seconds=0, live=None, **o):
        self.did.append(("click", pos, clicks))
        end = time.monotonic() + seconds
        while seconds and time.monotonic() < end and not cancel.value:
            time.sleep(0.005)
        if seconds:
            self.did.append(("click done", bool(cancel.value)))
        return clicks


class FakeLook:
    def __init__(self):
        self.pixels = np.zeros((600, 800, 3), np.uint8)

    def desktop(self): return 0, 0, 800, 600

    def grab(self, region):
        x, y, w, h = region
        return self.pixels[y:y + h, x:x + w].copy()


class Rig:
    def __init__(self):
        self.win, self.look, self.log = FakeWin(), FakeLook(), []
        self.engine = Engine(self.win, on_log=lambda *a: self.log.append(a), look=self.look)
        self.prof = model.profile()

    def run(self, seconds=0.3, *triggers):
        self.prof["triggers"] = list(triggers) or self.prof["triggers"]
        self.engine.start(self.prof)
        time.sleep(seconds)
        self.engine.stop()
        return self.win.did


@pytest.fixture
def rig():
    r = Rig()
    yield r
    r.engine.stop()


def key(name="e"):
    return action("key", keys=name, hold=1)


def presses(did, name):
    return did.count(("key", name, True))


def test_pixel_is_relative_to_the_game_window(rig):
    rig.prof["window"] = {"exe": "game.exe", "title": "Game"}
    rig.look.pixels[50 + 20, 100 + 10] = (0, 0, 255)
    t = trigger("p", [condition("pixel", point=[10, 20], color="#ff0000", tolerance=5)],
                [action("click")], cooldown=10000)
    assert rig.run(0.3, t) == [("click", (110, 70), 1)]


def test_image_is_found_and_clicked_in_the_middle(rig):
    rng = np.random.default_rng(1)
    picture = rng.integers(0, 255, (20, 30, 3), np.uint8)
    screen.save_image(model.data_dir() / "images" / "a.png", picture)
    rig.look.pixels[200:220, 300:330] = picture
    t = trigger("i", [condition("image", image="a.png")], [action("click", offset=[5, -5])], cooldown=10000)
    assert rig.run(0.4, t) == [("click", (320, 205), 1)]


def test_image_that_is_gone_does_not_fire(rig):
    picture = np.random.default_rng(1).integers(0, 255, (20, 30, 3), np.uint8)
    screen.save_image(model.data_dir() / "images" / "a.png", picture)
    assert rig.run(0.2, trigger("i", [condition("image", image="a.png")], [key()])) == []
    not_there = condition("image", image="a.png", **{"not": True})
    assert presses(rig.run(0.2, trigger("i", [not_there], [key()], cooldown=9999)), "e") == 1


def test_dimmed_button_does_not_match():
    picture = np.random.default_rng(1).integers(60, 255, (20, 30, 3), np.uint8)
    frame = np.zeros((100, 100, 3), np.uint8)
    frame[10:30, 10:40] = (picture * 0.4).astype(np.uint8)
    assert screen.find_image(frame, picture)[0] < 0.85
    frame[10:30, 10:40] = picture
    assert screen.find_image(frame, picture)[0] > 0.99


def test_flat_screen_never_looks_like_a_picture():
    for seed in range(5):
        picture = np.random.default_rng(seed).integers(60, 255, (20, 30, 3), np.uint8)
        for shade in range(0, 256, 5):
            frame = np.full((120, 160, 3), shade, np.uint8)
            frame[:, 80:] = 255 - shade
            assert screen.find_image(frame, picture)[0] < 0.6, (seed, shade)


def test_one_color_picture():
    picture = np.full((10, 10, 3), (10, 200, 30), np.uint8)
    frame = np.zeros((60, 60, 3), np.uint8)
    assert screen.find_image(frame, picture)[0] < 0.7
    frame[20:30, 40:50] = (10, 200, 30)
    assert screen.find_image(frame, picture) == (pytest.approx(1), 45, 25)


def test_color_area_clicks_the_biggest_patch(rig):
    rig.look.pixels[10:12, 10:12] = (0, 0, 255)
    rig.look.pixels[300:340, 500:540] = (0, 0, 255)
    t = trigger("c", [condition("color", color="#ff0000", percent=0.1)], [action("click")], cooldown=9999)
    (_, (x, y), _), = rig.run(0.3, t)
    assert abs(x - 520) <= 1 and abs(y - 320) <= 1


def test_movement(rig):
    t = trigger("m", [condition("change", region=[0, 0, 100, 100], percent=1)], [key()], cooldown=9999)
    rig.prof["triggers"] = [t]
    rig.engine.start(rig.prof)
    time.sleep(0.2)
    assert rig.win.did == []
    rig.look.pixels[40:60, 40:60] = 255
    time.sleep(0.2)
    assert presses(rig.win.did, "e") == 1


def test_timer_and_cooldown(rig):
    t = trigger("t", [condition("timer", seconds=0.15)], [key()], cooldown=0)
    assert 3 <= presses(rig.run(0.55, t), "e") <= 4
    late = trigger("t", [condition("timer", seconds=0.3, instant=False)], [key("q")], cooldown=0)
    assert presses(rig.run(0.2, late), "q") == 0


def test_count_and_variables(rig):
    a = trigger("a", [condition("timer", seconds=0.05)], [action("setvar", name="n", value="+1")], cooldown=0)
    b = trigger("b", [condition("count", trigger=a["id"], times=3)], [key("b")], cooldown=0)
    c = trigger("c", [condition("variable", name="n", op="==", value="4")], [action("stop")])
    rig.prof["triggers"] = [a, b, c]
    rig.engine.start(rig.prof)
    time.sleep(1)
    assert not rig.engine.running
    assert presses(rig.win.did, "b") == 1
    assert rig.engine.fired[a["id"]] == 4


def test_any_needs_a_spot_to_click(rig):
    rig.look.pixels[5, 5] = (255, 255, 255)
    t = trigger("any", [condition("always"), condition("pixel", point=[5, 5])],
                [action("click")], match="any", cooldown=9999)
    assert rig.run(0.2, t) == [("click", (5, 5), 1)]


def test_trigger_switches(rig):
    b = trigger("b", [condition("always")], [key("b")], enabled=False, cooldown=9999)
    a = trigger("a", [condition("always")], [action("trigger", trigger=b["id"], op="on")], cooldown=9999)
    assert presses(rig.run(0.3, a, b), "b") == 1
    a["actions"][0]["op"] = "run"
    a["conditions"] = [condition("timer", seconds=60)]
    b["conditions"] = [condition("variable", name="x", value="never")]
    assert presses(rig.run(0.3, a, b), "b") == 2


def test_triggers_running_each_other_end(rig):
    a = trigger("a", [condition("timer", seconds=60)], [])
    a["actions"] = [action("trigger", trigger=a["id"], op="run")]
    rig.run(0.3, a)
    assert any("keep running each other" in text for _, text in rig.log)


def test_groups_do_not_block_each_other(rig):
    slow = trigger("slow", [condition("always")], [action("wait", ms=5000)], lane="A")
    fast = trigger("fast", [condition("timer", seconds=0.05)], [key()], cooldown=0, lane="B")
    began = time.monotonic()
    assert presses(rig.run(0.4, slow, fast), "e") >= 4
    assert time.monotonic() - began < 1


def test_losing_focus_pauses_and_lets_go(rig):
    rig.prof["window"] = {"exe": "game.exe", "title": "Game"}
    rig.prof["triggers"] = [trigger("w", [condition("always")], [
        action("keydown", keys="w"), action("click", where="cursor", mode="time", seconds=30)])]
    rig.engine.start(rig.prof)
    time.sleep(0.2)
    rig.win.front = False
    time.sleep(0.2)
    assert rig.win.did == [("key", "w", True), ("click", None, 0), ("key", "w", False), ("click done", True)] \
        or rig.win.did == [("key", "w", True), ("click", None, 0), ("click done", True), ("key", "w", False)]
    assert rig.engine.state == "waiting"
    rig.win.front = True
    time.sleep(0.7)
    assert presses(rig.win.did, "w") == 2


def test_stop_releases_keys_quickly(rig):
    t = trigger("hold", [condition("always")], [action("key", keys="ctrl+shift+w", hold=60000)])
    did = rig.run(0.2, t)
    time.sleep(0.1)
    for name in ("ctrl", "shift", "w"):
        assert did.count(("key", name, True)) == did.count(("key", name, False)) == 1


def test_corner_stops(rig):
    rig.prof["triggers"] = [trigger("x", [condition("always")], [key()])]
    rig.engine.start(rig.prof)
    rig.win.mouse = (0, 0)
    time.sleep(0.2)
    assert not rig.engine.running


def test_broken_trigger_is_skipped_with_a_reason(rig):
    assert rig.engine.start({**rig.prof, "triggers": [trigger("empty")]}) is False
    assert "no condition" in rig.log[0][1]


def test_macro_playback_and_release(rig):
    macro = {"id": "m1", "name": "rec", "events": [
        {"t": 0.0, "type": "keydown", "key": "w"},
        {"t": 0.05, "type": "down", "button": "left", "x": 5, "y": 6},
        {"t": 0.1, "type": "up", "button": "left", "x": 5, "y": 6},
        {"t": 60, "type": "keyup", "key": "w"}]}
    rig.prof["macros"] = [macro]
    did = rig.run(0.4, trigger("play", [condition("always")], [action("macro", macro="m1")]))
    time.sleep(0.1)
    assert did == [("key", "w", True), ("move", 5, 6), ("button", "left", True),
                   ("move", 5, 6), ("button", "left", False), ("key", "w", False)]


def test_run_once_skips_the_condition(rig):
    t = trigger("t", [condition("variable", name="no", value="1")], [key()])
    rig.prof["triggers"] = [t]
    rig.engine.start(rig.prof, only_trigger=t["id"])
    time.sleep(0.3)
    assert presses(rig.win.did, "e") == 1 and not rig.engine.running


def test_blocked_input_stops_with_advice(rig):
    def blocked(*_): raise winio.InputBlocked
    rig.win.key_event = blocked
    rig.run(0.2, trigger("t", [condition("always")], [key()]))
    assert any("administrator" in text for _, text in rig.log)


def test_clicker(rig):
    o = {**model.DEFAULT_SETTINGS["clicker"], "time_on": True, "time": 30}
    states = []
    c = Clicker(rig.win, lambda *a: states.append(a))
    c.start(o)
    time.sleep(0.05)
    c.stop()
    time.sleep(0.1)
    assert states == [(True, ""), (False, "")]


# ------------------------------------------------------------ saving

def full_profile():
    p = model.profile("Everything")
    p["triggers"] = [trigger("all", [condition(k) for k in model.CONDITIONS],
                             [action(k) for k in model.ACTIONS])]
    return p


def test_every_type_has_words_and_survives_saving():
    p = full_profile()
    assert "When" in model.describe_trigger(p["triggers"][0], p)
    model.problems(p["triggers"][0], p)
    model.save_profile(p)
    assert model.load_profiles() == ([p], [])


def test_damaged_profile_is_reported_not_deleted():
    path = model.data_dir() / "profiles" / "x.json"
    path.write_text("{oops")
    assert model.load_profiles() == ([], ["x.json"])
    assert path.exists()


def test_export_carries_pictures(tmp_path, monkeypatch):
    p = full_profile()
    c = p["triggers"][0]["conditions"][0]
    c["image"] = "pic.png"
    screen.save_image(model.data_dir() / "images" / "pic.png", np.zeros((4, 4, 3), np.uint8))
    other = trigger("b", [], [action("trigger", trigger=p["triggers"][0]["id"])])
    p["triggers"].append(other)
    model.export_profile(p, tmp_path / "x.stellar")
    monkeypatch.setenv("STELLAR_HOME", str(tmp_path / "second pc"))
    q = model.import_file(tmp_path / "x.stellar")
    assert q["id"] != p["id"]
    assert q["triggers"][1]["actions"][0]["trigger"] == q["triggers"][0]["id"]
    assert (model.data_dir() / "images" / q["triggers"][0]["conditions"][0]["image"]).exists()


def test_old_files_import(tmp_path):
    f = tmp_path / "Start.json"
    f.write_text('{"type": "pixel", "x": "816", "y": "765", "rgb": "75, 176, 223"}')
    c = model.import_file(f)["triggers"][0]["conditions"][0]
    assert (c["point"], c["color"]) == ([816, 765], "#4bb0df")
    f = tmp_path / "flow.workflow.json"
    f.write_text(json.dumps({"rules": [{"name": "Start.json", "cooldown": 1.5, "enabled": False,
        "data": {"type": "pixel", "x": 1, "y": 2, "rgb": "1,2,3"},
        "actions": [{"type": "Left Click Found Spot", "value": "3, 4"}, {"type": "Wait (ms)", "value": "150"},
                    {"type": "Right Click Custom (X,Y)", "value": "9, 8"}, {"type": "Hotkey Combo", "value": "ctrl + c"}]}]}))
    t = model.import_file(f)["triggers"][0]
    assert t["name"] == "Start" and t["cooldown"] == 1500 and not t["enabled"]
    assert t["actions"][0]["offset"] == [3, 4] and t["actions"][2]["button"] == "right"
    assert t["actions"][3]["keys"] == "ctrl+c"


def test_recording_becomes_steps():
    macro = {"name": "r", "events": [
        {"t": 0.1, "type": "keydown", "key": "e"}, {"t": 0.15, "type": "keyup", "key": "e"},
        {"t": 0.2, "type": "move", "x": 1, "y": 1},
        {"t": 0.5, "type": "down", "button": "right", "x": 5, "y": 5},
        {"t": 0.55, "type": "up", "button": "right", "x": 5, "y": 5}]}
    kinds = [(a["type"]) for a in model.macro_to_trigger(macro)["actions"]]
    assert kinds == ["wait", "key", "wait", "click"]


def test_shift_positions():
    p = full_profile()
    p["triggers"][0]["conditions"][1]["point"] = [10, 10]
    p["macros"] = [{"id": "m", "name": "m", "events": [{"t": 0, "type": "move", "x": 1, "y": 2}]}]
    model.shift_positions(p, -5, 3)
    assert p["triggers"][0]["conditions"][1]["point"] == [5, 13]
    assert p["macros"][0]["events"][0] == {"t": 0, "type": "move", "x": -4, "y": 5}


def test_key_names():
    assert winio.parse_keys("ctrl+num+") == [0x11, 0x6B]
    assert winio.parse_keys("Escape") == [0x1B]
    with pytest.raises(ValueError):
        winio.parse_keys("banana")
