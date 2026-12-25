"""Freezes the screen so a spot, a color, an area or a picture can be picked."""

import ctypes
import sys
from ctypes import wintypes

from PySide6.QtCore import QObject, QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .. import screen
from . import theme

HELP = {
    "point": "Click the spot you want",
    "pixel": "Click the pixel you want. Its color is saved too",
    "color": "Click the color you want",
    "region": "Drag a box around the area to look in",
    "image": "Drag a tight box around the thing to look for",
}


def physical_rect(qscreen):
    """A screen's place on the desktop in real pixels, whatever the scaling."""
    if sys.platform == "win32":
        class MONITORINFOEX(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD),
                        ("szDevice", wintypes.WCHAR * 32)]

        found = []
        proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                       ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
        user32 = ctypes.WinDLL("user32")
        user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEX)]
        user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
        user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                                               proc_type, wintypes.LPARAM]

        def each(monitor, _dc, _rect, _data):
            info = MONITORINFOEX(cbSize=ctypes.sizeof(MONITORINFOEX))
            if user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                r = info.rcMonitor
                found.append((info.szDevice, (r.left, r.top, r.right - r.left, r.bottom - r.top)))
            return True

        user32.EnumDisplayMonitors(None, None, proc_type(each), 0)
        # Qt reports either the device name or the monitor's model name.
        for device, rect in found:
            if device == qscreen.name():
                return rect
        g, dpr = qscreen.geometry(), qscreen.devicePixelRatio()
        size = (round(g.width() * dpr), round(g.height() * dpr))
        # Qt keeps each screen's top left corner in real pixels.
        for _, rect in found:
            if rect[:2] == (g.x(), g.y()):
                return rect
        for _, rect in found:
            if rect[2:] == size:
                return rect
    g, dpr = qscreen.geometry(), qscreen.devicePixelRatio()
    return g.x(), g.y(), round(g.width() * dpr), round(g.height() * dpr)


class Overlay(QWidget):
    def __init__(self, picker, qscreen):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.picker = picker
        self.rect_px = physical_rect(qscreen)
        self.frame = screen.grab(self.rect_px).copy()
        h, w = self.frame.shape[:2]
        self.image = QImage(self.frame.data, w, h, w * 3, QImage.Format.Format_BGR888).copy()
        self.setGeometry(qscreen.geometry())
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)
        self.pos_px = None
        self.start_px = None

    def _to_px(self, pos):
        x = min(max(pos.x() * self.rect_px[2] / self.width(), 0), self.rect_px[2] - 1)
        y = min(max(pos.y() * self.rect_px[3] / self.height(), 0), self.rect_px[3] - 1)
        return QPoint(int(x), int(y))

    def _from_px(self, rect):
        sx, sy = self.width() / self.rect_px[2], self.height() / self.rect_px[3]
        return QRectF(rect.x() * sx, rect.y() * sy, rect.width() * sx, rect.height() * sy)

    def _box(self):
        return QRect(self.start_px, self.pos_px).normalized()

    def mouseMoveEvent(self, event):
        self.pos_px = self._to_px(event.position())
        self.update()

    def leaveEvent(self, _):
        if not self.start_px:
            self.pos_px = None
            self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self.picker.finish(None)
        elif event.button() == Qt.MouseButton.LeftButton:
            self.pos_px = self._to_px(event.position())
            if self.picker.mode in ("region", "image"):
                self.start_px = self.pos_px
            else:
                x, y = self.pos_px.x(), self.pos_px.y()
                self.picker.finish({"point": [self.rect_px[0] + x, self.rect_px[1] + y],
                                    "color": screen.bgr_to_hex(self.frame[y, x])})

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or not self.start_px:
            return
        self.pos_px = self._to_px(event.position())
        box = self._box()
        self.start_px = None
        if box.width() < 4 or box.height() < 4:
            self.update()
            return
        crop = self.frame[box.y():box.y() + box.height(), box.x():box.x() + box.width()].copy()
        self.picker.finish({"region": [self.rect_px[0] + box.x(), self.rect_px[1] + box.y(),
                                       box.width(), box.height()], "image": crop})

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.picker.finish(None)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(QRectF(self.rect()), self.image)
        p.fillRect(self.rect(), QColor(5, 7, 14, 90))
        if self.start_px and self.pos_px:
            box = self._box()
            area = self._from_px(box)
            p.drawImage(area, self.image, QRectF(box))
            p.setPen(QPen(QColor(theme.GOLD), 2))
            p.drawRect(area)
            self._tag(p, area.topLeft() + QPointF(0, -32), f"{box.width()} x {box.height()}")
        elif self.pos_px:
            self._loupe(p)
        text = HELP[self.picker.mode] + ".  Esc cancels."
        font = QFont(theme.BODY)
        font.setPixelSize(17)
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        width = p.fontMetrics().horizontalAdvance(text) + 44
        bar = QRectF((self.width() - width) / 2, 26, width, 44)
        if self.pos_px and self._from_px(QRect(self.pos_px, self.pos_px)).y() < 100:
            bar.moveTop(self.height() - 70)
        p.setPen(QPen(QColor(theme.GOLD), 1))
        p.setBrush(QColor(theme.BG))
        p.drawRoundedRect(bar, 12, 12)
        p.setPen(QColor(theme.TEXT))
        p.drawText(bar, Qt.AlignmentFlag.AlignCenter, text)

    def _tag(self, p, at, text):
        font = QFont(theme.BODY)
        font.setPixelSize(14)
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        box = QRectF(max(4, at.x()), max(4, at.y()), p.fontMetrics().horizontalAdvance(text) + 18, 26)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.BG))
        p.drawRoundedRect(box, 6, 6)
        p.setPen(QColor(theme.TEXT))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    def _loupe(self, p):
        """A magnifier beside the mouse, so single pixels can be hit."""
        half, cell = 7, 11
        size = (half * 2 + 1) * cell
        x, y = self.pos_px.x(), self.pos_px.y()
        at = self._from_px(QRect(self.pos_px, self.pos_px)).topLeft()
        left = at.x() + 26 if at.x() + 40 + size < self.width() else at.x() - 26 - size
        top = at.y() + 26 if at.y() + 80 + size < self.height() else at.y() - 60 - size
        box = QRectF(left, top, size, size)
        p.fillRect(box, QColor(theme.BG))
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        h, w = self.frame.shape[:2]
        for row in range(-half, half + 1):
            for col in range(-half, half + 1):
                px, py = x + col, y + row
                if 0 <= px < w and 0 <= py < h:
                    b, g, r = (int(v) for v in self.frame[py, px])
                    p.fillRect(QRectF(left + (col + half) * cell, top + (row + half) * cell, cell, cell),
                               QColor(r, g, b))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#000000"), 3))
        middle = QRectF(left + half * cell, top + half * cell, cell, cell)
        p.drawRect(middle)
        p.setPen(QPen(QColor(theme.GOLD), 1.5))
        p.drawRect(middle)
        p.drawRect(box)
        self._tag(p, QPointF(left, top + size + 6),
                  f"{screen.bgr_to_hex(self.frame[y, x])}   {self.rect_px[0] + x}, {self.rect_px[1] + y}")


class Picker(QObject):
    """Hides the app, brings the game up, and lets the person pick.

    done carries a dict with point and color, or region and image, in screen
    pixels. It carries None when the person backs out.
    """

    done = Signal(object)

    def __init__(self, mode, windows, win=None, hwnd=None):
        super().__init__()
        self.mode, self.win, self.hwnd = mode, win, hwnd
        self.hidden = [w for w in windows if w.isVisible()]
        self.overlays = []
        self.finished = False
        if hwnd:
            win.bring_to_front(hwnd)  # only allowed while we're still in front
        for w in self.hidden:
            w.hide()
        # Esc has to work even when Windows leaves the keyboard with the game.
        self.esc = QTimer(self, interval=30, timeout=self._check_esc)
        QTimer.singleShot(400, self._show)

    def _check_esc(self):
        if self.win and self.win.key_is_down("esc"):
            self.finish(None)

    def _show(self):
        try:
            self.overlays = [Overlay(self, s) for s in QGuiApplication.screens()]
        except Exception:
            self.finish(None)
            return
        for o in self.overlays:
            o.show()
            o.raise_()
        self.esc.start()
        self.overlays[0].activateWindow()
        self.overlays[0].setFocus()

    def finish(self, result):
        if self.finished:
            return
        self.finished = True
        self.esc.stop()
        overlays, self.overlays = self.overlays, []
        for o in overlays:
            o.close()
            o.deleteLater()
        for w in self.hidden:
            w.show()
            w.raise_()
            w.activateWindow()
        self.done.emit(result)
