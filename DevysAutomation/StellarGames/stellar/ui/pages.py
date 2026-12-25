"""The Clicker, Recordings, Log and Settings pages."""

import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QScrollArea, QVBoxLayout, QWidget)

from .. import __version__, model
from . import theme
from .widgets import Empty, FloatSpin, KeyButton, Segments, Spin, Toggle, button, clear_layout, label, tiny


def count(n, what):
    return f"{n} {what}" + ("" if n == 1 else "s")


def page(title, subtitle):
    out = QWidget()
    out.setObjectName("page")
    box = QVBoxLayout(out)
    box.setContentsMargins(30, 24, 30, 24)
    box.setSpacing(12)
    box.addWidget(label(title, "h1"))
    if subtitle:
        box.addWidget(label(subtitle, "muted", True))
    return out, box


def panel(title):
    out = QFrame()
    out.setObjectName("panel")
    grid = QGridLayout(out)
    grid.setContentsMargins(20, 16, 20, 18)
    grid.setHorizontalSpacing(18)
    grid.setVerticalSpacing(11)
    grid.setColumnMinimumWidth(0, 165)
    grid.setColumnStretch(1, 1)
    grid.addWidget(label(title.upper(), "h2"), 0, 0, 1, 2)
    return out, grid


def add_row(grid, text, *widgets):
    row = grid.rowCount()
    title = label(text, "muted", True)
    grid.addWidget(title, row, 0)
    line = QHBoxLayout()
    line.setSpacing(10)
    for w in widgets:
        line.addWidget(w)
    line.addStretch()
    grid.addLayout(line, row, 1)
    return title


class ClickerPage(QScrollArea):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setWidgetResizable(True)
        self.o = app.settings["clicker"]
        inner, box = page("Clicker", "A plain auto clicker, running on Blur Auto Clicker's engine. "
                                     "Put the mouse where you want it and press the hotkey.")
        self.setWidget(inner)

        hero = QFrame()
        hero.setObjectName("panel")
        line = QHBoxLayout(hero)
        line.setContentsMargins(24, 18, 24, 18)
        left = QVBoxLayout()
        self.big = label("", "h1")
        self.big.setFont(theme.head_font(40))
        self.big.setStyleSheet(f"font-family: '{theme.HEAD}'; font-size: 40px;")
        self.note = label("", "muted", True)
        left.addWidget(self.big)
        left.addWidget(self.note)
        line.addLayout(left, 1)
        self.count = label("0", "h1")
        self.count.setStyleSheet(f"font-family: '{theme.HEAD}'; font-size: 40px;")
        right = QVBoxLayout()
        right.addWidget(self.count, 0, Qt.AlignmentFlag.AlignRight)
        right.addWidget(label("clicks this run", "muted"), 0, Qt.AlignmentFlag.AlignRight)
        line.addLayout(right)
        box.addWidget(hero)

        columns = QHBoxLayout()
        columns.setSpacing(12)
        box.addLayout(columns)

        first, g = panel("Speed")
        o = self.o
        self.cps = FloatSpin(o["cps"], 0.1, 500, lambda v: self._set("cps", v))
        add_row(g, "Clicks per second", self.cps)
        add_row(g, "Hold button (% of each click)", Spin(o["duty"], 0, 95, lambda v: self._set("duty", v)))
        add_row(g, "Vary the speed by (%)", Spin(o["variation"], 0, 100, lambda v: self._set("variation", v)))
        add_row(g, "Double clicks", Toggle(o["double"], lambda v: self._set("double", v), "Double clicks"))
        g.setRowStretch(g.rowCount(), 1)
        columns.addWidget(first, 1)

        second, g = panel("What and when")
        add_row(g, "Press", Segments([("left", "Left"), ("right", "Right"), ("middle", "Middle"), ("key", "Key")],
                                     o["what"], self._what))
        key = KeyButton(o["key"], modifiers=False)
        key.changed.connect(lambda v: self._set("key", v))
        key.listening.connect(app.pause_hotkeys)
        self.key_btn = key
        self.key_label = add_row(g, "Key to press", key)
        add_row(g, "Hotkey", Segments([("toggle", "Press to start, press to stop"), ("hold", "Only while held")],
                                      o["mode"], lambda v: self._set("mode", v)))
        self.spot = label("", "muted")
        add_row(g, "Where", button("Pick a spot", self._pick, "target"), self.spot,
                tiny("trash", "Click wherever the mouse is", lambda: self._spot(None)))
        add_row(g, "Stop after (clicks)", Toggle(o["limit_on"], lambda v: self._set("limit_on", v), "Click limit"),
                Spin(o["limit"], 1, 10000000, lambda v: self._set("limit", v)))
        add_row(g, "Stop after (seconds)", Toggle(o["time_on"], lambda v: self._set("time_on", v), "Time limit"),
                FloatSpin(o["time"], 0.1, 864000, lambda v: self._set("time", v)))
        columns.addWidget(second, 1)
        box.addWidget(label("Click engine: Blur Auto Clicker by Blur009 (GPL-3.0)", "muted"))
        box.addStretch()

        self.timer = QTimer(self, timeout=self.refresh)
        self.timer.start(100)
        self.message = ""
        self._what(o["what"])
        self._spot(o["point"])

    def _set(self, key, value):
        self.o[key] = value
        self.app.settings_changed()

    def _what(self, value):
        self._set("what", value)
        self.key_btn.setVisible(value == "key")
        self.key_label.setVisible(value == "key")

    def _pick(self):
        self.app.pick("point", lambda r: r and self._spot(r["screen"]), relative=False)

    def _spot(self, point):
        self._set("point", point)
        self.spot.setText(f"{point[0]}, {point[1]}" if point else "Wherever the mouse is")

    def show_change(self, running, note):
        self.message = note
        self.refresh()

    def refresh(self):
        running = self.app.clicker.running
        hotkey = self.app.settings["hotkey_clicker"].upper()
        self.big.setText("CLICKING" if running else "READY")
        color = theme.GREEN if running else theme.TEXT
        self.big.setStyleSheet(f"font-family: '{theme.HEAD}'; font-size: 40px; color: {color};")
        how = "Let go of" if running and self.o["mode"] == "hold" else "Press" if running else \
            "Hold" if self.o["mode"] == "hold" else "Press"
        self.note.setText(self.message or f"{how} {hotkey} to {'stop' if running else 'start'}.")
        self.count.setText(f"{self.app.clicker.count.value:,}")


class MacroPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setObjectName("page")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        inner, self.box = page("Recordings", "Record your keys and mouse once, then play them back from any trigger.")
        outer.addWidget(inner)
        line = QHBoxLayout()
        self.record = button("", app.toggle_record, "record", "gold")
        line.addWidget(self.record)
        self.status = label("", "muted")
        line.addWidget(self.status)
        line.addStretch()
        self.box.addLayout(line)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.list = QWidget()
        self.list.setObjectName("clear")
        self.rows = QVBoxLayout(self.list)
        self.rows.setContentsMargins(0, 6, 6, 0)
        self.rows.setSpacing(8)
        scroll.setWidget(self.list)
        self.box.addWidget(scroll, 1)

    def refresh(self):
        key = self.app.settings["hotkey_record"].upper()
        on = self.app.recorder is not None
        self.record.setText(f" Stop recording ({key})" if on else f" Record ({key})")
        self.record.setObjectName("recording" if on else "gold")
        self.record.setIcon(theme.icon("stop" if on else "record", theme.RED if on else "#1a1303"))
        self.record.style().unpolish(self.record)
        self.record.style().polish(self.record)
        self.status.setText("Recording everything you press and click..." if on else "")
        clear_layout(self.rows)
        macros = self.app.prof["macros"]
        if not macros:
            self.rows.addWidget(Empty("record", "No recordings yet",
                                      f"Press {key} in your game, do the thing, then press {key} again."))
            return
        for m in macros:
            self.rows.addWidget(self._row(m))
        self.rows.addStretch()

    def _row(self, m):
        row = QFrame()
        row.setObjectName("row")
        line = QHBoxLayout(row)
        line.setContentsMargins(12, 10, 10, 10)
        name = QLineEdit(m["name"])
        name.setMaximumWidth(300)
        name.textEdited.connect(lambda v: (m.update(name=v), self.app.edited()))
        line.addWidget(name, 1)
        clicks = sum(e["type"] == "down" for e in m["events"])
        keys = sum(e["type"] == "keydown" for e in m["events"])
        length = m["events"][-1]["t"] if m["events"] else 0
        line.addWidget(label(f"{length:.1f} s, {count(keys, 'key')}, {count(clicks, 'click')}", "muted"))
        line.addStretch()
        line.addWidget(button("Play", lambda: self.app.try_macro(m), "play"))
        line.addWidget(button("Make trigger", lambda: self.app.macro_steps(m), "list",
                              tip="Turns this recording into steps you can edit one by one"))
        line.addWidget(tiny("trash", "Delete", lambda: self.app.delete_macro(m)))
        return row


class LogPage(QWidget):
    COLORS = {"info": theme.MUTED, "fire": theme.GREEN, "warn": theme.GOLD, "error": theme.RED}

    def __init__(self, app):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        inner, box = page("Log", "Everything that fired, and why something didn't.")
        outer.addWidget(inner)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setMaximumBlockCount(2000)
        self.text.setStyleSheet("font-family: Consolas, monospace; font-size: 13px;")
        box.addWidget(self.text, 1)
        line = QHBoxLayout()
        line.addWidget(button("Clear", self.text.clear, "trash"))
        line.addStretch()
        box.addLayout(line)

    def add(self, level, text):
        bar = self.text.verticalScrollBar()
        at_end = bar.value() >= bar.maximum() - 4
        cursor = QTextCursor(self.text.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(self.COLORS[level]))
        start = "" if self.text.document().isEmpty() else "\n"
        cursor.insertText(f"{start}{time.strftime('%H:%M:%S')}  {text}", fmt)
        if at_end:
            bar.setValue(bar.maximum())


class SettingsPage(QScrollArea):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setWidgetResizable(True)
        inner, box = page("Settings", "")
        self.setWidget(inner)
        s = app.settings

        keys, g = panel("Hotkeys")
        for name, text in (("hotkey_run", "Start or stop triggers"), ("hotkey_stop", "Stop everything"),
                           ("hotkey_clicker", "Clicker"), ("hotkey_record", "Record")):
            b = KeyButton(s[name])
            b.changed.connect(lambda v, n=name, b=b: self._hotkey(n, v, b))
            b.listening.connect(app.pause_hotkeys)
            add_row(g, text, b)
        self.clash = label("", "warn", True)
        g.addWidget(self.clash, g.rowCount(), 0, 1, 2)
        box.addWidget(keys)

        general, g = panel("General")
        add_row(g, "Emergency corner", Toggle(s["corner_stop"], lambda v: self._set("corner_stop", v), "Emergency corner"),
                label("Push the mouse into the top left corner to stop", "muted"))
        add_row(g, "Start and stop sounds", Toggle(s["sounds"], lambda v: self._set("sounds", v), "Start and stop sounds"))
        add_row(g, "Keep on top", Toggle(s["on_top"], lambda v: self._set("on_top", v), "Keep on top"))
        admin = app.win.is_admin()
        add_row(g, "Administrator", *([label("Running as administrator")] if admin else
                [button("Restart as administrator", app.restart_as_admin),
                 label("Only needed if a game ignores the clicks", "muted")]))
        add_row(g, "Files", button("Open my profiles folder", app.open_folder, "window"))
        box.addWidget(general)
        box.addWidget(label(f"Stellar Games {__version__}. GPL-3.0. Click engine from Blur Auto Clicker by Blur009.\n"
                            "Many online games ban automation. Check your game's rules first.", "muted", True))
        box.addStretch()

    def _set(self, key, value):
        self.app.settings[key] = value
        self.app.settings_changed()

    def _hotkey(self, name, keys, widget):
        names = ("hotkey_run", "hotkey_stop", "hotkey_clicker", "hotkey_record")
        if any(self.app.settings[n] == keys for n in names if n != name):
            widget.keys = self.app.settings[name]
            widget._show()
            self.clash.setText(f"{keys.upper()} is already used above, so nothing changed.")
            return
        self.clash.setText("")
        self._set(name, keys)


def choose_window(parent, windows):
    """A list of open windows. Returns the picked one, or None."""
    from PySide6.QtWidgets import QDialog
    dialog = QDialog(parent)
    dialog.setWindowTitle("Pick your game")
    dialog.resize(560, 460)
    box = QVBoxLayout(dialog)
    box.setContentsMargins(22, 20, 22, 20)
    box.setSpacing(12)
    box.addWidget(label("Pick your game", "h1"))
    box.addWidget(label("Spots are saved relative to the game's window, and triggers wait until it's in front.",
                        "muted", True))
    items = QListWidget()
    for w in windows:
        item = QListWidgetItem(f"{w['title']}\n{w['exe']}" if w["exe"] else w["title"])
        item.setData(Qt.ItemDataRole.UserRole, w)
        items.addItem(item)
    box.addWidget(items, 1)
    line = QHBoxLayout()
    line.addStretch()
    line.addWidget(button("Cancel", dialog.reject))
    ok = button("Use this window", dialog.accept, name="gold")
    line.addWidget(ok)
    box.addLayout(line)
    items.itemDoubleClicked.connect(lambda _: dialog.accept())
    if items.count():
        items.setCurrentRow(0)
    else:
        ok.setEnabled(False)
        items.addItem("No windows are open. Start your game first.")
    if dialog.exec() and items.currentItem():
        return items.currentItem().data(Qt.ItemDataRole.UserRole)
    return None
