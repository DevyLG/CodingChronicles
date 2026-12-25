"""The right side of the Triggers page: one trigger's WHEN and DO lists."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (QColorDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMenu, QVBoxLayout, QWidget)

from .. import model
from . import theme
from .widgets import Combo, FloatSpin, KeyButton, Segments, Spin, Toggle, button, clear_layout, label, tiny


class Form(QWidget):
    """Builds the settings of one condition or action from its field table."""

    changed = Signal()

    def __init__(self, item, fields, app):
        super().__init__()
        self.setObjectName("clear")
        self.item, self.fields, self.app = item, fields, app
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 4, 0, 0)
        self.grid.setHorizontalSpacing(18)
        self.grid.setVerticalSpacing(9)
        self.grid.setColumnMinimumWidth(0, 170)
        self.grid.setColumnStretch(1, 1)
        self.rows = {}
        for i, f in enumerate(fields):
            title = label(f["label"], "muted")
            holder = QWidget()
            holder.setObjectName("clear")
            box = QHBoxLayout(holder)
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(8)
            self.grid.addWidget(title, i, 0)
            self.grid.addWidget(holder, i, 1)
            self.rows[f["key"]] = (title, holder, box, f)
            self._fill(f, box)
        self._visibility()

    def _visibility(self):
        for title, holder, _, f in self.rows.values():
            shown = f.get("show", lambda _: True)(self.item)
            title.setVisible(shown)
            holder.setVisible(shown)

    def _set(self, key, value, refill=()):
        self.item[key] = value
        for k in refill:
            _, _, box, f = self.rows[k]
            clear_layout(box)
            self._fill(f, box)
        self._visibility()
        self.changed.emit()

    def _fill(self, f, box):
        getattr(self, "_" + f["kind"])(f, box, self.item.get(f["key"]))

    # one method for each kind of field

    def _int(self, f, box, value):
        box.addWidget(Spin(value, f["lo"], f["hi"], lambda v: self._set(f["key"], v)))
        box.addStretch()

    def _float(self, f, box, value):
        box.addWidget(FloatSpin(value, f["lo"], f["hi"], lambda v: self._set(f["key"], round(v, 3))))
        box.addStretch()

    def _bool(self, f, box, value):
        box.addWidget(Toggle(bool(value), lambda v: self._set(f["key"], v), f["label"]))
        box.addStretch()

    def _text(self, f, box, value):
        edit = QLineEdit(value)
        edit.setAccessibleName(f["label"])
        edit.textEdited.connect(lambda v: self._set(f["key"], v))
        box.addWidget(edit)

    def _time(self, f, box, value):
        edit = QLineEdit(value)
        edit.setFixedWidth(130)
        edit.textEdited.connect(lambda v: self._set(f["key"], v))
        box.addWidget(edit)
        box.addStretch()

    def _choice(self, f, box, value):
        if len(f["options"]) <= 3 and sum(len(t) for _, t in f["options"]) < 60:
            box.addWidget(Segments(f["options"], value, lambda v: self._set(f["key"], v)))
        else:
            box.addWidget(Combo(f["options"], value, lambda v: self._set(f["key"], v), 220))
            box.addStretch()

    def _pair(self, f, box, value):
        for i in (0, 1):
            spin = Spin(value[i], -9999, 9999, lambda v, i=i: self._set_part(f["key"], i, v))
            spin.setFixedWidth(90)
            box.addWidget(spin)
        box.addStretch()

    def _set_part(self, key, i, v):
        self.item[key][i] = v
        self.changed.emit()

    def _keys(self, f, box, value):
        b = KeyButton(value)
        b.changed.connect(lambda v: self._set(f["key"], v))
        b.listening.connect(self.app.pause_hotkeys)
        box.addWidget(b)
        box.addStretch()

    def _trigger(self, f, box, value):
        self._reference(f, box, value, self.app.prof["triggers"], "trigger")

    def _macro(self, f, box, value):
        self._reference(f, box, value, self.app.prof["macros"], "recording")

    def _reference(self, f, box, value, items, what):
        options = [(i["id"], i["name"]) for i in items]
        if value not in [o[0] for o in options]:
            options.insert(0, ("", f"Pick a {what}" if options else f"No {what}s yet"))
        box.addWidget(Combo(options, value, lambda v: self._set(f["key"], v), 220))
        box.addStretch()

    def _pick(self, mode, use):
        def done(result):
            if result:
                use(result)
        self.app.pick(mode, done)

    def _point(self, f, box, value):
        box.addWidget(button("Pick on screen", lambda: self._pick(
            "point", lambda r: self._set(f["key"], r["point"], [f["key"]])), "target"))
        if value:
            for i in (0, 1):
                spin = Spin(value[i], -32000, 32000, lambda v, i=i: self._set_part(f["key"], i, v))
                spin.setFixedWidth(80)
                box.addWidget(spin)
        box.addStretch()

    def _pixel(self, f, box, value):
        def use(r):
            self.item["color"] = r["color"]
            self._set("point", r["point"], ["point", "color"])
        box.addWidget(button("Pick pixel and color", lambda: self._pick("pixel", use), "target"))
        if value:
            for i in (0, 1):
                spin = Spin(value[i], -32000, 32000, lambda v, i=i: self._set_part("point", i, v))
                spin.setFixedWidth(80)
                box.addWidget(spin)
        box.addStretch()

    def _color(self, f, box, value):
        swatch = button("", self._choose_color, tip="Choose a color")
        swatch.setAccessibleName(f"Color {value}")
        swatch.setFixedSize(44, 34)
        swatch.setStyleSheet(f"background: {value}; border: 1px solid #59617a;")
        box.addWidget(swatch)
        box.addWidget(label(value, "mono"))
        if self.item["type"] == "color":
            box.addWidget(button("Pick from screen", lambda: self._pick(
                "color", lambda r: self._set("color", r["color"], ["color"])), "target"))
        box.addStretch()

    def _choose_color(self):
        picked = QColorDialog.getColor(QColor(self.item["color"]), self, "Choose a color")
        if picked.isValid():
            self._set("color", picked.name(), ["color"])

    def _region(self, f, box, value):
        text = f"{value[2]} x {value[3]} area" if value else f["optional"]
        box.addWidget(button("Pick an area", lambda: self._pick(
            "region", lambda r: self._set(f["key"], r["region"], [f["key"]])), "expand"))
        box.addWidget(label(text, "" if value else "muted"))
        if value:
            box.addWidget(tiny("trash", f"Use the {f['optional'].lower()}",
                               lambda: self._set(f["key"], None, [f["key"]])))
        box.addStretch()

    def _image(self, f, box, value):
        if value:
            preview = QLabel()
            pm = QPixmap(str(model.data_dir() / "images" / value))
            if pm.isNull():
                preview.setText("The picture file is missing")
            else:
                if pm.width() > 200 or pm.height() > 70:
                    pm = pm.scaled(200, 70, Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
                preview.setPixmap(pm)
                preview.setStyleSheet(f"border: 1px solid {theme.LINE}; padding: 3px;")
            box.addWidget(preview)

        def use(r):
            name = self.app.save_picture(r["image"])
            # Things rarely move far, and a small area is checked much faster.
            x, y, w, h = r["region"]
            self.item["region"] = [x - 60, y - 60, w + 120, h + 120]
            self._set("image", name, ["image", "region"])
        box.addWidget(button("Capture again" if value else "Capture from screen",
                             lambda: self._pick("image", use), "image", "" if value else "gold"))
        box.addStretch()


class Row(QFrame):
    """One condition or action. Click it to open its settings."""

    changed = Signal()

    def __init__(self, item, table, editor, items):
        super().__init__()
        self.setObjectName("row")
        self.item, self.table, self.editor, self.items = item, table, editor, items
        self.is_condition = table is model.CONDITIONS
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 8, 8, 8)
        box.setSpacing(6)
        self.head = QWidget()
        self.head.setObjectName("clear")
        self.head.setCursor(Qt.CursorShape.PointingHandCursor)
        top = QHBoxLayout(self.head)
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(4)
        self.toggle_btn = tiny("gear", "Open or close settings", self.toggle)
        picture = QLabel()
        picture.setPixmap(theme.pixmap(table[item["type"]]["icon"],
                                       theme.BLUE if self.is_condition else theme.GOLD, 20))
        picture.setFixedWidth(28)
        self.sentence = label("", wrap=True)
        top.addWidget(picture)
        top.addWidget(self.sentence, 1)
        i = items.index(item)
        if item["type"] in model.SCREEN_CONDITIONS:
            top.addWidget(tiny("target", "Test this now", self._test, theme.BLUE))
        if i:
            top.addWidget(tiny("arrow_up", "Move up", lambda: editor.move_item(items, item, -1)))
        if i < len(items) - 1:
            top.addWidget(tiny("arrow_down", "Move down", lambda: editor.move_item(items, item, 1)))
        top.addWidget(tiny("copy", "Duplicate", lambda: editor.copy_item(items, item)))
        top.addWidget(tiny("trash", "Delete", lambda: editor.delete_item(items, item)))
        if table[item["type"]]["fields"] or self.is_condition:
            top.insertWidget(2, self.toggle_btn)
        else:
            self.toggle_btn.hide()
        box.addWidget(self.head)
        self.result = label("", "muted", True)
        self.result.hide()
        box.addWidget(self.result)
        self.body = None
        self.box = box
        self.refresh()
        if item["id"] == editor.open_id:
            self.set_open(True)

    def refresh(self):
        words = model.describe_condition if self.is_condition else model.describe_action
        text = words(self.item, self.editor.app.prof)
        self.sentence.setText(text[:1].upper() + text[1:])

    def mousePressEvent(self, event):
        if self.head.geometry().contains(event.position().toPoint()):
            self.toggle()

    def toggle(self):
        self.set_open(self.body is None)

    def set_open(self, on):
        if on and self.body is None:
            self.editor.close_others(self)
            self.editor.open_id = self.item["id"]
            self.body = QWidget()
            self.body.setObjectName("clear")
            inner = QVBoxLayout(self.body)
            inner.setContentsMargins(28, 2, 8, 8)
            form = Form(self.item, self.table[self.item["type"]]["fields"], self.editor.app)
            form.changed.connect(self._edited)
            inner.addWidget(form)
            if self.is_condition:
                line = QHBoxLayout()
                line.setSpacing(18)
                text = label("Flip it", "muted")
                text.setFixedWidth(170)
                line.addWidget(text)
                line.addWidget(Toggle(self.item["not"], self._set_not, "Only when this is NOT true"))
                line.addWidget(label("Only when this is NOT true", "muted"), 1)
                inner.addLayout(line)
            self.box.addWidget(self.body)
        elif not on and self.body is not None:
            self.body.hide()
            self.body.deleteLater()
            self.body = None
            if self.editor.open_id == self.item["id"]:
                self.editor.open_id = None
        self.setProperty("open", on)
        self.style().unpolish(self)
        self.style().polish(self)

    def _set_not(self, value):
        self.item["not"] = value
        self._edited()

    def _edited(self):
        self.result.hide()
        self.refresh()
        self.changed.emit()

    def _test(self):
        def show(ok, words):
            matched = ok != self.item["not"]
            self.result.setText(("Yes, this would fire. " if matched else "No, this wouldn't fire. ") + words)
            self.result.setStyleSheet(f"color: {theme.GREEN if matched else theme.RED}; padding-left: 28px;")
            self.result.show()
        self.editor.app.test_condition(self.item, show)


class Editor(QWidget):
    changed = Signal()
    deleted = Signal(str)

    def __init__(self, app):
        super().__init__()
        self.setObjectName("clear")
        self.app = app
        self.trigger = None
        self.open_id = None
        self.rows = []
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(26, 20, 26, 26)
        self.box.setSpacing(10)

    def show_trigger(self, t):
        self.trigger = t
        self.rebuild()

    def rebuild(self):
        t = self.trigger
        clear_layout(self.box)
        self.rows = []
        if not t:
            return
        top = QHBoxLayout()
        name = QLineEdit(t["name"])
        name.setObjectName("title")
        name.setAccessibleName("Trigger name")
        name.setMaxLength(60)
        name.textEdited.connect(self._rename)
        top.addWidget(name, 1)
        self.try_btn = button("Try steps", lambda: self.app.try_trigger(t), "play",
                              tip="Runs the steps once, without waiting for the condition")
        top.addWidget(self.try_btn)
        self.box.addLayout(top)
        self.warning = label("", "warn", True)
        self.box.addWidget(self.warning)

        self._section("WHEN", t["conditions"], model.CONDITIONS, "Add a condition")
        if len(t["conditions"]) > 1:
            self.box.insertWidget(self.match_at, Segments(
                [("all", "All of these are true"), ("any", "Any of these is true")],
                t["match"], lambda v: self._set("match", v)))
        self.box.addSpacing(14)
        self._section("DO THIS, TOP TO BOTTOM", t["actions"], model.ACTIONS, "Add a step")
        self.box.addSpacing(14)

        self.box.addWidget(label("EXTRAS", "h2"))
        extras = QGridLayout()
        extras.setHorizontalSpacing(18)
        extras.setVerticalSpacing(9)
        extras.setColumnMinimumWidth(0, 170)
        extras.setColumnStretch(2, 1)
        extras.addWidget(label("Rest after firing", "muted"), 0, 0)
        extras.addWidget(Spin(t["cooldown"], 0, 86400000, lambda v: self._set("cooldown", v), " ms"), 0, 1)
        extras.addWidget(label("Group", "muted"), 1, 0)
        lane = QLineEdit(t["lane"])
        lane.setFixedWidth(130)
        lane.setMaxLength(30)
        lane.textEdited.connect(lambda v: self._set("lane", v))
        extras.addWidget(lane, 1, 1)
        extras.addWidget(label("Triggers in the same group take turns. Different groups run at the same time.",
                               "muted", True), 1, 2)
        self.box.addLayout(extras)
        self.box.addStretch()
        self._warn()

    def _section(self, title, items, table, add_text):
        self.box.addWidget(label(title, "h2"))
        self.match_at = self.box.count()
        for item in items:
            row = Row(item, table, self, items)
            row.changed.connect(self._changed)
            self.rows.append(row)
            self.box.addWidget(row)
        add = button(add_text, icon="plus")
        menu = QMenu(add)
        for kind, spec in table.items():
            menu.addAction(theme.icon(spec["icon"], theme.BLUE if table is model.CONDITIONS else theme.GOLD),
                           spec["name"], lambda k=kind: self.add_item(items, table, k))
        add.setMenu(menu)
        add.setStyleSheet("QPushButton::menu-indicator { image: none; width: 0; }")
        line = QHBoxLayout()
        line.addWidget(add)
        line.addStretch()
        self.box.addLayout(line)

    def close_others(self, keep):
        for row in self.rows:
            if row is not keep:
                row.set_open(False)

    def _rename(self, name):
        self.trigger["name"] = name
        self._changed()

    def _set(self, key, value):
        self.trigger[key] = value
        self._changed()

    def _changed(self):
        self._warn()
        self.changed.emit()

    def _warn(self):
        wrong = model.problems(self.trigger, self.app.prof)
        self.warning.setText("Not ready yet: " + ", and ".join(wrong) + "." if wrong else "")
        self.warning.setVisible(bool(wrong))

    def add_item(self, items, table, kind):
        item = model.make(table, kind, **({"not": False} if table is model.CONDITIONS else {}))
        looks = any(c["type"] in model.SCREEN_CONDITIONS for c in self.trigger["conditions"])
        if kind == "click" and not looks:
            item["where"] = "point"
        items.append(item)
        self.open_id = item["id"]
        self.rebuild()
        self.changed.emit()

    def move_item(self, items, item, by):
        i = items.index(item)
        items.insert(i + by, items.pop(i))
        self.rebuild()
        self.changed.emit()

    def copy_item(self, items, item):
        items.insert(items.index(item) + 1, {**model.copy.deepcopy(item), "id": model.new_id()})
        self.rebuild()
        self.changed.emit()

    def delete_item(self, items, item):
        self.app.remember("Step deleted" if items is self.trigger["actions"] else "Condition deleted")
        items.remove(item)
        self.rebuild()
        self.changed.emit()
