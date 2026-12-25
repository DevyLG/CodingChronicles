"""Drives the real window against the pretend game, on Windows."""
import os, subprocess, sys, tempfile, time, faulthandler
faulthandler.dump_traceback_later(48, exit=True)
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(here))
os.environ["STELLAR_HOME"] = tempfile.mkdtemp(); out = sys.argv[1]
logfile = os.path.join(tempfile.mkdtemp(), "g.txt")
game = subprocess.Popen([sys.executable, os.path.join(here, "fake_game.py"), logfile])
from PySide6.QtCore import QEventLoop, QPoint, QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from stellar import model, winio
from stellar.ui import app as appmod, theme
def wait(ms): l = QEventLoop(); QTimer.singleShot(ms, l.quit); l.exec()
def lines(): return [l.split() for l in open(logfile)]
sys.excepthook = lambda *e: (sys.__excepthook__(*e), os._exit(1))
q = QApplication([]); q.setStyle("Fusion"); q.setQuitOnLastWindowClosed(False); theme.load_fonts(); q.setStyleSheet(theme.STYLE)
wait(2500)
w = appmod.MainWindow(); w.show(); wait(300)
info = next(x for x in winio.list_windows() if x["title"] == "Pretend Game"); w.set_game(info)
w.add_trigger(w._starters()[0][2]()); wait(200)
assert w.editor.warning.isVisible(), "should say what is missing"
form_row = w.editor.rows[0]
from PySide6.QtWidgets import QPushButton
cap = next(b for b in form_row.findChildren(QPushButton) if "Capture" in b.text()); cap.click(); wait(1000)
ov = w.picker.overlays[0]; ox, oy = 420, 160
QTest.mouseMove(ov, QPoint(ox + 290, oy + 190)); wait(50); ov.grab().save(f"{out}/p1_loupe.png")
QTest.mousePress(ov, Qt.MouseButton.LeftButton, pos=QPoint(ox + 300, oy + 200)); QTest.mouseMove(ov, QPoint(ox + 396, oy + 248)); wait(60)
ov.grab().save(f"{out}/p2_drag.png")
QTest.mouseRelease(ov, Qt.MouseButton.LeftButton, pos=QPoint(ox + 396, oy + 248)); wait(300)
c = w.prof["triggers"][0]["conditions"][0]; print("picked", c, w.prof["size"])
assert c["region"] == [240, 140, 217, 169] and c["image"]
assert not w.editor.warning.isVisible()
w.editor.rows[0]._test(); wait(1200); print("test says:", w.editor.rows[0].result.text()); assert "Yes" in w.editor.rows[0].result.text()
w.grab().save(f"{out}/p3_tested.png")
def play():
    """Wine's window manager won't hand over focus, so click into the game like a person would."""
    w.showMinimized(); wait(200); winio.move_mouse(420 + 700, 160 + 550); winio.mouse_button("left", True); winio.mouse_button("left", False); wait(200)
w.start.click(); play(); n = len(lines()); wait(1200)
print("state", w.engine.state, w.status.text()); w.engine.stop(); wait(100)
print(w.log_page.text.toPlainText()); print(lines())
got = [l for l in lines()[n:] if l[1] == "down"]; print("clicks", got); assert got and got[0][3:5] == ["348", "224"]
# leaving the game pauses it
w.start.click(); play(); assert w.engine.state == "running"; w.showNormal(); w.activateWindow(); wait(500); print("after leaving:", w.status.text()); assert "Paused" in w.status.text(); w.engine.stop(); wait(100)
# try steps, then undo a delete
n = len(lines()); w.try_trigger(w.prof["triggers"][0]); wait(500); play(); wait(900); w.showNormal(); print("try", lines()[n:], w.engine.running, w.log_page.text.toPlainText()[-260:]); assert len(lines()) > n
w.delete_trigger(w.prof["triggers"][0]); assert not w.prof["triggers"]; w.undo(); wait(50); assert len(w.prof["triggers"]) == 1
# every kind of condition and step opens in the editor
from stellar.model import CONDITIONS, ACTIONS
w.add_trigger(w._starters()[4][2]())
for table, items in ((CONDITIONS, w.selected["conditions"]), (ACTIONS, w.selected["actions"])):
    for kind in table: w.editor.add_item(items, table, kind); wait(5)
w.editor.move_item(items, items[2], -1); w.editor.copy_item(items, items[0]); w.editor.delete_item(items, items[0]); w.undo()
# recording
w._on_hotkey("record"); wait(200); winio.user32.keybd_event(0x42, 0x30, 0, 0); winio.user32.keybd_event(0x42, 0x30, 2, 0); wait(100); w._on_hotkey("record"); wait(100)
m = w.prof["macros"][0]; print("recorded", m["events"]); assert len([e for e in m["events"] if e["type"] != "move"]) == 2
w.macro_steps(m); w.copy_profile(); w.go_mini(); wait(50); w.leave_mini(); wait(500)
assert len(model.load_profiles()[0]) == 2
game.kill(); print("ALL GOOD", flush=True); os._exit(0)
