"""The helper: point at things in your game, name them, and use those names in scripts."""

import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox, ttk

from . import keyboard, mouse, pixel, saved, vision
from ._win import user32

BACK, PANEL, LINE = "#14171f", "#1d212c", "#323849"
TEXT, SOFT, ACCENT = "#eef0f6", "#a0a8bd", "#ffb454"
ZOOM_PIXELS, ZOOM = 17, 8
BAD_IN_NAMES = set('\\/:*?"<>|')


def _photo(picture):
    """An OpenCV picture as something tkinter can show."""
    height, width = picture.shape[:2]
    data = b"P6 %d %d 255 " % (width, height) + picture[:, :, ::-1].tobytes()
    return tk.PhotoImage(data=data, format="PPM")


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(rgb)


class Snipper:
    """Freezes the screen and lets you drag a box. Calls done(picture), or done(None)."""

    def __init__(self, root, done):
        self.done = done
        self.shot, left, top = vision._grab()
        height, width = self.shot.shape[:2]
        self.window = tk.Toplevel(root)
        self.window.overrideredirect(True)
        self.window.geometry(f"{width}x{height}{left:+d}{top:+d}")
        self.window.attributes("-topmost", True)
        self.canvas = tk.Canvas(self.window, cursor="crosshair", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.photo = _photo(self.shot // 2)  # darker, so the box stands out
        self.canvas.create_image(0, 0, image=self.photo, anchor="nw")
        hint = self.canvas.create_text(24 - left, 20 - top, anchor="nw", fill=TEXT,
                                       font=("Segoe UI", 14),
                                       text="Drag a box around the picture. Esc cancels.")
        box = self.canvas.create_rectangle(*self._grow(self.canvas.bbox(hint), 10),
                                           fill=BACK, outline=LINE)
        self.canvas.tag_lower(box, hint)
        self.start = self.bright = None
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.window.bind("<Escape>", lambda _: self._finish(None))
        self.window.update()
        self.window.focus_force()

    @staticmethod
    def _grow(box, by):
        return box[0] - by, box[1] - by, box[2] + by, box[3] + by

    def _press(self, event):
        self.start = event.x, event.y

    def _box(self, event):
        height, width = self.shot.shape[:2]
        x1, x2 = sorted((self.start[0], min(max(event.x, 0), width)))
        y1, y2 = sorted((self.start[1], min(max(event.y, 0), height)))
        return x1, y1, x2, y2

    def _drag(self, event):
        if not self.start:
            return
        x1, y1, x2, y2 = self._box(event)
        self.canvas.delete("box")
        if x2 > x1 and y2 > y1:
            self.bright = _photo(self.shot[y1:y2, x1:x2])
            self.canvas.create_image(x1, y1, image=self.bright, anchor="nw", tags="box")
        self.canvas.create_rectangle(x1 - 1, y1 - 1, x2, y2, outline=ACCENT, tags="box")

    def _release(self, event):
        if not self.start:
            return
        x1, y1, x2, y2 = self._box(event)
        if x2 - x1 < 6 or y2 - y1 < 6:  # a stray click, so let them try again
            self.start = None
            self.canvas.delete("box")
            return
        self._finish(self.shot[y1:y2, x1:x2].copy())

    def _finish(self, picture):
        self.window.destroy()
        self.done(picture)


class Helper:
    def __init__(self):
        self.root = root = tk.Tk()
        root.title("DevysAuto Helper")
        root.configure(bg=BACK)
        root.attributes("-topmost", True)
        self.scale = root.winfo_fpixels("1i") / 96
        self.keys_down = set()
        self.pending = None      # what's waiting for a name: ("spot", ...) or ("picture", ...)
        self.replacing = None    # the name we warned about
        self.deleting = None
        self.thumbs = {}
        self.snipping = False
        self._fonts_and_styles()
        self._build()
        self.refresh()
        root.update_idletasks()
        root.minsize(root.winfo_reqwidth(), root.winfo_reqheight())
        self._tick()

    def px(self, size):
        return round(size * self.scale)

    # ------------------------------------------------------------ building

    def _fonts_and_styles(self):
        self.normal = tkfont.Font(family="Segoe UI", size=10)
        self.bold = tkfont.Font(family="Segoe UI Semibold", size=10)
        self.big = tkfont.Font(family="Segoe UI Semibold", size=18)
        self.code = tkfont.Font(family="Consolas", size=10)
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("Saved.Treeview", background=PANEL, fieldbackground=PANEL,
                        foreground=TEXT, borderwidth=0, font=self.normal, rowheight=self.px(38))
        style.layout("Saved.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        style.map("Saved.Treeview", background=[("selected", "#3a4259")],
                  foreground=[("selected", TEXT)])
        style.configure("Vertical.TScrollbar", background=LINE, troughcolor=PANEL,
                        bordercolor=PANEL, arrowcolor=SOFT, lightcolor=LINE, darkcolor=LINE)

    def _label(self, parent, text="", font=None, color=TEXT, **options):
        return tk.Label(parent, text=text, font=font or self.normal, fg=color,
                        bg=parent["bg"], anchor="w", justify="left", **options)

    def _button(self, parent, text, command, main=False):
        back, front = (ACCENT, BACK) if main else (LINE, TEXT)
        return tk.Button(parent, text=text, command=command, font=self.bold, bg=back, fg=front,
                         activebackground=back, activeforeground=front, relief="flat",
                         disabledforeground="#6b7288", bd=0, padx=self.px(12), pady=self.px(5),
                         cursor="hand2", highlightthickness=1, highlightbackground=back,
                         highlightcolor=TEXT)

    def _build(self):
        gap = self.px(14)
        body = tk.Frame(self.root, bg=BACK)
        body.pack(fill="both", expand=True, padx=gap, pady=gap)

        live = tk.Frame(body, bg=BACK)
        live.pack(fill="x")
        size = ZOOM_PIXELS * self.px(ZOOM)
        self.zoom = tk.Canvas(live, width=size, height=size, bg=PANEL, highlightthickness=1,
                              highlightbackground=LINE)
        self.zoom.pack(side="left")
        facts = tk.Frame(live, bg=BACK)
        facts.pack(side="left", fill="both", expand=True, padx=(gap, 0))
        self._label(facts, "Under your mouse", color=SOFT).pack(fill="x")
        self.where = self._label(facts, "0, 0", self.big)
        self.where.pack(fill="x")
        color = tk.Frame(facts, bg=BACK)
        color.pack(fill="x", pady=(self.px(4), 0))
        self.swatch = tk.Frame(color, width=self.px(20), height=self.px(20), bg=BACK,
                               highlightthickness=1, highlightbackground=LINE)
        self.swatch.pack(side="left")
        self.color = self._label(color)
        self.color.pack(side="left", padx=(self.px(8), 0))

        # Swaps between how to save things and naming what was just saved.
        self.step = tk.Frame(body, bg=BACK)
        self.step.pack(fill="x", pady=gap)
        self.intro = tk.Frame(self.step, bg=BACK)
        for key, words in (("F8", "Save the spot under your mouse"),
                           ("F9", "Snip a picture off the screen")):
            row = tk.Frame(self.intro, bg=BACK)
            row.pack(fill="x", pady=self.px(2))
            tk.Label(row, text=key, font=self.bold, bg=LINE, fg=TEXT, width=4,
                     pady=self.px(3)).pack(side="left")
            self._label(row, words).pack(side="left", padx=(self.px(10), 0))
        self.naming = tk.Frame(self.step, bg=BACK)
        self.naming_title = self._label(self.naming, font=self.bold)
        self.naming_title.pack(fill="x", pady=(0, self.px(6)))
        row = tk.Frame(self.naming, bg=BACK)
        row.pack(fill="x")
        self.name = tk.Entry(row, font=self.normal, bg=PANEL, fg=TEXT, insertbackground=TEXT,
                             relief="flat", highlightthickness=1, highlightbackground=LINE,
                             highlightcolor=ACCENT)
        self.name.pack(side="left", fill="both", expand=True, ipadx=self.px(4))
        self.save_button = self._button(row, "Save", self.save, main=True)
        self.save_button.pack(side="left", padx=self.px(6))
        self._button(row, "Cancel", self.cancel).pack(side="left")
        self.name.bind("<Return>", lambda _: self.save())
        self.name.bind("<Escape>", lambda _: self.cancel())
        self.intro.pack(fill="x")

        self._label(body, "Saved", self.bold).pack(fill="x", pady=(0, self.px(6)))
        # Packed from the bottom up, so the list is what shrinks when space is tight.
        self.message = self._label(body, color=SOFT, wraplength=self.px(400), height=2)
        self.message.pack(side="bottom", fill="x", pady=(self.px(8), 0))
        actions = tk.Frame(body, bg=BACK)
        actions.pack(side="bottom", fill="x", pady=(self.px(10), 0))
        self.actions = [
            self._button(actions, "Copy click", self.copy_click, main=True),
            self._button(actions, "Copy if", self.copy_if),
            self._button(actions, "Test", self.test),
            self._button(actions, "Delete", self.delete)]
        for button in self.actions[:3]:
            button.pack(side="left", padx=(0, self.px(6)))
        self.actions[3].pack(side="right")
        box = tk.Frame(body, bg=PANEL)
        box.pack(fill="both", expand=True)
        self.list = ttk.Treeview(box, columns=("kind",), show="tree", height=6,
                                 style="Saved.Treeview", selectmode="browse")
        self.list.column("#0", width=self.px(270))
        self.list.column("kind", width=self.px(130), stretch=False)
        bar = ttk.Scrollbar(box, command=self.list.yview)

        def scrolled(first, last):
            bar.set(first, last)
            if float(first) <= 0 and float(last) >= 1:
                bar.pack_forget()
            else:
                bar.pack(side="right", fill="y", before=self.list)

        self.list.configure(yscrollcommand=scrolled)
        self.list.pack(side="left", fill="both", expand=True)
        self.list.bind("<<TreeviewSelect>>", lambda _: self._selected())

    # ------------------------------------------------------------ the live part

    def _tick(self):
        if not self.snipping:
            for key, action in (("f8", self.grab_spot), ("f9", self.snip)):
                down = keyboard.is_pressed(key)
                if down and key not in self.keys_down:
                    self.root.after_idle(action)
                (self.keys_down.add if down else self.keys_down.discard)(key)
            self._show_mouse()
        self.root.after(40, self._tick)

    def _show_mouse(self):
        x, y = mouse.get_position()
        half = ZOOM_PIXELS // 2
        area = vision._grab((x - half, y - half, ZOOM_PIXELS, ZOOM_PIXELS))[0]
        self.under = x, y, tuple(int(part) for part in area[half, half][::-1])
        cell = self.px(ZOOM)
        self.zoom_photo = _photo(area).zoom(cell)
        self.zoom.delete("all")
        self.zoom.create_image(1, 1, image=self.zoom_photo, anchor="nw")
        self.zoom.create_rectangle(half * cell, half * cell, (half + 1) * cell + 1,
                                   (half + 1) * cell + 1, outline=ACCENT, width=2)
        self.where["text"] = f"{x}, {y}"
        code = _hex(self.under[2])
        self.swatch["bg"] = code
        self.color["text"] = f"{pixel.color_name(self.under[2])}  {code}"

    # ------------------------------------------------------------ saving

    def grab_spot(self):
        x, y, color = self.under
        self._ask_name(("spot", x, y, _hex(color)), f"Name the spot at {x}, {y}")

    def snip(self):
        self.snipping = True
        self.root.withdraw()
        self.root.after(250, lambda: Snipper(self.root, self._snipped))  # let us disappear first

    def _snipped(self, picture):
        self.snipping = False
        self.root.deiconify()
        if picture is None:
            return
        if vision.is_plain(picture):
            self.say("That was all one color, so it would match almost anywhere. "
                     "Snip a part with some detail, or save it as a spot.")
            return
        height, width = picture.shape[:2]
        self._ask_name(("picture", picture), f"Name the {width} x {height} picture")

    def _ask_name(self, pending, title):
        self.pending, self.replacing = pending, None
        self.naming_title["text"] = title
        self.save_button["text"] = "Save"
        self.name.delete(0, "end")
        self.intro.pack_forget()
        self.naming.pack(fill="x")
        self.say("")
        self._focus_name()
        self.root.after(150, self._focus_name)  # again, for when we've only just reappeared

    def _focus_name(self):
        self.root.lift()
        self.root.focus_force()
        self.name.focus_set()

    def cancel(self):
        self.pending = None
        self.naming.pack_forget()
        self.intro.pack(fill="x")
        self.say("")

    def save(self):
        name = " ".join(self.name.get().lower().split())
        if not name:
            return self.say("Type a name first.")
        if BAD_IN_NAMES & set(name) or name.endswith("."):
            return self.say("Names can't use \\ / : * ? \" < > | or end with a dot.")
        if name.endswith(saved.PICTURE_TYPES):
            return self.say("Leave off the ending. Just the name is enough.")
        spots, pictures = saved.spots(), saved.pictures()
        if (name in spots or name in pictures) and self.replacing != name:
            self.replacing = name
            self.save_button["text"] = "Replace"
            return self.say(f"You already have \"{name}\". Press Replace to save over it.")
        kind, *details = self.pending
        if kind == "spot":
            saved.save_spot(name, *details)
        else:
            vision.write_picture(saved.picture_folder() / f"{name}.png", details[0])
            if name in spots:
                saved.delete_spot(name)
        old = pictures.get(name)
        if old and (kind == "spot" or old.suffix.lower() != ".png"):
            old.unlink()
        self.cancel()
        self.refresh(name)
        self.say(f"Saved. In your script: auto.click(\"{name}\")")

    # ------------------------------------------------------------ the list

    def refresh(self, select=None):
        self.list.delete(*self.list.get_children())
        self.thumbs.clear()
        for name, spot in saved.spots().items():
            self._add_row(name, self._swatch(spot.color), f"{spot.x}, {spot.y}")
        for name, file in saved.pictures().items():
            if self.list.exists(name):
                continue
            try:
                self._add_row(name, self._thumbnail(vision.read_picture(file)), "picture")
            except ValueError:
                self._add_row(name, self._swatch(None), "can't open")
        if select and self.list.exists(select):
            self.list.selection_set(select)
            self.list.see(select)
        self._selected()
        if not self.list.get_children():
            self.say("Nothing saved yet. Point at something in your game and press F8.")

    def _add_row(self, name, thumb, kind):
        self.thumbs[name] = thumb  # tkinter drops pictures nobody holds on to
        self.list.insert("", "end", name, text=f"  {name}", image=thumb, values=(kind,))

    def _swatch(self, color):
        width, height = self.px(44), self.px(28)
        photo = tk.PhotoImage(width=width, height=height)
        inset = (width - height) // 2
        photo.put(color or LINE, to=(inset, 0, inset + height, height))
        return photo

    def _thumbnail(self, picture):
        cv2, _, numpy = vision._packages()
        width, height = self.px(44), self.px(28)
        scale = min(width / picture.shape[1], height / picture.shape[0], 1)
        small = cv2.resize(picture, (max(1, int(picture.shape[1] * scale)),
                                     max(1, int(picture.shape[0] * scale))),
                           interpolation=cv2.INTER_AREA)
        cell = numpy.full((height, width, 3), [int(PANEL[i:i + 2], 16) for i in (5, 3, 1)],
                          numpy.uint8)
        top, left = (height - small.shape[0]) // 2, (width - small.shape[1]) // 2
        cell[top:top + small.shape[0], left:left + small.shape[1]] = small
        return _photo(cell)

    def _selected(self):
        self.deleting = None
        self.actions[3]["text"] = "Delete"
        for button in self.actions:
            button["state"] = "normal" if self.list.selection() else "disabled"

    def _copy(self, code):
        self.root.clipboard_clear()
        self.root.clipboard_append(code)
        self.say("Copied:  " + code.replace("\n    ", "  "))

    def copy_click(self):
        self._copy(f"auto.click(\"{self.list.selection()[0]}\")")

    def copy_if(self):
        name = self.list.selection()[0]
        self._copy(f"if auto.see(\"{name}\"):\n    auto.click(\"{name}\")")

    def test(self):
        name = self.list.selection()[0]
        try:
            thing = saved.find(name)
            # Step aside, in case we're covering it.
            self.root.withdraw()
            self.root.update()
            self.root.after(250)
            if isinstance(thing, saved.Spot):
                now = pixel.get_pixel(thing.x, thing.y)
                same = thing.color is None or pixel._same(now, pixel._parse(thing.color), 20)
                place, words = thing, ("It's the color you saved." if same or now is None else
                                       f"It's {_hex(now)} now, and you saved {thing.color}.")
            else:
                place = vision.find_picture(thing)
                words = "Found it."
        except (ValueError, OSError) as error:
            return self.say(str(error))
        finally:
            self.root.deiconify()
        if place is None:
            return self.say(f"\"{name}\" isn't on screen right now.")
        user32.SetCursorPos(place.x, place.y)
        self.say(f"{words} Your mouse is on it now.")

    def delete(self):
        name = self.list.selection()[0]
        if self.deleting != name:
            self.deleting = name
            self.actions[3]["text"] = "Really delete?"
            return
        if name in saved.spots():
            saved.delete_spot(name)
        else:
            saved.pictures()[name].unlink()
        self.refresh()
        if self.list.get_children():
            self.say(f"Deleted \"{name}\".")

    def say(self, words):
        self.message["text"] = words


def open_helper():
    try:
        vision._packages()
        window = Helper()
    except (ImportError, ValueError) as error:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("DevysAuto Helper", str(error))
        root.destroy()
        return
    window.root.mainloop()


def snip_once():
    """Just the snipping part. Gives back the picture, or None if it was cancelled."""
    result = []
    root = tk.Tk()
    root.withdraw()

    def done(picture):
        result.append(picture)
        root.quit()

    root.after(100, lambda: Snipper(root, done))
    root.mainloop()
    root.destroy()
    return result[0] if result else None
