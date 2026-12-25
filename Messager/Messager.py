"""Messager: lock messages with a key you share with friends, in your terminal."""
import argparse
import json
import os
import random
import sys
from pathlib import Path

import clipboard
import locksmith as kr

VERSION = "2.0"
INK, PANEL, FIELD = "#0f1117", "#171a23", "#232734"
DIM, TEXT, BAD = "#8f97ab", "#e8eaf0", "#ff6b6b"
NOISE = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_="
DISCORD_LIMIT = 2000
SHOWN = 6000  # longest text drawn on screen; copying always takes all of it


# ---- plain one-line use, for scripts and quick answers ----

def build_parser():
    parser = argparse.ArgumentParser(
        prog="Messager",
        description="Lock and unlock messages with a shared key. "
                    "Run it with no options for the full app.",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("-e", "--encode", "-encode", metavar="MESSAGE", help="lock this message")
    group.add_argument("-d", "--decode", "-decode", metavar="MESSAGE", help="unlock this message")
    group.add_argument("-g", "--genkey", "-genkey", action="store_true",
                       help="make a new key (never replaces one you have)")
    parser.add_argument("-k", "--keyfile", "-keyfile", default=kr.DEFAULT,
                        help=f"key file to use (default {kr.DEFAULT})")
    parser.add_argument("--version", action="version", version=VERSION)
    return parser


def home():
    """The folder Messager is in, which is where its keys live."""
    return Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent


def one_line(args):
    color = sys.stdout.isatty() and "NO_COLOR" not in os.environ
    if color and os.name == "nt":
        os.system("")  # switches on colours in older Windows consoles
    green, red, end = ("\033[92m", "\033[91m", "\033[0m") if color else ("", "", "")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    def framed(text):
        print("=" * 25, text, "=" * 25, sep="\n")

    try:
        if args.genkey:
            kr.generate(args.keyfile)
            print(f"{green}[Success] Key successfully generated and saved to: {args.keyfile}{end}")
            return 0
        path = Path(args.keyfile)
        if not path.exists() and (home() / path).exists():
            path = home() / path
        key = kr.load(path)
        if args.encode is not None:
            framed(f"{green}{kr.lock(key, args.encode)}{end}")
            return 0
        try:
            message = kr.unlock([key], args.decode)[0]
        except kr.InvalidToken:
            framed(f"{red}Invalid Key or Message!{end}")
            return 1
        framed(f"{green}{kr.printable(message) if sys.stdout.isatty() else message}{end}")
        return 0
    except kr.KeyProblem as problem:
        print(f"{red}[Error] {problem}{end}")
        return 1


# ---- remembered between sessions: only which key you used last ----

def save_path():
    base = os.environ.get("APPDATA") or Path.home() / ".config"
    return Path(base) / "Messager" / "settings.json"


def last_key():
    try:
        return str(json.loads(save_path().read_text("utf-8"))["key"])
    except (OSError, ValueError, KeyError, TypeError):
        return kr.DEFAULT


def remember_key(name):
    try:
        save_path().parent.mkdir(parents=True, exist_ok=True)
        save_path().write_text(json.dumps({"key": name}), "utf-8")
    except OSError:
        pass  # it only means starting on private.key next time


# ---- the app ----

def build_app():
    # Imported here so the one-line mode above starts instantly.
    from rich.text import Text
    from textual import on
    from textual.app import App
    from textual.binding import Binding
    from textual.containers import Horizontal, Vertical, VerticalScroll
    from textual.scrollbar import ScrollBar, ScrollBarRender
    from textual.theme import Theme
    from textual.widgets import ContentSwitcher, Footer, Input, OptionList, Static, TextArea
    from textual.widgets.option_list import Option

    class PlainScrollBar(ScrollBarRender):
        """Older Windows console fonts lack the thin blocks the usual one ends with."""
        VERTICAL_BARS = HORIZONTAL_BARS = [" "] * 8

    ScrollBar.renderer = PlainScrollBar

    def mix(a, b, amount):
        """Blend two #rrggbb colours; amount 0 is all a, 1 is all b."""
        pairs = zip(bytes.fromhex(a[1:]), bytes.fromhex(b[1:]))
        return "#" + "".join(f"{round(x + (y - x) * amount):02x}" for x, y in pairs)

    def picture(key, scale=1):
        """The key's picture. Only plain blocks, which every Windows console font has."""
        rows = [[on for on in row for _ in range(scale)] for row in key.picture for _ in range(scale)]
        lines = []
        for top, bottom in zip(rows[::2], rows[1::2]):
            lines.append("".join(" ▀▄█"[a + 2 * b] for a, b in zip(top, bottom)))
        return Text("\n".join(lines), key.color, no_wrap=True)

    def count(number, thing):
        return f"{number:,} {thing}{'s' * (number != 1)}"

    class Tab(Static):
        def __init__(self, name, label):
            super().__init__(f" {label} ", id=f"tab-{name}")
            self.page = name

        def on_click(self):
            self.app.action_page(self.page)

    class Box(TextArea):
        """Where you type. Enter copies the result, so new lines are Ctrl+J."""

        BINDINGS = [
            Binding("ctrl+a", "select_all", show=False),
            Binding("ctrl+j", "new_line", "New line", key_display="Ctrl+J"),
            Binding("ctrl+v", "paste", "Paste", key_display="Ctrl+V"),
        ]

        def __init__(self, **kwargs):
            super().__init__(compact=True, soft_wrap=True, highlight_cursor_line=False, **kwargs)

        def action_new_line(self):
            self.insert("\n")

        async def _on_key(self, event):
            if event.key == "enter":
                event.stop()
                event.prevent_default()
                self.app.action_copy()
                return
            await super()._on_key(event)

    class Reveal(VerticalScroll, can_focus=False):
        """Text that arrives out of a field of random letters."""

        def compose(self):
            yield Static()

        def on_mount(self):
            self.text, self.color, self.hint, self.done = "", TEXT, "", 1.0
            self.field = []
            self.set_interval(1 / 20, self.tick)

        def on_resize(self):
            self.field = []
            self.draw()

        def wait(self, hint, color=DIM):
            """Nothing to show yet, so drift and say why."""
            if (self.text, self.hint, self.color) != ("", hint, color):
                self.text, self.hint, self.color, self.done = "", hint, color, 1.0
                self.draw()

        def show(self, text, color, play=True):
            self.hint = ""
            self.text, self.color = kr.printable(text[:SHOWN]), color
            if len(text) > SHOWN:
                self.text += f"\n\n...and {len(text) - SHOWN:,} more. Copying takes all of it."
            self.done = 0.0 if play else 1.0
            self.draw()

        def tick(self):
            if not self.is_mounted or not self.region:
                return
            if self.done < 1:
                self.done = min(1.0, self.done + 0.11)
                self.draw()
            elif self.hint and self.field:
                for _ in range(max(1, len(self.field) // 2)):
                    row = random.choice(self.field)
                    row[random.randrange(len(row))] = random.choice(NOISE)
                self.draw()

        def draw(self):
            body = self.query_one(Static)
            width, height = self.content_size
            if width < 4 or height < 1:
                return
            if self.hint:
                self.draw_waiting(body, width, height)
                return
            # A bright edge sweeps through, leaving the finished text behind it.
            edge = round(len(self.text) * self.done)
            out = Text(self.text[:edge], self.color)
            rest = self.text[edge:]
            scrambled = "".join(c if c.isspace() else random.choice(NOISE) for c in rest)
            out.append(scrambled[:12], TEXT)
            out.append(scrambled[12:], mix(PANEL, self.color, 0.35))
            body.update(out)

        def draw_waiting(self, body, width, height):
            if len(self.field) != height or len(self.field[0]) != width:
                self.field = [random.choices(NOISE, k=width) for _ in range(height)]
            words = self.hint
            if len(words) > width - 4:
                words = words[:width - 4]
            faint = mix(PANEL, self.app.accent, 0.16)
            middle, start = height // 2, (width - len(words) - 2) // 2
            out = Text(no_wrap=True)
            for y, row in enumerate(self.field):
                line = "".join(row)
                if y:
                    out.append("\n")
                if y == middle:
                    out.append(line[:start], faint)
                    out.append(f" {words} ", self.color)
                    out.append(line[start + len(words) + 2:], faint)
                elif abs(y - middle) == 1 and height >= 5:
                    out.append(line[:start], faint)
                    out.append(" " * (len(words) + 2))
                    out.append(line[start + len(words) + 2:], faint)
                else:
                    out.append(line, faint)
            body.update(out)

    class Card(Static):
        """The key in use. Click it to switch."""

        def on_click(self):
            self.app.action_next_key()

    class KeyList(OptionList):
        BINDINGS = [Binding("enter", "app.page('lock')", show=False)]

    class Field(Input):
        BINDINGS = [Binding("enter", "submit", "Save", key_display="Enter")]

        def __init__(self, **kwargs):
            super().__init__(compact=True, select_on_focus=False, **kwargs)

        def on_key(self, event):
            moves = {"up": self.screen.focus_previous, "down": self.screen.focus_next}
            if event.key in moves:
                moves[event.key]()
                event.stop()
                event.prevent_default()

    PAGES = (("lock", "F1 Lock"), ("unlock", "F2 Unlock"), ("keys", "F3 Keys"))

    class MessagerApp(App):
        TITLE = "Messager"
        ENABLE_COMMAND_PALETTE = False
        CSS = f"""
        Screen {{ background: {INK}; color: {TEXT}; }}
        #bar {{ height: 1; margin: 1 2 0 2; }}
        #tabs {{ width: 1fr; }}
        Tab {{ width: auto; margin-right: 1; color: {DIM}; }}
        Tab:hover {{ color: {TEXT}; }}
        #badge {{ width: auto; }}
        #middle {{ height: 1fr; margin: 1 2 0 2; }}
        ContentSwitcher {{ width: 1fr; }}
        .label {{ height: 1; background: {PANEL}; padding: 0 2; margin-top: 1; }}
        .first {{ margin-top: 0; }}
        .tall .label {{ height: 3; padding: 1 2; text-style: bold; }}
        Box, Box:focus {{ height: 2fr; border: none; padding: 0 2 1 2; background: {PANEL}; color: {TEXT}; }}
        Box .text-area--cursor {{ background: {TEXT}; color: {INK}; }}
        Box .text-area--selection {{ background: #3b4560; }}
        Box .text-area--placeholder {{ color: {DIM}; }}
        Reveal {{ height: 3fr; background: {PANEL}; padding: 0 2; scrollbar-size-vertical: 1;
                  scrollbar-color: {FIELD}; scrollbar-background: {PANEL}; }}
        Reveal Static {{ height: auto; }}
        .status {{ height: 2; background: {PANEL}; padding: 0 2 1 2; color: {DIM}; }}
        .tall .status {{ height: 3; padding: 1 2; }}
        Card {{ width: 28; height: 100%; background: {PANEL}; padding: 1 2; margin-left: 1; }}
        Card:hover {{ background: #1b1f2a; }}
        KeyList, KeyList:focus {{ height: 1fr; background-tint: transparent; border: none; background: {PANEL}; padding: 0 2; }}
        KeyList > .option-list--option-highlighted,
        KeyList:focus > .option-list--option-highlighted {{ background: {FIELD}; color: {TEXT}; text-style: none; }}
        #broken {{ height: auto; background: {PANEL}; padding: 0 2; color: {BAD}; }}
        #form {{ height: auto; background: {PANEL}; padding: 1 2; margin-top: 1; display: none; }}
        #form.open {{ display: block; }}
        #form Static {{ height: 1; }}
        #form #form-hint {{ height: auto; margin-top: 1; color: {DIM}; }}
        Field, Field:focus {{ height: 1; border: none; padding: 0 1; background: {FIELD}; color: {TEXT}; }}
        Field:focus {{ background: #30374a; }}
        Footer {{ background: {INK}; }}
        FooterKey {{ background: {INK}; color: {DIM}; }}
        FooterKey .footer-key--key {{ background: {INK}; color: {TEXT}; }}
        Toast {{ background: {FIELD}; border: none; padding: 1 2; }}
        """
        BINDINGS = [
            Binding("f1", "page('lock')", show=False, priority=True),
            Binding("f2", "page('unlock')", show=False, priority=True),
            Binding("f3", "page('keys')", show=False, priority=True),
            Binding("enter", "copy", "Copy", key_display="Enter"),
            Binding("escape", "clear", "Clear", key_display="Esc", priority=True),
            Binding("f4", "next_key", "Switch key", key_display="F4", priority=True),
            Binding("c", "copy_key", "Copy this key", key_display="C"),
            Binding("a", "form('add')", "Add a friend's key", key_display="A"),
            Binding("n", "form('new')", "Make a new key", key_display="N"),
            Binding("escape", "close_form", "Cancel", key_display="Esc", priority=True),
            Binding("ctrl+q", "quit", "Quit", key_display="Ctrl+Q", priority=True),
        ]

        def __init__(self, folder=None, wanted=None):
            super().__init__()
            self.folder = Path(folder or home())
            self.keys, self.broken = kr.load_all(self.folder)
            self.key = None
            name = wanted or last_key()
            if wanted:
                path = Path(wanted) if Path(wanted).exists() else self.folder / wanted
                extra = kr.load(path)
                if extra.text not in [key.text for key in self.keys]:
                    self.keys.append(extra)
                self.key = next(key for key in self.keys if key.text == extra.text)
            elif self.keys:
                self.key = next((key for key in self.keys if key.name == name), self.keys[0])
            self.locked = ""   # what Enter copies on the Lock page
            self.opened = ""   # and on the Unlock page
            self.form = None

        @property
        def accent(self):
            return self.key.color if self.key else DIM

        def compose(self):
            with Horizontal(id="bar"):
                with Horizontal(id="tabs"):
                    for name, label in PAGES:
                        yield Tab(name, label)
                yield Static(id="badge")
            with Horizontal(id="middle"):
                with ContentSwitcher(initial="lock"):
                    with Vertical(id="lock"):
                        yield Static("Your message", classes="label first")
                        yield Box(id="message")
                        yield Static("Locked", classes="label", id="locked-label")
                        yield Reveal(id="locked")
                        yield Static(id="locked-status", classes="status")
                    with Vertical(id="unlock"):
                        yield Static("Locked message", classes="label first")
                        yield Box(id="token")
                        yield Static("What it says", classes="label")
                        yield Reveal(id="opened")
                        yield Static(id="opened-status", classes="status")
                    with Vertical(id="keys"):
                        yield Static("Your keys", classes="label first")
                        yield KeyList(id="list")
                        yield Static(id="broken")
                        with Vertical(id="form"):
                            yield Static(id="form-title")
                            yield Static("Name")
                            yield Field(id="name", max_length=40)
                            yield Static("Key", id="secret-label")
                            yield Field(id="secret", max_length=200)
                            yield Static(id="form-hint")
                yield Card(id="card")
            yield Footer(show_command_palette=False, compact=True)

        def on_mount(self):
            self.register_theme(Theme(name="messager", primary=TEXT, background=INK,
                                      surface=PANEL, foreground=TEXT, dark=True))
            self.theme = "messager"
            self.fill_list()
            self.query_one("#message").focus()
            self.lock_now()
            self.unlock_now()
            self.redraw()
            if not self.keys:
                self.action_page("keys")

        # -- the clipboard, which the text boxes use too --

        def copy_to_clipboard(self, text):
            self._clipboard = text
            if not clipboard.copy(text):
                super().copy_to_clipboard(text)

        @property
        def clipboard(self):
            text = clipboard.paste()
            return self._clipboard if text is None else text

        # -- moving around --

        @property
        def page(self):
            return self.query_one(ContentSwitcher).current

        def action_page(self, name):
            if self.form:
                self.action_close_form()
            self.query_one(ContentSwitcher).current = name
            self.query_one({"lock": "#message", "unlock": "#token", "keys": "#list"}[name]).focus()
            self.redraw()

        def check_action(self, action, parameters):
            if not self.is_mounted or not self.query(ContentSwitcher):
                return True
            writing = self.page != "keys"
            if action in ("copy", "clear"):
                return writing
            if action == "next_key":
                return not self.form and len(self.keys) > 1
            if action == "form":
                return not writing and not self.form
            if action == "copy_key":
                return not writing and not self.form and bool(self.key)
            if action == "close_form":
                return bool(self.form)
            return True

        def on_resize(self, event):
            self.query_one("#card").display = event.size.width >= 80
            self.query_one("#middle").set_class(event.size.height >= 28, "tall")
            self.call_after_refresh(self.redraw)

        # -- locking and unlocking --

        @on(TextArea.Changed, "#message")
        def lock_now(self):
            message, view = self.query_one("#message").text, self.query_one("#locked")
            status = self.query_one("#locked-status")
            self.locked = ""
            if not self.key:
                view.wait("Make or add a key first: press F3")
                status.update("")
            elif not message:
                view.wait("Type a message above")
                status.update("")
            else:
                self.locked = kr.lock(self.key, message)
                view.show(self.locked, self.accent)
                note = Text(count(len(self.locked), "character"), no_wrap=True, overflow="ellipsis")
                if len(self.locked) > DISCORD_LIMIT:
                    note.append(f". Too long for one Discord message ({DISCORD_LIMIT:,}).", BAD)
                else:
                    note.append(". Press Enter to copy it, then send it anywhere.")
                status.update(note)

        @on(TextArea.Changed, "#token")
        def unlock_now(self):
            token, view = self.query_one("#token").text, self.query_one("#opened")
            status = self.query_one("#opened-status")
            self.opened = ""
            status.update("")
            if not token.strip():
                view.wait("Paste a locked message above")
                return
            if not self.keys:
                view.wait("Add the key it was locked with: press F3")
                return
            # The chosen key first, then the others, so nobody has to guess.
            order = [self.key] + [key for key in self.keys if key is not self.key]
            try:
                self.opened, key, when = kr.unlock(order, token)
            except kr.InvalidToken:
                if kr.looks_locked(token):
                    view.wait("None of your keys open this", BAD)
                    status.update("Check you copied all of it, or ask your friend for the key they used.")
                else:
                    view.wait("That isn't a locked message", BAD)
                    status.update("Locked messages start with gAAAA.")
                return
            view.show(self.opened or "(an empty message)", TEXT)
            note = Text("Opened with ", no_wrap=True, overflow="ellipsis")
            note.append(key.name, key.color)
            clock = when.strftime("%I:%M %p").lstrip("0")
            note.append(f". Locked {when:%b} {when.day}, {when.year} at {clock}.")
            status.update(note)

        def action_copy(self):
            text = self.locked if self.page == "lock" else self.opened
            if text:
                self.copy_to_clipboard(text)
                self.notify("Copied. Paste it to your friend." if self.page == "lock" else "Copied.")

        def action_clear(self):
            box = self.query_one("#message" if self.page == "lock" else "#token")
            box.clear()  # Ctrl+Z brings it back
            box.focus()

        # -- keys --

        def use_key(self, key):
            if key is self.key:
                return
            self.key = key
            if key.path.parent == self.folder:
                remember_key(key.name)
            self.lock_now()
            self.unlock_now()
            self.redraw()

        def fill_list(self):
            """List the keys, leaving the one in use highlighted."""
            view = self.query_one("#list")
            rows = []
            for key in self.keys:
                row = Text("██  ", key.color)
                row.append(key.name, TEXT)
                rows.append(Option(row))
            with self.prevent(OptionList.OptionHighlighted):
                view.clear_options()
                view.add_options(rows)
                if self.key:
                    view.highlighted = self.keys.index(self.key)
            broken = self.query_one("#broken")
            broken.display = bool(self.broken)
            broken.update(Text(f"Not a working key: {', '.join(self.broken)}"))

        @on(OptionList.OptionHighlighted)
        def picked(self, event):
            if event.option_index < len(self.keys):
                self.use_key(self.keys[event.option_index])

        def action_next_key(self):
            if len(self.keys) > 1 and not self.form:
                following = (self.keys.index(self.key) + 1) % len(self.keys)
                self.use_key(self.keys[following])
                with self.prevent(OptionList.OptionHighlighted):
                    self.query_one("#list").highlighted = following

        def action_copy_key(self):
            self.copy_to_clipboard(self.key.text)
            self.notify(f"Copied {self.key.name}. Anyone who has it can read your messages, "
                        "so send it privately.")

        def action_form(self, kind):
            self.form = kind
            adding = kind == "add"
            self.query_one("#form-title").update(
                Text("Add a friend's key" if adding else "Make a new key", f"bold {self.accent}"))
            names = {path.name.lower() for path in self.folder.glob("*.key")}
            self.query_one("#name").value = "" if adding or kr.DEFAULT in names else "private"
            self.query_one("#secret").value = ""
            self.query_one("#secret").display = self.query_one("#secret-label").display = adding
            self.form_hint("Paste the key they sent you with Ctrl+V." if adding else
                           "Your other keys stay as they are.")
            self.query_one("#form").add_class("open")
            self.query_one("#name").focus()
            self.refresh_bindings()

        def form_hint(self, text, color=DIM):
            self.query_one("#form-hint").update(Text(text, color))

        def action_close_form(self):
            self.form = None
            self.query_one("#form").remove_class("open")
            self.query_one("#secret").value = ""
            self.query_one("#list").focus()
            self.refresh_bindings()

        @on(Input.Submitted)
        def save_form(self):
            try:
                path = kr.path_for(self.folder, self.query_one("#name").value)
                if self.form == "add":
                    text = self.query_one("#secret").value.strip()
                    if not text:
                        self.query_one("#secret").focus()
                        return
                    fresh = kr.Key(kr.tidy(text), path)
                    twin = next((key for key in self.keys if key.text == fresh.text), None)
                    if twin:
                        raise kr.KeyProblem(f"You already have that key: {twin.name}")
                    kr.write_new(path, fresh.text)
                else:
                    fresh = kr.generate(path)
            except kr.KeyProblem as problem:
                self.form_hint(f"{problem}.", BAD)
                return
            self.keys, self.broken = kr.load_all(self.folder)
            self.key = None
            self.use_key(next(key for key in self.keys if key.text == fresh.text))
            self.fill_list()
            self.action_close_form()
            self.notify(f"Saved {fresh.name}.")

        # -- drawing --

        def redraw(self):
            if not self.is_mounted:
                return
            accent, page = self.accent, self.page
            for tab in self.query(Tab):
                here = tab.page == page
                tab.styles.background = accent if here else None
                tab.styles.color = INK if here else None
                tab.styles.text_style = "bold" if here else None
            self.query_one("#badge").update(
                Text(self.key.name if self.key else "No key yet", accent))
            self.query_one("#card").update(self.card_text())
            for view in self.query(Reveal):
                view.draw()
            self.refresh_bindings()

        def card_text(self):
            if not self.key:
                return Text("No key yet\n\nPress F3, then N to make one or A to add a friend's.", DIM)
            card = picture(self.key, 2 if self.size.height >= 20 else 1)
            card.no_wrap = False
            card.append(f"\n\n{self.key.name}\n\n", f"bold {self.key.color}")
            card.append("Friends with this key see the same picture. If theirs is different, "
                        "you can't read each other's messages.", DIM)
            return card

    return MessagerApp


def main():
    args = build_parser().parse_args()
    if args.genkey or args.encode is not None or args.decode is not None:
        sys.exit(one_line(args))
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        sys.exit('The full app needs a terminal window. For a quick answer, try: '
                 'Messager --encode "Your message"')
    if os.name == "nt":
        os.system("title Messager")
    wanted = args.keyfile if args.keyfile != kr.DEFAULT else None
    try:
        app = build_app()(wanted=wanted)
    except kr.KeyProblem as problem:
        sys.exit(f"[Error] {problem}")
    app.run()


if __name__ == "__main__":
    main()
