"""Runs the real engine against the pretend game, on Windows."""
import ctypes, os, subprocess, sys, tempfile, time, faulthandler, threading
faulthandler.dump_traceback_later(50, exit=True)
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(here))
os.environ["STELLAR_HOME"] = tempfile.mkdtemp()
import numpy as np
from stellar import model, screen, winio
from stellar.engine import Clicker, Engine
from stellar.model import action as a, condition as c, trigger as t
logfile = os.path.join(tempfile.mkdtemp(), "g.txt")
game = subprocess.Popen([sys.executable, os.path.join(here, "fake_game.py"), logfile])
def lines(): return [l.split() for l in open(logfile)] if os.path.exists(logfile) else []
for _ in range(100):
    w = next((w for w in winio.list_windows() if w["title"] == "Pretend Game"), None)
    if w: break
    time.sleep(0.1)
time.sleep(1); print("window", w, winio.client_rect(w["hwnd"])); winio.bring_to_front(w["hwnd"]); time.sleep(.3)
print("front", winio.is_foreground(w["hwnd"]))
raw = np.random.default_rng(3).integers(0, 255, (24, 48, 3), np.uint8)
screen.save_image(model.data_dir() / "images" / "b.png", np.repeat(np.repeat(raw, 2, 0), 2, 1))
p = model.profile("test"); p["window"] = {"exe": w["exe"], "title": w["title"]}; p["size"] = [800, 600]
e = Engine(winio, on_log=lambda *x: print("  log", *x), on_state=lambda *x: print("  state", *x))
def go(name, secs, *ts):
    print("==", name); n = len(lines()); p["triggers"] = list(ts); e.start(p); time.sleep(secs); e.stop("off"); time.sleep(.15)
    out = lines()[n:]; [print("   ", *l) for l in out[:14]]; print("    total", len(out)); return out
r = go("image click", 2.2, t("img", [c("image", image="b.png")], [a("click")], cooldown=100))
downs = [l for l in r if l[1] == "down"]; assert len(downs) >= 2 and all(l[3:5] == ["348", "224"] for l in downs), downs
r = go("color + restore", .8, t("red", [c("color", color="#ff0000", tolerance=5, region=[0, 0, 200, 200], percent=1)], [a("click", button="right", restore=True)], cooldown=5000))
assert r[0][2] == "RightButton" and 28 <= int(r[0][3]) <= 31
r = go("keys", 1.6, t("k", [c("always")], [a("key", keys="ctrl+e"), a("key", keys="up"), a("text", text="Hi é!"), a("scroll", amount=-2)], cooldown=9000))
assert any(l[1] == "wheel" for l in r) and any(l[1:3] == ["key", "38"] for l in r)
r = go("drag", 1.0, t("d", [c("always")], [a("drag", point=[100, 400], to=[300, 420], ms=300)], cooldown=9000))
assert r[0][3:5] == ["100", "400"] and r[-1][3:5] == ["300", "420"], r
print("== clicker speed")
x, y, *_ = winio.client_rect(w["hwnd"])
for cps in (10, 50, 200, 500):
    cancel = ctypes.c_int32(0); s = time.perf_counter()
    n = winio.blur_click(cancel, pos=(x + 500, y + 400), clicks=0, seconds=2, cps=cps); d = time.perf_counter() - s
    print(f"   asked {cps}/s, sent {n / d:.1f}/s")
    assert abs(n / d - cps) / cps < .08
print("== recorder ignores our input, hears others")
rec = winio.Recorder(); rec.start(); time.sleep(.1); winio.key_event(0x41, True); winio.key_event(0x41, False)
winio.user32.keybd_event(0x42, 0x30, 0, 0); time.sleep(.05); winio.user32.keybd_event(0x42, 0x30, 2, 0)
winio.user32.SetCursorPos(x + 50, y + 300); winio.user32.mouse_event(2, 0, 0, 0, 0); time.sleep(.05); winio.user32.mouse_event(4, 0, 0, 0, 0); time.sleep(.2)
ev = rec.stop(); print("  ", ev); assert [z["type"] for z in ev if z["type"] != "move"] == ["keydown", "keyup", "down", "up"]
print("== hotkey"); hits = []; h = winio.Hotkeys(); h.set({"x": ("f6", lambda: hits.append("down"), lambda: hits.append("up"))}); h.start()
time.sleep(.3); winio.user32.keybd_event(0x75, 0x40, 0, 0); time.sleep(.1); winio.user32.keybd_event(0x75, 0x40, 2, 0); time.sleep(.1); print("  ", hits); assert hits == ["down", "up"]
game.kill(); print("ALL GOOD", flush=True); os._exit(0)
