"""Small building blocks used all over the app."""

import math
import random
import time

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QComboBox, QDoubleSpinBox, QHBoxLayout,
                               QLabel, QPushButton, QSpinBox, QToolButton, QVBoxLayout, QWidget)

from .. import winio
from . import theme


def label(text, name="", wrap=False):
    out = QLabel(text)
    out.setObjectName(name)
    out.setWordWrap(wrap)
    out.setTextFormat(Qt.TextFormat.PlainText)
    return out


def button(text, on_click=None, icon=None, name="", color=None, tip=""):
    out = QPushButton(f" {text}" if icon and text else text)
    out.setObjectName(name)
    if icon:
        dark = name == "gold"
        out.setIcon(theme.icon(icon, color or ("#1a1303" if dark else theme.TEXT)))
    if on_click:
        out.clicked.connect(lambda: on_click())
    out.setCursor(Qt.CursorShape.PointingHandCursor)
    out.setToolTip(tip)
    return out


def tiny(icon, tip, on_click, color=theme.MUTED):
    out = QToolButton()
    out.setObjectName("tiny")
    out.setIcon(theme.icon(icon, color))
    out.setIconSize(QSize(18, 18))
    out.setToolTip(tip)
    out.setAccessibleName(tip)
    out.setCursor(Qt.CursorShape.PointingHandCursor)
    out.clicked.connect(lambda: on_click())
    return out


def clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()
        elif item.layout():
            clear_layout(item.layout())


class _NoWheel:
    """Scrolling the page shouldn't change a number the mouse passes over."""

    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class Spin(_NoWheel, QSpinBox):
    def __init__(self, value, lo, hi, on_change, suffix=""):
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setRange(lo, hi)
        self.setSuffix(suffix)
        self.setValue(int(value))
        self.setFixedWidth(130)
        self.valueChanged.connect(on_change)


class FloatSpin(_NoWheel, QDoubleSpinBox):
    def __init__(self, value, lo, hi, on_change, suffix=""):
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setDecimals(2)
        self.setRange(lo, hi)
        self.setSuffix(suffix)
        self.setValue(float(value))
        self.setFixedWidth(130)
        self.valueChanged.connect(on_change)

    def textFromValue(self, value):
        return f"{value:.2f}".rstrip("0").rstrip(".")


class Combo(_NoWheel, QComboBox):
    def __init__(self, options=(), value=None, on_change=None, width=0):
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        for key, text in options:
            self.addItem(text, key)
        if value is not None:
            self.setCurrentIndex(max(0, self.findData(value)))
        if width:
            self.setMinimumWidth(width)
        if on_change:
            self.currentIndexChanged.connect(lambda _: on_change(self.currentData()))

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.drawPixmap(self.width() - 25, self.height() // 2 - 8, theme.pixmap("arrow_down", theme.MUTED, 16))


class Toggle(QAbstractButton):
    def __init__(self, checked=False, on_change=None, tip=""):
        super().__init__()
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(40, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        if on_change:
            self.toggled.connect(on_change)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        on = self.isChecked()
        p.setPen(QPen(QColor(theme.GOLD if self.hasFocus() else (theme.GREEN if on else "#3a425a")), 1.3))
        p.setBrush(QColor(theme.GREEN if on else theme.RAISED))
        p.drawRoundedRect(QRectF(1, 2, 38, 20), 10, 10)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#04210f" if on else theme.MUTED))
        p.drawEllipse(QPointF(29 if on else 11, 12), 6.5, 6.5)


class Segments(QWidget):
    """A row of choices where one is always picked."""

    def __init__(self, options, value, on_change):
        super().__init__()
        self.setObjectName("clear")
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.group = QButtonGroup(self)
        for i, (key, text) in enumerate(options):
            b = QPushButton(text)
            b.setObjectName("seg")
            b.setCheckable(True)
            b.setChecked(key == value)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            if i == 0:
                b.setStyleSheet("border-top-left-radius: 8px; border-bottom-left-radius: 8px;")
            if i == len(options) - 1:
                b.setStyleSheet("border-top-right-radius: 8px; border-bottom-right-radius: 8px;")
            b.clicked.connect(lambda _=False, k=key: on_change(k))
            self.group.addButton(b)
            row.addWidget(b)
        row.addStretch()


class KeyButton(QPushButton):
    """Click it, then press the key or combo you want."""

    changed = Signal(str)
    listening = Signal(bool)

    def __init__(self, keys, modifiers=True):
        super().__init__()
        self.keys = keys
        self.modifiers = modifiers
        self.active = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(150)
        self.clicked.connect(self._listen)
        self._show()

    def _show(self):
        self.setText(" Press a key..." if self.active else f" {self.keys.upper()}" if self.keys else " Pick a key")
        self.setIcon(theme.icon("key", theme.GOLD if self.active else theme.MUTED))

    def _listen(self):
        self.active = True
        self._show()
        self.grabKeyboard()
        self.listening.emit(True)

    def _finish(self, keys=None):
        if not self.active:
            return
        self.active = False
        self.releaseKeyboard()
        # Give a hotkey that was just pressed time to be let go.
        QTimer.singleShot(300, lambda: self.listening.emit(False))
        if keys:
            self.keys = keys
            self.changed.emit(keys)
        self._show()

    def focusOutEvent(self, event):
        self._finish()
        super().focusOutEvent(event)

    def mousePressEvent(self, event):
        side = {Qt.MouseButton.BackButton: "mouse4", Qt.MouseButton.ForwardButton: "mouse5"}
        if self.active and event.button() in side:
            self._finish(side[event.button()])
        else:
            super().mousePressEvent(event)

    def event(self, event):
        # Tab and friends would move the focus before keyPressEvent sees them.
        if self.active and event.type() == QEvent.Type.KeyPress:
            self._key(event)
            return True
        if self.active and event.type() == QEvent.Type.KeyRelease:
            self._key_up(event)
            return True
        return super().event(event)

    MOD_KEYS = {0x10: "shift", 0x11: "ctrl", 0x12: "alt", 0x5B: "win", 0x5C: "win",
                0xA0: "shift", 0xA1: "shift", 0xA2: "ctrl", 0xA3: "ctrl", 0xA4: "alt", 0xA5: "alt"}

    def _mods(self, event):
        flags = event.modifiers()
        M = Qt.KeyboardModifier
        return [n for n, f in (("ctrl", M.ControlModifier), ("shift", M.ShiftModifier),
                               ("alt", M.AltModifier), ("win", M.MetaModifier)) if flags & f]

    def _key(self, event):
        vk = event.nativeVirtualKey()
        if vk in self.MOD_KEYS or event.isAutoRepeat():
            return
        name = winio.NAMES.get(vk)
        if name:
            mods = self._mods(event) if self.modifiers else []
            self._finish("+".join([*mods, name]))

    def _key_up(self, event):
        # A modifier pressed and let go on its own counts as the key.
        name = self.MOD_KEYS.get(event.nativeVirtualKey())
        if name:
            self._finish(name)


class StarField(QWidget):
    """The header. Stars drift while idle and streak past while running."""

    def __init__(self):
        super().__init__()
        rng = random.Random(7)
        self.stars = [[rng.random(), rng.random(), rng.uniform(0.25, 1.0), rng.uniform(0, 6.3)]
                      for _ in range(110)]
        self.speed = 0.0
        self.mode = "off"
        self.last = time.monotonic()
        self.timer = QTimer(self, timeout=self._tick)
        self.timer.start(33)

    def set_mode(self, mode):
        self.mode = mode
        self.update()

    def _tick(self):
        if not self.isVisible() or self.window().isMinimized():
            return
        # Don't take frames from the game while it is in front.
        self.timer.setInterval(33 if self.window().isActiveWindow() else 250)
        now = time.monotonic()
        dt, self.last = min(now - self.last, 0.3), now
        goal = {"running": 0.55, "waiting": 0.06, "starting": 0.2}.get(self.mode, 0.012)
        self.speed += (goal - self.speed) * min(1, dt * 2.5)
        for s in self.stars:
            s[0] -= dt * self.speed * s[2]
            if s[0] < -0.05:
                s[0] += 1.1
                s[1] = random.random()
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        glow = QLinearGradient(0, 0, w, 0)
        tint = {"running": "#0f2b22", "waiting": "#2b2412"}.get(self.mode, "#171c30")
        glow.setColorAt(0, QColor(theme.PANEL))
        glow.setColorAt(0.55, QColor(tint))
        glow.setColorAt(1, QColor(theme.PANEL))
        p.fillRect(self.rect(), glow)
        now = time.monotonic()
        for x, y, depth, phase in self.stars:
            color = QColor("#ffe9b8" if depth > 0.8 else "#cfd8f2")
            color.setAlphaF(0.12 + 0.5 * depth * (0.7 + 0.3 * math.sin(now * 1.4 + phase)))
            p.setPen(QPen(color, 0.7 + depth, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            streak = self.speed * depth * 70
            p.drawLine(QPointF(x * w, y * h), QPointF(x * w + max(0.1, streak), y * h))
        p.setPen(QPen(QColor(theme.LINE), 1))
        p.drawLine(0, h - 1, w, h - 1)


def draw_star(p, cx, cy, r, color):
    points = []
    for i in range(8):
        a = i * math.pi / 4 - math.pi / 2
        d = r if i % 2 == 0 else r * 0.27
        points.append(QPointF(cx + math.cos(a) * d, cy + math.sin(a) * d))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawPolygon(QPolygonF(points))


class Logo(QWidget):
    def __init__(self, size=34):
        super().__init__()
        self.setFixedSize(size, size)
        self.color = theme.GOLD

    def set_color(self, color):
        self.color = color
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self.width() / 2
        draw_star(p, c, c, c - 1, self.color)
        draw_star(p, self.width() * 0.84, self.height() * 0.18, c * 0.32, self.color)


class Empty(QWidget):
    """What a page shows before there is anything on it."""

    def __init__(self, icon, title, text, *buttons):
        super().__init__()
        self.setObjectName("clear")
        box = QVBoxLayout(self)
        box.setContentsMargins(30, 40, 30, 40)
        box.setSpacing(10)
        box.addStretch()
        picture = QLabel()
        picture.setPixmap(theme.pixmap(icon, theme.GOLD, 40))
        for widget in (picture, label(title, "h1", True), label(text, "muted", True)):
            widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
            box.addWidget(widget)
        for b in buttons:
            row = QHBoxLayout()
            row.addStretch()
            row.addWidget(b)
            row.addStretch()
            box.addLayout(row)
        box.addStretch()
