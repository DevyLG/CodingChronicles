"""A pretend game for the Windows test. Logs the input it gets."""
import sys, time
import numpy as np
from PySide6.QtCore import QRect, Qt, QTimer
from PySide6.QtGui import QImage, QPainter, QColor
from PySide6.QtWidgets import QApplication, QWidget
log = open(sys.argv[1], "w", buffering=1)
class Game(QWidget):
    def __init__(self):
        super().__init__(); self.setWindowTitle("Pretend Game"); self.setGeometry(420, 160, 800, 600)
        a = np.random.default_rng(3).integers(0, 255, (24, 48, 3), np.uint8)
        a = np.ascontiguousarray(np.repeat(np.repeat(a, 2, 0), 2, 1)); self.a = a
        self.img = QImage(a.data, 96, 48, 96 * 3, QImage.Format.Format_BGR888).copy(); self.shown = True
    def paintEvent(self, _):
        p = QPainter(self); p.fillRect(self.rect(), QColor("#203040"))
        if self.shown: p.drawImage(300, 200, self.img)
        p.fillRect(QRect(10, 10, 40, 40), QColor("#ff0000"))
    def w(self, *a): log.write(" ".join(map(str, (round(time.perf_counter(), 4), *a))) + "\n")
    def mousePressEvent(self, e):
        self.w("down", e.button().name, int(e.position().x()), int(e.position().y()))
        if self.shown and 300 <= e.position().x() < 396 and 200 <= e.position().y() < 248:
            self.shown = False; self.update(); QTimer.singleShot(700, self.back)
    mouseDoubleClickEvent = mousePressEvent
    def back(self): self.shown = True; self.update()
    def mouseReleaseEvent(self, e): self.w("up", e.button().name, int(e.position().x()), int(e.position().y()))
    def keyPressEvent(self, e):
        if not e.isAutoRepeat(): self.w("key", e.nativeVirtualKey(), e.nativeScanCode(), repr(e.text()))
    def keyReleaseEvent(self, e):
        if not e.isAutoRepeat(): self.w("keyup", e.nativeVirtualKey())
    def wheelEvent(self, e): self.w("wheel", e.angleDelta().y())
q = QApplication([]); g = Game(); g.show(); g.activateWindow(); QTimer.singleShot(45000, q.quit); q.exec()
