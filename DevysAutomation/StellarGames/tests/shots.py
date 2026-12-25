"""Developer tool: opens every page on Windows and saves a picture of each."""
import os, sys, tempfile, faulthandler
faulthandler.dump_traceback_later(50, exit=True)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["STELLAR_HOME"] = tempfile.mkdtemp()
out = sys.argv[1]
import numpy as np
from stellar import model, screen
from stellar.model import action as a, condition as c, trigger as t
p = model.profile("Blox grinder")
img = np.zeros((40, 130, 3), np.uint8); img[:] = (60, 170, 40); img[8:32, 20:110] = (230, 250, 230)
screen.save_image(model.data_dir() / "images" / "x.png", img)
m = {"id": "m1", "name": "Open the shop", "events": [{"t": 0, "type": "keydown", "key": "b"}, {"t": .1, "type": "keyup", "key": "b"}, {"t": 2.4, "type": "down", "button": "left", "x": 5, "y": 5}, {"t": 2.5, "type": "up", "button": "left", "x": 5, "y": 5}]}
p["macros"] = [m]
t1 = t("Collect reward", [c("image", image="x.png", region=[10, 10, 300, 200])], [a("click"), a("wait", ms=400, random=200), a("key", keys="ctrl+e")])
t2 = t("Heal when low", [c("pixel", point=[640, 710], color="#d13b3b", **{"not": True})], [a("key", keys="q")])
t3 = t("Stay in the game", [c("timer", seconds=240)], [a("key", keys="space")], enabled=False)
t4 = t("Sell every 20", [c("count", trigger=t1["id"], times=20)], [a("macro", macro="m1")])
p["triggers"] = [t1, t2, t3, t4]
model.save_profile(p)
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
from stellar.ui import theme, app as appmod
q = QApplication([]); q.setStyle("Fusion"); theme.load_fonts(); q.setStyleSheet(theme.STYLE)
w = appmod.MainWindow(); w.show()
def wait(ms):
    from PySide6.QtCore import QEventLoop
    l = QEventLoop(); QTimer.singleShot(ms, l.quit); l.exec()
wait(300)
w.editor.rows[0].set_open(True); wait(200); w.grab().save(f"{out}/1_triggers.png")
w.editor.rows[1].set_open(True); wait(200); w.grab().save(f"{out}/2_action.png")
for i, n in ((1, "clicker"), (2, "recordings"), (3, "log"), (4, "settings")):
    w.nav_group.button(i).click(); wait(150); w.grab().save(f"{out}/{i+2}_{n}.png")
w.nav_group.button(0).click(); w._on_state("running", ""); w._on_fired(t1["id"], 37); wait(900); w.say("\"Heal when low\" deleted", True); wait(60); w.grab().save(f"{out}/7_running.png")
w._on_state("off", ""); w.prof = model.profile("Empty"); w.profiles.append(w.prof); w._load_profile(); wait(150); w.grab().save(f"{out}/8_empty.png")
w.go_mini(); wait(150); w.mini.grab().save(f"{out}/9_mini.png")
print("ok", flush=True); os._exit(0)
