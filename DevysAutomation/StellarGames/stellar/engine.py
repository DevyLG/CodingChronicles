"""Runs a profile: checks the triggers and carries out their steps.

Triggers in the same group take turns, top to bottom. Each group has its own
thread, so a long job in one group doesn't hold up the others.
"""

import copy
import ctypes
import datetime
import random
import threading
import time

from . import model, screen

SCAN_GAP = 0.02  # rest between checks, so the game keeps the CPU


class Interrupted(Exception):
    """The engine stopped or the game lost focus in the middle of the steps."""


class Engine:
    def __init__(self, win, on_state=None, on_fire=None, on_log=None, look=None):
        self.win = win
        self.look = look or screen
        self.on_state = on_state or (lambda state, detail: None)
        self.on_fire = on_fire or (lambda trigger_id, count: None)
        self.on_log = on_log or (lambda level, text: None)
        self.running = False
        self.state = "off"
        self.corner_stop = True
        self._lock = threading.Lock()
        self._mouse = threading.Lock()
        self._threads = []

    # ------------------------------------------------------------ on and off

    def start(self, prof, only_trigger=None):
        """Start a profile, or run one trigger's steps once."""
        for thread in self._threads:
            if not self.running:
                thread.join(2)
                if thread.is_alive():
                    self.on_log("warn", "The last run is still finishing. Try again in a moment.")
                    return False
        with self._lock:
            if self.running:
                return False
            self.profile = prof = copy.deepcopy(prof)
            self.cancel = ctypes.c_int32(0)
            self.epoch = 0
            self.origin = (0, 0)
            self.bounds = None
            self.hwnd = None
            self.vars = {}
            self.fired = {t["id"]: 0 for t in prof["triggers"]}
            self.enabled = {t["id"]: t["enabled"] for t in prof["triggers"]}
            self.templates = {}
            self.held = set()
            self.started = time.monotonic()
            self.go = threading.Event()
            self.running = True
            self._size_warned = False
            self._blind = False

        ready = []
        for t in prof["triggers"]:
            wrong = model.problems(t, prof)
            if t["id"] == only_trigger:
                wrong = [w for w in wrong if "condition" not in w]
            if wrong:
                if t["id"] == only_trigger or t["enabled"] and not only_trigger:
                    self.on_log("warn", f"\"{t['name']}\" is skipped because {' and '.join(wrong)}.")
            else:
                ready.append(t)
        # Steps may run any trigger that works, even when only one is tried.
        self.ready = {t["id"]: t for t in ready}
        if only_trigger:
            ready = [t for t in ready if t["id"] == only_trigger]
        if not ready:
            self.running = False
            self.on_log("warn", "Nothing to run yet. Turn on a trigger that has a condition and an action.")
            self._set_state("off", "")
            return False

        lanes = {}
        for t in ready:
            lanes.setdefault(t["lane"].strip() or "Main", []).append(t)
        self._set_state("starting", "")
        self._threads = [threading.Thread(target=self._watch, daemon=True, name="watch")]
        if only_trigger:
            self._threads.append(threading.Thread(target=self._run_once, args=(ready[0],), daemon=True))
        else:
            self._threads += [threading.Thread(target=self._lane, args=(ts,), daemon=True, name=f"group {n}")
                              for n, ts in lanes.items()]
        for thread in self._threads:
            thread.start()
        self.on_log("info", f"Started \"{prof['name']}\".")
        return True

    def stop(self, why="Stopped."):
        with self._lock:
            if not self.running:
                return
            self.running = False
            self.cancel.value = 1
            self.go.set()
        self._release_keys()
        self.on_log("info", why)
        self._set_state("off", "")

    def _set_state(self, state, detail):
        if (state, detail) != (self.state, getattr(self, "_detail", None)):
            self.state, self._detail = state, detail
            self.on_state(state, detail)

    def _release_keys(self):
        for vk in list(self.held):
            self.held.discard(vk)
            try:
                self.win.key_event(vk, False)
            except Exception:
                pass

    # ------------------------------------------------------------ game window

    def _watch(self):
        """Pause when the game isn't there or in front. Stop on the corner."""
        last_search = 0.0
        while self.running:
            if self.corner_stop:
                x, y = self.win.mouse_position()
                if 0 <= x <= 1 and 0 <= y <= 1:
                    self.stop("Stopped because the mouse went to the top left corner.")
                    return
            wanted = self.profile["window"]
            pause = ""
            if wanted:
                if not self.win.window_exists(self.hwnd):
                    self.hwnd = None
                    if time.monotonic() - last_search > 1.0:
                        last_search = time.monotonic()
                        self.hwnd = self.win.find_window(wanted)
                name = wanted.get("exe") or wanted.get("title")
                if not self.hwnd:
                    pause = f"Waiting for {name} to open"
                elif not self.win.window_ok(self.hwnd):
                    pause = f"{name} is minimized"
                elif self.profile["only_focused"] and not self.win.is_foreground(self.hwnd):
                    pause = f"Paused until you click into {name}"
                else:
                    rect = self.win.client_rect(self.hwnd)
                    if rect and rect[2] > 0:
                        self.origin, self.bounds = rect[:2], rect
                        self._check_size(rect)
                    else:
                        pause = f"{name} has no picture yet"
            if not pause and not self.bounds:
                try:
                    self.bounds = self.look.desktop()
                except screen.GrabFailed:
                    pause = "Waiting to see the screen"
            if not self.running:
                return
            if pause:
                if self.go.is_set():
                    self.epoch += 1
                    self.cancel.value = 1
                    self.go.clear()
                    self._release_keys()
                self._set_state("waiting", pause)
            elif not self.go.is_set():
                self.cancel.value = 0
                self.go.set()
                self._set_state("running", "")
            time.sleep(0.04)

    def _check_size(self, rect):
        saved = self.profile.get("size")
        if saved and not self._size_warned and list(saved) != [rect[2], rect[3]]:
            self._size_warned = True
            self.on_log("warn", f"The game is {rect[2]}x{rect[3]} now, but you set this profile up at "
                                f"{saved[0]}x{saved[1]}. Spots and pictures may not line up.")

    # ------------------------------------------------------------ groups

    def _wait_ready(self):
        while self.running and not self.go.is_set():
            self.go.wait(0.5)
        return self.running

    def _lane(self, triggers):
        lane = {"last": time.monotonic()}
        memory = {t["id"]: {"ready_at": 0.0} for t in triggers}
        while self._wait_ready():
            epoch = self.epoch
            for t in triggers:
                if not self.running or self.epoch != epoch:
                    break
                if not self.enabled[t["id"]] or time.monotonic() < memory[t["id"]]["ready_at"]:
                    self._forget_frames(t["conditions"], memory[t["id"]])
                    continue
                try:
                    ok, found = self._check(t, memory[t["id"]], lane)
                    self._blind = False
                except screen.GrabFailed:
                    # Windows hides the screen while it's locked or asks for admin.
                    if not self._blind:
                        self._blind = True
                        self.on_log("warn", "The screen can't be seen right now. Still trying.")
                    self._forget_frames(t["conditions"], memory[t["id"]])
                    time.sleep(0.2)
                    continue
                except Exception as error:
                    self.on_log("error", f"\"{t['name']}\" was turned off: {error}")
                    self.enabled[t["id"]] = False
                    continue
                if not ok or self.epoch != epoch or not self.running:
                    continue
                self._consume(t, memory[t["id"]])
                self._fire(t, found, epoch)
                self._forget_frames(t["conditions"], memory[t["id"]])
                lane["last"] = time.monotonic()
                memory[t["id"]]["ready_at"] = lane["last"] + t["cooldown"] / 1000.0
            time.sleep(SCAN_GAP)

    def _run_once(self, t):
        try:
            self._try_steps(t)
        except Exception as error:
            self.on_log("error", f"\"{t['name']}\" hit a problem: {error}")
        self.stop("Test finished.")

    def _try_steps(self, t):
        if self._wait_ready():
            looks = [c for c in t["conditions"] if c["type"] in model.SCREEN_CONDITIONS and not c["not"]]
            found, give_up, memories = None, time.monotonic() + 3, {}
            # The game may still be drawing itself, so keep looking for a moment.
            while looks and found is None and self.running and time.monotonic() < give_up:
                for c in looks:
                    ok, spot, _ = self.look_for(c, memories.setdefault(c["id"], {}))
                    if ok:
                        found = spot
                        break
                else:
                    time.sleep(0.1)
            if looks and found is None and any(a.get("where") == "found" for a in t["actions"]):
                self.on_log("warn", f"\"{t['name']}\" didn't find anything on screen, so it had nowhere to click.")
            else:
                self._fire(t, found, self.epoch)

    def _fire(self, t, found, epoch, depth=0):
        self.fired[t["id"]] += 1
        self.on_fire(t["id"], self.fired[t["id"]])
        at = f" at {found[0]}, {found[1]}" if found else ""
        self.on_log("fire", f"{t['name']}{at}")
        try:
            for a in t["actions"]:
                self._do(a, found, epoch, depth)
        except Interrupted:
            pass
        except self.win.InputBlocked:
            self.stop("Windows blocked the input. If the game runs as administrator, "
                      "restart Stellar Games as administrator in Settings.")
        except Exception as error:
            self.on_log("error", f"\"{t['name']}\" hit a problem: {error}")

    # ------------------------------------------------------------ conditions

    def _check(self, t, memory, lane):
        """Returns (matches, where it was found in game coordinates)."""
        found = None
        results = []
        needs_spot = any(a.get("where") == "found" for a in t["actions"])
        # Cheap checks first, so the screen is only searched when it matters.
        conditions = sorted(t["conditions"], key=lambda c: c["type"] in model.SCREEN_CONDITIONS)
        for i, c in enumerate(conditions):
            if c["type"] in model.SCREEN_CONDITIONS:
                ok, spot, _ = self.look_for(c, memory.setdefault(c["id"], {}))
                if ok and not c["not"] and found is None:
                    found = spot
            else:
                ok = self._check_other(c, memory.setdefault(c["id"], {}), lane)
            ok = ok != c["not"]
            results.append(ok)
            if t["match"] == "all" and not ok:
                self._forget_frames(conditions[i + 1:], memory)
                return False, None
            if t["match"] == "any" and ok and (found or not needs_spot):
                return True, found
        return t["match"] == "all" and bool(results), found

    def _check_other(self, c, memory, lane):
        now = time.monotonic()
        kind = c["type"]
        if kind == "always":
            return True
        if kind == "timer":
            since = memory.get("fired_at")
            if since is None:
                return c["instant"] or now - self.started >= c["seconds"]
            return now - since >= c["seconds"]
        if kind == "count":
            return self.fired.get(c["trigger"], 0) - memory.get("count", 0) >= c["times"]
        if kind == "idle":
            return now - lane["last"] >= c["seconds"]
        if kind == "clock":
            today = datetime.datetime.now()
            due = model.parse_time(c["time"])
            minute = today.hour * 60 + today.minute
            return minute == due and (c["not"] or memory.get("day") != today.date())
        if kind == "variable":
            return compare(self.vars.get(c["name"], "0"), c["op"], c["value"])
        raise ValueError(f"unknown condition {kind}")

    def _consume(self, t, memory):
        """Reset the timers, counts and times of day that made the trigger fire.

        Each condition keeps its own memory, so two timers don't mix, and one
        that wasn't due yet keeps going.
        """
        for c in t["conditions"]:
            if c["type"] not in ("timer", "count", "clock"):
                continue
            own = memory.setdefault(c["id"], {})
            if c["type"] == "timer" and (c["not"] or self._check_other(c, own, None)):
                own["fired_at"] = time.monotonic()
            elif c["type"] == "count" and self._check_other(c, own, None):
                own["count"] = self.fired.get(c["trigger"], 0)
            elif c["type"] == "clock" and self._check_other(c, own, None):
                own["day"] = datetime.date.today()

    @staticmethod
    def _forget_frames(conditions, memory):
        """Movement is only compared between looks in a row. An older picture
        would show the trigger's own click as movement."""
        for c in conditions:
            memory.get(c["id"], {}).pop("frame", None)

    def _region(self, region):
        """A saved region (or the whole game) in screen coordinates."""
        if region:
            region = (region[0] + self.origin[0], region[1] + self.origin[1], region[2], region[3])
            return screen.clip(region, self.look.desktop())
        return screen.clip(self.bounds, self.look.desktop())

    def look_for(self, c, memory):
        """Check one screen condition: (matches, spot, plain words)."""
        ox, oy = self.origin
        if c["type"] == "pixel":
            area = self._region((*c["point"], 1, 1))
            if area is None:
                return False, None, "That pixel is off the screen."
            pixel = self.look.grab(area)[0, 0]
            want = screen.hex_to_bgr(c["color"])
            off = max(abs(int(a) - b) for a, b in zip(pixel, want))
            return off <= c["tolerance"], tuple(c["point"]), \
                f"The pixel is {screen.bgr_to_hex(pixel)}, which is {off} away."

        area = self._region(c.get("region"))
        if area is None:
            return False, None, "That area is off the screen."
        frame = self.look.grab(area)

        def spot(x, y):
            return area[0] + x - ox, area[1] + y - oy

        if c["type"] == "image":
            template = self._template(c["image"])
            score, x, y = screen.find_image(frame, template)
            # Rounded like the words, because even a perfect match can be 99.9999%.
            return round(score * 100) >= c["confidence"], spot(x, y), f"The best match is {score * 100:.0f}%."
        if c["type"] == "color":
            percent, x, y = screen.find_color(frame, c["color"], c["tolerance"])
            return percent > 0 and percent >= c["percent"], spot(x, y), \
                f"{percent:.2f}% of the area is that color."
        if c["type"] == "change":
            now = frame.copy()
            before, memory["frame"] = memory.get("frame"), now
            if memory.get("epoch") != self.epoch:  # don't compare across a pause
                memory["epoch"], before = self.epoch, None
            percent, x, y = screen.movement(before, now)
            return percent >= c["percent"], spot(x, y), f"{percent:.2f}% of the area moved."
        raise ValueError(f"unknown condition {c['type']}")

    def _template(self, name):
        if name not in self.templates:
            image = screen.load_image(model.data_dir() / "images" / name)
            if image is None:
                raise ValueError("its picture can't be opened. Capture it again.")
            self.templates[name] = image
        return self.templates[name]

    def test_condition(self, prof, c, rect):
        """Check one condition right now, for the editor's Test button."""
        self.profile, self.templates, self.epoch = prof, {}, 0
        self.origin = rect[:2] if rect else (0, 0)
        self.bounds = rect or self.look.desktop()
        memory = {}
        result = self.look_for(c, memory)
        if c["type"] == "change":
            time.sleep(0.25)
            result = self.look_for(c, memory)
        return result

    # ------------------------------------------------------------ actions

    def _live(self, epoch):
        if not self.running or self.epoch != epoch:
            raise Interrupted

    def _sleep(self, seconds, epoch):
        end = time.perf_counter() + seconds
        while True:
            self._live(epoch)
            left = end - time.perf_counter()
            if left <= 0:
                return
            time.sleep(min(left, 0.02))

    def _take_mouse(self, epoch):
        while not self._mouse.acquire(timeout=0.05):
            self._live(epoch)

    def _screen(self, point):
        return point[0] + self.origin[0], point[1] + self.origin[1]

    def _spot(self, a, found):
        if a["where"] == "point":
            return self._screen(a["point"])
        if a["where"] == "found" and found:
            return self._screen((found[0] + a["offset"][0], found[1] + a["offset"][1]))
        return None

    def _do(self, a, found, epoch, depth):
        self._live(epoch)
        win, kind = self.win, a["type"]
        if kind == "click":
            self._take_mouse(epoch)
            try:
                before = win.mouse_position() if a["restore"] else None
                win.blur_click(self.cancel, pos=self._spot(a, found), button=a["button"],
                               clicks=a["clicks"] if a["mode"] == "count" else 0,
                               seconds=a["seconds"] if a["mode"] == "time" else 0.0,
                               cps=a["cps"], duty=a["duty"], double=a["double"], smooth=a["smooth"])
                if before:
                    self._live(epoch)
                    win.move_mouse(*before)
            finally:
                self._mouse.release()
            self._live(epoch)
        elif kind == "key":
            for i in range(a["times"]):
                if i:
                    self._sleep(a["gap"] / 1000.0, epoch)
                self._press(a["keys"], a["hold"] / 1000.0, epoch)
        elif kind == "keydown":
            for vk in win.parse_keys(a["keys"]):
                self._key(vk, True)
        elif kind == "keyup":
            for vk in reversed(win.parse_keys(a["keys"])):
                self._key(vk, False)
        elif kind == "text":
            for ch in a["text"]:
                self._live(epoch)
                win.type_char(ch)
                self._sleep(0.02, epoch)
            if a["enter"]:
                self._press("enter", 0.04, epoch)
        elif kind == "wait":
            self._sleep((a["ms"] + random.uniform(0, a["random"])) / 1000.0, epoch)
        elif kind == "move":
            spot = self._spot(a, found)
            if spot:
                self._take_mouse(epoch)
                try:
                    win.move_mouse(*spot)
                finally:
                    self._mouse.release()
        elif kind == "drag":
            self._drag(self._screen(a["point"]), self._screen(a["to"]), a["ms"] / 1000.0, epoch)
        elif kind == "scroll":
            self._take_mouse(epoch)
            try:
                win.scroll(a["amount"])
            finally:
                self._mouse.release()
        elif kind == "sound":
            win.play_sound(a["sound"])
        elif kind == "macro":
            macro = next(m for m in self.profile["macros"] if m["id"] == a["macro"])
            self._play(macro, a["speed"] / 100.0, epoch)
        elif kind == "setvar":
            self._set_variable(a["name"], a["value"])
        elif kind == "trigger":
            self._switch(a, found, epoch, depth)
        elif kind == "stop":
            self.stop("Stopped by a trigger.")
            raise Interrupted

    def _key(self, vk, down):
        if not down:
            self.win.key_event(vk, False)
            self.held.discard(vk)
            return
        self.held.add(vk)
        self.win.key_event(vk, True)
        # A stop or pause can land in the middle. It must not leave the key down.
        if vk not in self.held or not self.running or not self.go.is_set():
            self.held.discard(vk)
            self.win.key_event(vk, False)
            raise Interrupted

    def _press(self, keys, hold, epoch):
        codes = self.win.parse_keys(keys)
        pressed = []
        try:
            for vk in codes:
                self._live(epoch)
                self._key(vk, True)
                pressed.append(vk)
            self._sleep(hold, epoch)
        finally:
            for vk in reversed(pressed):
                if vk in self.held:
                    self._key(vk, False)

    def _drag(self, start, end, seconds, epoch):
        self._take_mouse(epoch)
        down = False
        try:
            self.win.move_mouse(*start)
            self._sleep(0.03, epoch)
            self.win.mouse_button("left", True)
            down = True
            self._sleep(0.03, epoch)
            began = time.perf_counter()
            while (t := (time.perf_counter() - began) / seconds) < 1:
                self.win.move_mouse(round(start[0] + (end[0] - start[0]) * t),
                                    round(start[1] + (end[1] - start[1]) * t))
                self._sleep(0.008, epoch)
            self.win.move_mouse(*end)
            self._sleep(0.03, epoch)
        finally:
            if down:
                self.win.mouse_button("left", False)
            self._mouse.release()

    def _play(self, macro, speed, epoch):
        win = self.win
        buttons, keys = set(), set()
        self._take_mouse(epoch)
        try:
            began = time.perf_counter()
            for e in macro["events"]:
                self._sleep(e["t"] / speed - (time.perf_counter() - began), epoch)
                kind = e["type"]
                if kind in ("move", "down", "up", "wheel"):
                    win.move_mouse(*self._screen((e["x"], e["y"])))
                if kind in ("down", "up"):
                    win.mouse_button(e["button"], kind == "down")
                    (buttons.add if kind == "down" else buttons.discard)(e["button"])
                elif kind == "wheel":
                    win.scroll(e["amount"])
                elif kind in ("keydown", "keyup"):
                    vk = win.parse_keys(e["key"])[0]
                    self._key(vk, kind == "keydown")
                    (keys.add if kind == "keydown" else keys.discard)(vk)
        finally:
            for button in buttons:
                win.mouse_button(button, False)
            for vk in keys:
                if vk in self.held:
                    self._key(vk, False)
            self._mouse.release()

    def _set_variable(self, name, value):
        value = value.strip()
        if value[:1] in ("+", "-"):
            try:
                total = float(self.vars.get(name, "0")) + float(value)
                value = f"{total:g}"
            except ValueError:
                pass
        self.vars[name] = value
        self.on_log("info", f"{name} is now {value}")

    def _switch(self, a, found, epoch, depth):
        target = a["trigger"]
        if a["op"] == "run":
            if depth >= 10:
                raise ValueError("triggers keep running each other")
            if target in self.ready:
                self._fire(self.ready[target], found, epoch, depth + 1)
                self._live(epoch)
            return
        self.enabled[target] = {"on": True, "off": False}.get(a["op"], not self.enabled[target])


def compare(left, op, right):
    try:
        left, right = float(left), float(right)
    except ValueError:
        left, right = str(left).strip().lower(), str(right).strip().lower()
    return {"==": left == right, "!=": left != right, ">": left > right, "<": left < right}[op]


class Clicker:
    """The stand-alone auto clicker, which is Blur's engine with a hotkey."""

    def __init__(self, win, on_change=None):
        self.win = win
        self.on_change = on_change or (lambda running, note: None)
        self.count = ctypes.c_int64(0)
        self.cancel = ctypes.c_int32(1)
        self.running = False
        self._lock = threading.Lock()

    def start(self, options):
        with self._lock:
            if self.running:
                return
            if self.win.mouse_over_us():
                self.on_change(False, "Move the mouse off this window first, then press the hotkey.")
                return
            self.running = True
            self.cancel = ctypes.c_int32(0)
            self.count.value = 0
        threading.Thread(target=self._run, args=(dict(options), self.cancel), daemon=True).start()

    def stop(self):
        self.cancel.value = 1

    def toggle(self, options):
        self.stop() if self.running else self.start(options)

    def _run(self, o, cancel):
        self.on_change(True, "")
        note = ""
        try:
            self.win.blur_click(
                cancel, pos=o["point"], button=o["what"], key=o["key"] if o["what"] == "key" else None,
                clicks=int(o["limit"]) if o["limit_on"] else 0,
                seconds=o["time"] if o["time_on"] else 0.0,
                cps=o["cps"], duty=o["duty"], variation=o["variation"], double=o["double"],
                live=self.count)
        except self.win.InputBlocked:
            note = "Windows blocked the clicks. If the game runs as administrator, restart this app as administrator."
        except Exception as error:
            note = str(error)
        self.running = False
        self.on_change(False, note)
