"""The main window, and everything that ties the pages to the engine."""

import copy
import os
import sys
import threading

from PySide6.QtCore import QLockFile, QObject, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFileDialog, QFrame, QHBoxLayout, QInputDialog,
                               QMainWindow, QMenu, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QStackedWidget,
                               QToolButton, QVBoxLayout, QWidget)

from .. import model, screen, winio
from ..engine import Clicker, Engine
from . import theme
from .editor import Editor
from .pages import ClickerPage, LogPage, MacroPage, SettingsPage, choose_window
from .picker import Picker
from .widgets import Combo, Empty, Logo, StarField, Toggle, button, clear_layout, label, tiny


class Bridge(QObject):
    """Carries news from the engine's threads to the window."""

    state = Signal(str, str)
    fired = Signal(str, int)
    log = Signal(str, str)
    clicker = Signal(bool, str)
    tested = Signal(object)
    hotkey = Signal(str)


class TriggerCard(QFrame):
    def __init__(self, t, app):
        super().__init__()
        self.setObjectName("card")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.t, self.app = t, app
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        box = QHBoxLayout(self)
        box.setContentsMargins(14, 11, 8, 11)
        box.setSpacing(10)
        words = QVBoxLayout()
        words.setSpacing(2)
        self.name = label("", wrap=True)
        self.name.setStyleSheet("font-size: 15px; font-weight: 600;")
        self.summary = label("", "muted", True)
        self.summary.setStyleSheet("font-size: 13px;")
        words.addWidget(self.name)
        words.addWidget(self.summary)
        words.addStretch()
        box.addLayout(words, 1)
        side = QVBoxLayout()
        side.addWidget(Toggle(t["enabled"], self._enable, "Trigger on or off"), 0, Qt.AlignmentFlag.AlignRight)
        self.menu_btn = tiny("dots", "More", self._menu)
        side.addWidget(self.menu_btn, 0, Qt.AlignmentFlag.AlignRight)
        self.fired = label("")
        self.fired.setStyleSheet(f"color: {theme.GREEN}; font-weight: 600; font-size: 13px;")
        side.addWidget(self.fired, 0, Qt.AlignmentFlag.AlignRight)
        side.addStretch()
        box.addLayout(side)
        self.flash = QTimer(self, singleShot=True, timeout=lambda: self.setStyleSheet(""))
        self.refresh()

    def refresh(self):
        t = self.t
        self.name.setText(t["name"] or "Unnamed")
        self.summary.setText(model.describe_trigger(t, self.app.prof))
        self.name.setEnabled(t["enabled"])
        color = theme.TEXT if t["enabled"] else theme.MUTED
        self.name.setStyleSheet(f"font-size: 15px; font-weight: 600; color: {color};")

    def select(self, on):
        self.setProperty("selected", on)
        self.style().unpolish(self)
        self.style().polish(self)

    def show_fired(self, count):
        self.fired.setText(f"{count:,}x" if count else "")
        if count:
            self.setStyleSheet(f"#card {{ border-color: {theme.GREEN}; }}")
            self.flash.start(180)

    def mousePressEvent(self, _):
        self.app.select(self.t)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Space):
            self.app.select(self.t)
        else:
            super().keyPressEvent(event)

    def _enable(self, on):
        self.t["enabled"] = on
        self.refresh()
        self.app.edited()

    def _menu(self):
        menu = QMenu(self)
        items = self.app.prof["triggers"]
        i = items.index(self.t)
        menu.addAction(theme.icon("copy"), "Duplicate", lambda: self.app.copy_trigger(self.t))
        up = menu.addAction(theme.icon("arrow_up"), "Move up", lambda: self.app.move_trigger(self.t, -1))
        up.setEnabled(i > 0)
        down = menu.addAction(theme.icon("arrow_down"), "Move down", lambda: self.app.move_trigger(self.t, 1))
        down.setEnabled(i < len(items) - 1)
        menu.addSeparator()
        menu.addAction(theme.icon("trash", theme.RED), "Delete", lambda: self.app.delete_trigger(self.t))
        menu.exec(self.menu_btn.mapToGlobal(self.menu_btn.rect().bottomLeft()))


class Mini(QWidget):
    """A small always-on-top bar for when the full window is in the way."""

    def __init__(self, app):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.app = app
        self.setWindowTitle("Stellar Games")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame()
        frame.setObjectName("panel")
        outer.addWidget(frame)
        line = QHBoxLayout(frame)
        line.setContentsMargins(12, 8, 8, 8)
        line.setSpacing(10)
        self.logo = Logo(22)
        line.addWidget(self.logo)
        self.text = label("")
        self.text.setMinimumWidth(180)
        line.addWidget(self.text, 1)
        self.start = button("", app.toggle_run)
        line.addWidget(self.start)
        line.addWidget(tiny("expand", "Back to the full window", app.leave_mini))
        self.drag = None

    def mousePressEvent(self, event):
        self.drag = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event):
        if self.drag is not None:
            self.move(event.globalPosition().toPoint() - self.drag)

    def mouseReleaseEvent(self, _):
        self.drag = None

    def closeEvent(self, event):
        event.ignore()
        self.app.leave_mini()


class MainWindow(QMainWindow):
    def __init__(self, win=winio):
        super().__init__()
        self.win = win
        self.settings = model.load_settings()
        self.profiles, bad = model.load_profiles()
        if not self.profiles:
            self.profiles = [model.profile()]
        self.prof = next((p for p in self.profiles if p["id"] == self.settings["last_profile"]), self.profiles[0])
        self.selected = None
        self.undo_copy = None
        self.recorder = None
        self.picker = None
        self.cards = {}
        self.after_run = None

        self.bridge = Bridge()
        self.engine = Engine(win, self.bridge.state.emit, self.bridge.fired.emit, self.bridge.log.emit)
        self.clicker = Clicker(win, self.bridge.clicker.emit)
        self.hotkeys = win.Hotkeys()
        self.test_done = None

        self.setWindowTitle("Stellar Games")
        self.resize(1180, 780)
        self.setMinimumSize(980, 620)
        self._build()
        self.mini = Mini(self)

        self.bridge.state.connect(self._on_state)
        self.bridge.fired.connect(self._on_fired)
        self.bridge.log.connect(self._on_log)
        self.bridge.clicker.connect(self.clicker_page.show_change)
        self.bridge.tested.connect(lambda r: self.test_done and self.test_done(r))
        self.bridge.hotkey.connect(self._on_hotkey)

        self.save_timer = QTimer(self, singleShot=True, interval=400, timeout=self.save)
        self.settings_timer = QTimer(self, singleShot=True, interval=400,
                                     timeout=lambda: model.save_settings(self.settings))
        self.apply_settings()
        self.hotkeys.start()
        self._load_profile()
        self._on_state("off", "")
        self._on_log("info", "Ready.")
        for name in bad:
            self._on_log("error", f"The profile file {name} is damaged, so it wasn't opened. "
                                  "It's still in your profiles folder.")

    # ------------------------------------------------------------ layout

    def _build(self):
        root = QWidget()
        root.setObjectName("page")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.sky = StarField()
        self.sky.setFixedHeight(92)
        outer.addWidget(self.sky)
        head = QHBoxLayout(self.sky)
        head.setContentsMargins(22, 0, 22, 0)
        head.setSpacing(14)
        self.logo = Logo(38)
        head.addWidget(self.logo)
        names = QVBoxLayout()
        names.setSpacing(0)
        names.addStretch()
        title = label("STELLAR GAMES", "h1")
        names.addWidget(title)
        self.status = label("", "muted")
        self.status.setMinimumWidth(250)
        names.addWidget(self.status)
        names.addStretch()
        head.addLayout(names)
        head.addStretch(1)
        self.profile_box = Combo(width=170)
        self.profile_box.setMaximumWidth(240)
        self.profile_box.setAccessibleName("Profile")
        self.profile_box.activated.connect(self._pick_profile)
        head.addWidget(self.profile_box)
        self.profile_menu_btn = tiny("dots", "Profiles", self._profile_menu, theme.TEXT)
        head.addWidget(self.profile_menu_btn)
        self.game_btn = button("", self._game_menu, "window")
        self.game_btn.setMaximumWidth(230)
        head.addWidget(self.game_btn)
        head.addWidget(tiny("shrink", "Mini bar", self.go_mini, theme.TEXT))
        self.start = QPushButton()
        self.start.setFixedSize(172, 52)
        self.start.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start.clicked.connect(self.toggle_run)
        head.addWidget(self.start)

        body = QHBoxLayout()
        body.setSpacing(0)
        outer.addLayout(body, 1)
        nav = QFrame()
        nav.setObjectName("nav")
        nav.setFixedWidth(96)
        nav_box = QVBoxLayout(nav)
        nav_box.setContentsMargins(8, 14, 8, 14)
        nav_box.setSpacing(6)
        self.stack = QStackedWidget()
        self.nav_group = QButtonGroup(self)
        self.trigger_page = self._build_triggers()
        self.clicker_page = ClickerPage(self)
        self.macro_page = MacroPage(self)
        self.log_page = LogPage(self)
        self.settings_page = SettingsPage(self)
        pages = [("bolt", "Triggers", self.trigger_page), ("mouse", "Clicker", self.clicker_page),
                 ("record", "Recordings", self.macro_page), ("list", "Log", self.log_page),
                 ("gear", "Settings", self.settings_page)]
        for i, (icon, text, widget) in enumerate(pages):
            b = QToolButton()
            b.setText(text)
            b.setIcon(theme.icon(icon, theme.GOLD, 22, off=theme.MUTED))
            b.setIconSize(QSize(22, 22))
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            b.setCheckable(True)
            b.setFixedSize(80, 60)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            self.nav_group.addButton(b, i)
            if text == "Settings":
                nav_box.addStretch()
            nav_box.addWidget(b)
            self.stack.addWidget(widget)
        self.nav_group.button(0).setChecked(True)
        self.nav_group.idClicked.connect(self.stack.setCurrentIndex)
        body.addWidget(nav)
        body.addWidget(self.stack, 1)

        self.toast = QFrame(root)
        self.toast.setObjectName("toast")
        line = QHBoxLayout(self.toast)
        line.setContentsMargins(16, 8, 8, 8)
        self.toast_text = label("")
        line.addWidget(self.toast_text)
        self.toast_undo = button("Undo", self.undo)
        line.addWidget(self.toast_undo)
        self.toast.hide()
        self.toast_timer = QTimer(self, singleShot=True, timeout=self.toast.hide)

    def _build_triggers(self):
        out = QWidget()
        out.setObjectName("page")
        line = QHBoxLayout(out)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(0)
        side = QFrame()
        side.setObjectName("side")
        side.setFixedWidth(340)
        box = QVBoxLayout(side)
        box.setContentsMargins(16, 16, 10, 12)
        box.setSpacing(10)
        add = button("New trigger", icon="plus", name="gold")
        menu = QMenu(add)
        for icon, text, make in self._starters():
            menu.addAction(theme.icon(icon, theme.GOLD), text, lambda m=make: self.add_trigger(m()))
        add.setMenu(menu)
        add.setStyleSheet("QPushButton::menu-indicator { image: none; width: 0; }")
        box.addWidget(add)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget()
        holder.setObjectName("clear")
        self.card_box = QVBoxLayout(holder)
        self.card_box.setContentsMargins(0, 0, 6, 0)
        self.card_box.setSpacing(8)
        scroll.setWidget(holder)
        box.addWidget(scroll, 1)
        line.addWidget(side)

        self.edit_stack = QStackedWidget()
        edit_scroll = QScrollArea()
        edit_scroll.setWidgetResizable(True)
        edit_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.editor = Editor(self)
        self.editor.changed.connect(self._trigger_edited)
        edit_scroll.setWidget(self.editor)
        starters = self._starters()
        self.edit_stack.addWidget(edit_scroll)
        self.edit_stack.addWidget(Empty(
            "star", "What should happen for you?",
            "A trigger waits for something, like a picture on screen or a timer. Then it does your steps.",
            *[button(text, lambda m=make: self.add_trigger(m()), icon)
              for icon, text, make in starters[:4]]))
        line.addWidget(self.edit_stack, 1)
        return out

    def _starters(self):
        c, a, t = model.condition, model.action, model.trigger
        return [
            ("image", "Click a picture when it shows up",
             lambda: t("Click picture", [c("image")], [a("click")])),
            ("palette", "Click a color when it shows up",
             lambda: t("Click color", [c("color")], [a("click")])),
            ("clock", "Press a key every so often",
             lambda: t("Press key", [c("timer")], [a("key")], cooldown=0)),
            ("pixel", "Press a key when a pixel changes color",
             lambda: t("Watch pixel", [c("pixel", **{"not": True})], [a("key")])),
            ("plus", "Start from scratch", lambda: t()),
        ]

    # ------------------------------------------------------------ profiles

    def _load_profile(self):
        self.settings["last_profile"] = self.prof["id"]
        self.undo_copy = None
        self.toast.hide()
        self.profile_box.clear()
        for p in self.profiles:
            self.profile_box.addItem(p["name"], p["id"])
        self.profile_box.setCurrentIndex(self.profiles.index(self.prof))
        self._show_game()
        self.selected = None
        self.refresh_cards()
        self.select(self.prof["triggers"][0] if self.prof["triggers"] else None)
        self.macro_page.refresh()

    def _pick_profile(self, index):
        self.switch_profile(self.profiles[index])

    def switch_profile(self, prof):
        self.engine.stop()
        self.save()
        self.prof = prof
        self._load_profile()
        self.settings_changed()

    def _profile_menu(self):
        menu = QMenu(self)
        menu.addAction(theme.icon("plus"), "New profile", self.new_profile)
        menu.addAction(theme.icon("text"), "Rename", self.rename_profile)
        menu.addAction(theme.icon("copy"), "Duplicate", self.copy_profile)
        menu.addSeparator()
        menu.addAction(theme.icon("down"), "Import (also opens old detectors)", self.import_profile)
        menu.addAction(theme.icon("up"), "Export", self.export_profile)
        menu.addSeparator()
        menu.addAction(theme.icon("trash", theme.RED), "Delete", self.delete_profile)
        menu.exec(self.profile_menu_btn.mapToGlobal(self.profile_menu_btn.rect().bottomLeft()))

    def _ask_name(self, title, value=""):
        name, ok = QInputDialog.getText(self, title, "Name", text=value)
        return name.strip()[:60] if ok else ""

    def _add_profile(self, prof):
        self.profiles.append(prof)
        model.save_profile(prof)
        self.switch_profile(prof)

    def new_profile(self):
        name = self._ask_name("New profile")
        if name:
            self._add_profile(model.profile(name))

    def rename_profile(self):
        name = self._ask_name("Rename profile", self.prof["name"])
        if name:
            self.prof["name"] = name
            self.profile_box.setItemText(self.profile_box.currentIndex(), name)
            self.edited()

    def copy_profile(self):
        prof = model.fresh_ids(self.prof)
        prof["name"] += " copy"
        self._add_profile(prof)

    def import_profile(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import", "", "Profiles (*.stellar *.json)")
        if not path:
            return
        try:
            self._add_profile(model.import_file(path))
        except Exception as error:
            QMessageBox.warning(self, "Import", f"That file couldn't be opened.\n\n{error}")

    def export_profile(self):
        safe = "".join(ch for ch in self.prof["name"] if ch.isalnum() or ch in " -_").strip() or "profile"
        path, _ = QFileDialog.getSaveFileName(self, "Export", f"{safe}.stellar", "Stellar profile (*.stellar)")
        if path:
            try:
                model.export_profile(self.prof, path)
                self.say(f"Exported to {os.path.basename(path)}")
            except OSError as error:
                QMessageBox.warning(self, "Export", f"The file couldn't be saved.\n\n{error}")

    def delete_profile(self):
        box = QMessageBox(QMessageBox.Icon.Question, "Delete profile",
                          f"Delete \"{self.prof['name']}\" and its {len(self.prof['triggers'])} triggers? "
                          "This can't be undone.", parent=self)
        yes = box.addButton("Delete", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Keep it", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is yes:
            self.engine.stop()
            self.save_timer.stop()
            model.delete_profile(self.prof)
            self.profiles.remove(self.prof)
            if not self.profiles:
                self.profiles.append(model.profile())
            self.prof = self.profiles[0]
            self._load_profile()
            self.settings_changed()

    # ------------------------------------------------------------ the game

    def _show_game(self):
        w = self.prof["window"]
        text = (w["exe"] or w["title"]) if w else "Any window"
        self.game_btn.setText(" " + text if len(text) < 24 else f" {text[:22]}...")
        self.game_btn.setToolTip("The game this profile is for")

    def _game_menu(self):
        menu = QMenu(self)
        menu.addAction(theme.icon("window"), "Pick my game", self._choose_game)
        if self.prof["window"]:
            pause = menu.addAction("Pause when I leave the game")
            pause.setCheckable(True)
            pause.setChecked(self.prof["only_focused"])
            pause.toggled.connect(lambda v: (self.prof.update(only_focused=v), self.edited()))
            menu.addAction("Use the whole screen instead", lambda: self.set_game(None))
        menu.exec(self.game_btn.mapToGlobal(self.game_btn.rect().bottomLeft()))

    def _choose_game(self):
        picked = choose_window(self, self.win.list_windows())
        if picked:
            self.set_game(picked)

    def set_game(self, window):
        """Keep saved spots in the same place on screen when the game changes."""
        old = self._origin()
        self.prof["window"] = {"exe": window["exe"], "title": window["title"]} if window else None
        new = self._origin()
        self.prof["size"] = None
        if old and new:
            model.shift_positions(self.prof, old[0] - new[0], old[1] - new[1])
        elif any(t["conditions"] for t in self.prof["triggers"]):
            self._on_log("warn", "The game isn't open, so saved spots couldn't be moved to match. "
                                 "Check them before you start.")
        self._show_game()
        if self.selected:
            self.editor.rebuild()
        self.edited()

    def _origin(self):
        rect = self._game_rect()
        if rect:
            return rect[:2]
        return None if self.prof["window"] else (0, 0)

    def _game_rect(self):
        if not self.prof["window"]:
            return None
        hwnd = self.win.find_window(self.prof["window"])
        return self.win.client_rect(hwnd) if hwnd and self.win.window_ok(hwnd) else None

    # ------------------------------------------------------------ triggers

    def refresh_cards(self):
        clear_layout(self.card_box)
        self.cards = {}
        for t in self.prof["triggers"]:
            card = TriggerCard(t, self)
            card.select(t is self.selected)
            self.cards[t["id"]] = card
            self.card_box.addWidget(card)
        self.card_box.addStretch()

    def select(self, t):
        self.selected = t
        for card in self.cards.values():
            card.select(card.t is t)
        self.edit_stack.setCurrentIndex(0 if t else 1)
        if t and self.editor.trigger is not t:
            self.editor.open_id = None
            self.editor.show_trigger(t)

    def add_trigger(self, t):
        names = {x["name"] for x in self.prof["triggers"]}
        base, n = t["name"], 2
        while t["name"] in names:
            t["name"], n = f"{base} {n}", n + 1
        for a in t["actions"]:
            if a["type"] == "click" and not t["conditions"]:
                a["where"] = "point"
        self.prof["triggers"].append(t)
        self.nav_group.button(0).click()
        self.refresh_cards()
        self.select(t)
        first = next((c for c in t["conditions"]), None)
        if first:
            self.editor.open_id = first["id"]
            self.editor.rebuild()
        self.edited()

    def copy_trigger(self, t):
        new = copy.deepcopy(t)
        new["id"] = model.new_id()
        for item in new["conditions"] + new["actions"]:
            item["id"] = model.new_id()
        new["name"] += " copy"
        items = self.prof["triggers"]
        items.insert(items.index(t) + 1, new)
        self.refresh_cards()
        self.select(new)
        self.edited()

    def move_trigger(self, t, by):
        items = self.prof["triggers"]
        i = items.index(t)
        items.insert(i + by, items.pop(i))
        self.refresh_cards()
        self.edited()

    def delete_trigger(self, t):
        self.remember(f"\"{t['name']}\" deleted")
        items = self.prof["triggers"]
        i = items.index(t)
        items.remove(t)
        if self.selected is t:
            self.selected = None
            self.refresh_cards()
            self.select(items[min(i, len(items) - 1)] if items else None)
        else:
            self.refresh_cards()
        self.edited()

    def _trigger_edited(self):
        for card in self.cards.values():
            card.refresh()
        self.edited()

    def edited(self):
        """Something in the profile changed: save it soon."""
        self.save_timer.start()
        if self.engine.running:
            self.say("Saved. Stop and start again to use the change.")

    def save(self):
        self.save_timer.stop()
        try:
            model.save_profile(self.prof)
        except OSError as error:
            self._on_log("error", f"Your profile couldn't be saved: {error}")

    # ------------------------------------------------------------ undo and messages

    def remember(self, text):
        self.undo_copy = copy.deepcopy(self.prof)
        self.say(text, undo=True)

    def undo(self):
        if not self.undo_copy:
            return
        index = self.profiles.index(self.prof)
        keep = self.selected["id"] if self.selected else None
        self.prof = self.profiles[index] = self.undo_copy
        page = self.stack.currentIndex()
        self._load_profile()
        self.stack.setCurrentIndex(page)
        self.select(next((t for t in self.prof["triggers"] if t["id"] == keep), self.selected))
        self.edited()

    def say(self, text, undo=False):
        self.toast_text.setText(text)
        self.toast_undo.setVisible(undo)
        self.toast.adjustSize()
        self._place_toast()
        self.toast.show()
        self.toast.raise_()
        self.toast_timer.start(8000 if undo else 3500)

    def _place_toast(self):
        root = self.centralWidget()
        self.toast.move((root.width() - self.toast.width()) // 2, root.height() - self.toast.height() - 20)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_toast()

    # ------------------------------------------------------------ picking on screen

    def pick(self, mode, use, relative=True):
        if self.picker:
            return
        if self.engine.running:
            self.engine.stop()
        hwnd = self.win.find_window(self.prof["window"]) if self.prof["window"] else None
        if self.prof["window"] and not hwnd and relative and mode != "color":
            self.say("Open your game first, so the spot can be saved relative to it.")
            return
        self.pause_hotkeys(True)
        self.picker = Picker(mode, [self, self.mini], self.win, hwnd)

        def done(result):
            self.picker = None
            self.pause_hotkeys(False)
            if result:
                if "point" in result:
                    result["screen"] = list(result["point"])
                if relative:
                    rect = self._game_rect()
                    ox, oy = rect[:2] if rect else (0, 0)
                    if rect:
                        self.prof["size"] = [rect[2], rect[3]]
                    for key in ("point", "region"):
                        if key in result:
                            result[key][0] -= ox
                            result[key][1] -= oy
            use(result)
        self.picker.done.connect(done)

    def save_picture(self, bgr):
        name = f"{model.new_id()}.png"
        screen.save_image(model.data_dir() / "images" / name, bgr)
        return name

    def test_condition(self, c, show):
        wrong = model.problems({**model.trigger(), "conditions": [c], "actions": [model.action("stop")]}, self.prof)
        if wrong:
            show(c["not"], "First, " + " and ".join(wrong) + ".")
            return
        if self.engine.running:
            self.say("Stop first, then test.")
            return
        hwnd = self.win.find_window(self.prof["window"]) if self.prof["window"] else None
        if self.prof["window"] and not hwnd:
            self.say("Your game isn't open.")
            return
        if hwnd:
            self.win.bring_to_front(hwnd)
        self.hide()

        def work():
            try:
                rect = self.win.client_rect(hwnd) if hwnd else None
                ok, _, words = self.engine.test_condition(self.prof, c, rect)
                self.bridge.tested.emit((ok, words))
            except Exception as error:
                self.bridge.tested.emit((c["not"], f"It hit a problem: {error}"))

        def done(result):
            self.test_done = None
            self.show()
            self.raise_()
            self.activateWindow()
            show(*result)
        self.test_done = done
        QTimer.singleShot(400, lambda: threading.Thread(target=work, daemon=True).start())

    # ------------------------------------------------------------ running

    def toggle_run(self):
        self.engine.stop() if self.engine.running else self.run()

    def run(self, prof=None, only=None):
        if self.recorder or self.picker:
            return
        prof = prof or self.prof
        for card in self.cards.values():
            card.show_fired(0)
        if self.engine.start(prof, only):
            if prof["window"]:
                hwnd = self.win.find_window(prof["window"])
                if hwnd:
                    self.win.bring_to_front(hwnd)
        else:
            self.say("Nothing to run yet. The Log page says why.")

    def try_trigger(self, t):
        if self.engine.running:
            self.say("Stop first, then try the steps.")
            return
        self._try(self.prof, t["id"])

    def try_macro(self, m):
        t = model.trigger(m["name"], [], [model.action("macro", macro=m["id"])])
        self._try({**self.prof, "triggers": [t]}, t["id"])

    def _try(self, prof, trigger_id):
        """Get out of the way, run the steps once, come back."""
        if self.engine.running:
            return
        if not prof["window"]:
            self.showMinimized()
        self.after_run = lambda: (self.showNormal(), self.activateWindow())
        QTimer.singleShot(450, lambda: self._try_now(prof, trigger_id))

    def _try_now(self, prof, trigger_id):
        self.run(prof, trigger_id)
        if not self.engine.running and self.after_run:
            back, self.after_run = self.after_run, None
            back()

    def _on_state(self, state, detail):
        running = state != "off"
        self.sky.set_mode(state)
        color = {"running": theme.GREEN, "waiting": theme.GOLD}.get(state, theme.GOLD)
        self.logo.set_color(color)
        self.mini.logo.set_color(color)
        words = {"off": "Ready", "starting": "Starting...", "running": "Running", "waiting": detail}[state]
        self.status.setText(words)
        self.mini.text.setText(f"{self.prof['name']}: {words}" if state != "waiting" else words)
        hotkey = self.settings["hotkey_run"].upper()
        self.start.setText(f" STOP  {hotkey}" if running else f" START  {hotkey}")
        self.start.setObjectName("stop" if running else "start")
        self.start.setIcon(theme.icon("stop" if running else "play", "#2a0505" if running else "#04210f"))
        self.start.style().unpolish(self.start)
        self.start.style().polish(self.start)
        self.mini.start.setText(f"Stop {hotkey}" if running else f"Start {hotkey}")
        was, self._was_running = getattr(self, "_was_running", False), running
        if was != running and self.settings["sounds"] and not self.after_run:
            threading.Thread(target=self.win.play_sound, args=("ding" if running else "alert",), daemon=True).start()
        if was and not running and self.after_run:
            back, self.after_run = self.after_run, None
            back()

    def _on_fired(self, trigger_id, count):
        if trigger_id in self.cards:
            self.cards[trigger_id].show_fired(count)

    def _on_log(self, level, text):
        self.log_page.add(level, text)
        if level in ("warn", "error") and self.isVisible():
            self.say(text)

    # ------------------------------------------------------------ recording

    def toggle_record(self):
        if self.recorder:
            recorder, self.recorder = self.recorder, None
            events = recorder.stop()
            # Clicking the Stop button isn't part of the recording.
            while events and events[-1]["type"] in ("move", "up", "down") and self._over_window(events[-1]):
                events.pop()
            if any(e["type"] != "move" for e in events):
                origin = self._origin() or (0, 0)
                first = events[0]["t"]
                for e in events:
                    e["t"] = round(e["t"] - first, 4)
                    if "x" in e:
                        e["x"] -= origin[0]
                        e["y"] -= origin[1]
                n = len(self.prof["macros"]) + 1
                self.prof["macros"].append({"id": model.new_id(), "name": f"Recording {n}", "events": events})
                self.edited()
                self.say("Recording saved.")
            else:
                self.say("Nothing was pressed, so nothing was saved.")
            if self.selected:
                self.editor.rebuild()
        else:
            self.engine.stop()
            self.clicker.stop()
            ignore = []
            for name in ("hotkey_record", "hotkey_stop", "hotkey_run", "hotkey_clicker"):
                ignore += self.win.parse_keys(self.settings[name])[-1:]
            self.recorder = self.win.Recorder(ignore)
            try:
                self.recorder.start()
            except OSError as error:
                self.recorder = None
                self.say(str(error))
        self.macro_page.refresh()

    def _over_window(self, e):
        hwnd_rect = self.win.client_rect(int(self.winId()))
        return bool(hwnd_rect) and hwnd_rect[0] <= e["x"] < hwnd_rect[0] + hwnd_rect[2] \
            and hwnd_rect[1] <= e["y"] < hwnd_rect[1] + hwnd_rect[3] and self.isActiveWindow()

    def macro_steps(self, m):
        self.add_trigger(model.macro_to_trigger(m))

    def delete_macro(self, m):
        self.remember(f"\"{m['name']}\" deleted")
        self.prof["macros"].remove(m)
        self.macro_page.refresh()
        self._trigger_edited()
        if self.selected:
            self.editor.rebuild()

    # ------------------------------------------------------------ settings and hotkeys

    def settings_changed(self):
        if hasattr(self, "settings_timer"):
            self.settings_timer.start()
            self.apply_settings()

    def apply_settings(self):
        s = self.settings
        self.engine.corner_stop = s["corner_stop"]
        # Stopping happens right here, on the hotkey thread, so it works even
        # if the window is busy.
        self.hotkeys.set({
            "stop": (s["hotkey_stop"], self._panic, None),
            "run": (s["hotkey_run"], self._run_hotkey, None),
            "record": (s["hotkey_record"], lambda: self.bridge.hotkey.emit("record"), None),
            "clicker": (s["hotkey_clicker"], self._clicker_down, self._clicker_up),
        }, self._would_stop)
        on_top = bool(self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        if on_top != s["on_top"]:
            visible = self.isVisible()
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, s["on_top"])
            if visible:
                self.show()
        if hasattr(self, "macro_page"):
            self.macro_page.refresh()
            self._refresh_start_text()

    def _refresh_start_text(self):
        verb = "STOP" if self.engine.running else "START"
        self.start.setText(f" {verb}  {self.settings['hotkey_run'].upper()}")
        self.mini.start.setText(f"{verb.title()} {self.settings['hotkey_run'].upper()}")

    def pause_hotkeys(self, on):
        self.hotkeys.paused = on

    def _would_stop(self, name):
        return {"stop": True, "run": self.engine.running, "clicker": self.clicker.running,
                "record": self.recorder is not None}[name]

    def _panic(self):
        self.clicker.stop()
        self.engine.stop("Stopped with the stop hotkey.")
        self.bridge.hotkey.emit("stop")

    def _run_hotkey(self):
        if self.engine.running:
            self.engine.stop()
        else:
            self.bridge.hotkey.emit("run")

    def _clicker_down(self):
        if self.settings["clicker"]["mode"] == "hold":
            self.clicker.start(self.settings["clicker"])
        else:
            self.clicker.toggle(self.settings["clicker"])

    def _clicker_up(self):
        if self.settings["clicker"]["mode"] == "hold":
            self.clicker.stop()

    def _on_hotkey(self, name):
        if name == "run" and not self.engine.running:
            self.run()
        elif name == "record" or (name == "stop" and self.recorder):
            self.toggle_record()

    # ------------------------------------------------------------ window

    def go_mini(self):
        self.mini.adjustSize()
        area = self.screen().availableGeometry()
        self.mini.move(area.right() - self.mini.width() - 24, area.top() + 24)
        self.mini.show()
        self.hide()

    def leave_mini(self):
        self.mini.hide()
        self.showNormal()
        self.activateWindow()

    def open_folder(self):
        os.startfile(model.data_dir() / "profiles")

    def restart_as_admin(self):
        self.save()
        model.save_settings(self.settings)
        self.lock.unlock()
        if self.win.restart_as_admin():
            QApplication.quit()
        else:
            self.lock.tryLock(0)

    def closeEvent(self, event):
        self.clicker.stop()
        self.engine.stop()
        if self.recorder:
            self.recorder.stop()
        self.save()
        model.save_settings(self.settings)
        event.accept()
        QApplication.quit()


def dark_title_bar(window):
    if sys.platform == "win32":
        import ctypes
        on = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(int(window.winId()), 20, ctypes.byref(on), 4)


def main():
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("DevyLG.StellarGames")
    app = QApplication(sys.argv)
    app.setApplicationName("Stellar Games")
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    theme.load_fonts()
    app.setStyleSheet(theme.STYLE)
    app.setWindowIcon(theme.app_icon())
    lock = QLockFile(str(model.data_dir() / "app.lock"))
    if not lock.tryLock(1500):
        QMessageBox.information(None, "Stellar Games", "Stellar Games is already open.")
        return 0
    window = MainWindow()
    window.lock = lock
    dark_title_bar(window)
    window.show()
    window.start.setFocus()
    return app.exec()
