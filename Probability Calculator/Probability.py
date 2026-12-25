"""Probability Calculator: how many runs a drop should take, in your terminal."""
import argparse
import json
import os
import random
import sys
import time
from pathlib import Path

import dropmath as dm

VERSION = "2.0"
INK, PANEL, FIELD = "#0f1117", "#171a23", "#232734"
LINE, DIM, TEXT, BAD = "#343a4b", "#8f97ab", "#e8eaf0", "#ff6b6b"
# The whole app takes the colour of the drop you are chasing.
RARITY_COLOR = {
    "Common": "#c3c9d6",
    "Uncommon": "#5fd38a",
    "Rare": "#58a6ff",
    "Epic": "#bd84ff",
    "Legendary": "#ffa63d",
    "Mythic": "#ff5f7e",
}
MILESTONES = (0.50, 0.75, 0.90, 0.95, 0.99)
PLAYERS = 10_000


# ---- plain one-line use, for scripts and quick answers ----

def _argument(parse):
    def convert(text):
        try:
            return parse(text)
        except ValueError as error:
            raise argparse.ArgumentTypeError(str(error)) from None
    return convert


def build_parser():
    parser = argparse.ArgumentParser(
        prog="Probability",
        description="How many runs a drop should take. Run it with no options for the full app.",
    )
    parser.add_argument("-d", "--drop", type=_argument(dm.parse_drop),
                        help="drop chance per run: 5, 0.5 or 1/200 (default 5)")
    parser.add_argument("-s", "--success", type=_argument(dm.parse_target),
                        help="how sure you want to be, in %% (default 90)")
    parser.add_argument("-c", "--copies", type=_argument(dm.parse_copies),
                        help="how many drops you want (default 1)")
    parser.add_argument("-t", "--time", type=_argument(dm.parse_time),
                        help="time per run: 5 (minutes), 1:30, 1:02:03 or 90s")
    parser.add_argument("--version", action="version", version=VERSION)
    return parser


def print_answer(args):
    drop = 0.05 if args.drop is None else args.drop
    target = 0.90 if args.success is None else args.success
    runs = dm.runs_needed(drop, target, args.copies or 1)
    color = sys.stdout.isatty() and "NO_COLOR" not in os.environ
    if color and os.name == "nt":
        os.system("")  # switches on colours in older Windows consoles
    green, cyan, end = ("\033[92m", "\033[96m", "\033[0m") if color else ("", "", "")
    print(f"{green}Number of runs needed: {runs:,}{end}")
    if args.time:
        print(f"{cyan}Total time needed: {dm.clock(runs * args.time)}{end}")


# ---- saved between sessions ----

def save_path():
    base = os.environ.get("APPDATA") or Path.home() / ".config"
    return Path(base) / "ProbabilityCalculator" / "save.json"


class Tracker:
    """Real runs: how long each took and whether it dropped."""

    def __init__(self):
        self.before = 0
        self.runs = []  # [seconds or None, got it?]
        self.banked = 0.0
        self.since = None

    @property
    def total(self):
        return self.before + len(self.runs)

    @property
    def drops(self):
        return sum(got for _, got in self.runs)

    @property
    def average(self):
        times = [seconds for seconds, _ in self.runs if seconds is not None]
        return sum(times) / len(times) if times else None

    @property
    def running(self):
        return self.since is not None

    @property
    def elapsed(self):
        return self.banked + (time.monotonic() - self.since if self.running else 0)

    def start(self):
        self.since = time.monotonic()

    def pause(self):
        self.banked = self.elapsed
        self.since = None

    def finish(self, got):
        self.runs.append([self.elapsed, got])
        self.banked = 0.0
        self.start()


def load_save():
    """Returns (typed fields, tracker). A missing or broken file means a fresh start."""
    tracker, fields = Tracker(), {}
    try:
        data = json.loads(save_path().read_text("utf-8"))
        fields = {k: str(v) for k, v in data["fields"].items()}
        before = max(0, int(data["before"]))
        runs = [[None if s is None else float(s), bool(got)] for s, got in data["runs"]]
        tracker.before, tracker.runs = before, runs
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return fields, tracker


def write_save(fields, tracker):
    path = save_path()
    data = {"fields": fields, "before": tracker.before, "runs": tracker.runs}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fresh = path.with_suffix(".tmp")
        fresh.write_text(json.dumps(data), "utf-8")
        fresh.replace(path)
        return True
    except OSError:
        return False


def luck_line(tracker, drop):
    """One honest sentence about how the farm is going."""
    runs, drops = tracker.total, tracker.drops
    if not runs:
        return "Press Space when you start your first run."
    if not drops:
        by_now = dm.chance_after(runs, drop)
        dry = 1 - by_now
        if by_now < 0.5:
            return "No drop yet, and that's normal. Most players wouldn't have one either."
        if by_now < 0.9:
            return f"A bit unlucky: {dm.percent(by_now)} of players would have one by now."
        if dry < 1e-6:
            return ("Fewer than one player in a million goes this dry. "
                    "Check that it can really drop here.")
        return f"Very dry: only 1 in {round(1 / dry):,} players go {runs:,} runs without one."
    usual = runs * drop
    have = f"{drops} from {runs:,} runs, and {usual:,.1f} is average"
    if dm.chance_after(runs, drop, drops) < 0.1:
        return f"Really lucky: {have}."
    if dm.chance_after(runs, drop, drops + 1) > 0.9:
        return f"Unlucky so far: {have}."
    return f"About what you'd expect: {have}."


# ---- the app ----

def build_app():
    # Imported here so the one-line mode above starts instantly.
    from rich.color import Color as RichColor
    from rich.style import Style
    from rich.text import Text
    from textual import on
    from textual.app import App
    from textual.binding import Binding
    from textual.containers import Horizontal, Vertical
    from textual.theme import Theme
    from textual.widget import Widget
    from textual.widgets import ContentSwitcher, Footer, Input, Static

    def mix(a, b, amount):
        """Blend two #rrggbb colours; amount 0 is all a, 1 is all b."""
        pairs = zip(bytes.fromhex(a[1:]), bytes.fromhex(b[1:]))
        return "#" + "".join(f"{round(x + (y - x) * amount):02x}" for x, y in pairs)

    # Only blocks, plain lines and letters are used on screen, because the
    # fonts in older Windows consoles are missing the fancier shapes.
    GLYPHS = {
        "0": "###|# #|# #|# #|###", "1": " # |## | # | # |###",
        "2": "###|  #|###|#  |###", "3": "###|  #|###|  #|###",
        "4": "# #|# #|###|  #|  #", "5": "###|#  |###|  #|###",
        "6": "###|#  |###|# #|###", "7": "###|  #|  #|  #|  #",
        "8": "###|# #|###|# #|###", "9": "###|# #|###|  #|###",
        ",": " | | |#|#", " ": " | | | | ",
        "h": "#  |#  |###|# #|# #", "m": "     |     |#####|# # #|# # #",
        "s": " ###|#   | ## |   #|### ", ":": " |#| |#| ", "d": "  #|  #|###|# #|###",
        "y": "   |# #|###|  #|## ", "-": "   |   |###|   |   ",
    }

    def big(text, color):
        rows = [" ".join(GLYPHS[c].split("|")[r] for c in text) for r in range(5)]
        rows.append(" " * len(rows[0]))
        lines = []
        for top, bottom in zip(rows[::2], rows[1::2]):
            lines.append("".join(
                " ▀▄█"[(a == "#") + 2 * (b == "#")] for a, b in zip(top, bottom)))
        return Text("\n".join(lines), style=color, no_wrap=True)

    def paint(pixels, width, height):
        """Turn a grid of colours, two pixels per letter cell, into text rows."""
        styles, rows = {}, []
        for y in range(height):
            row = Text(no_wrap=True)
            for x in range(width):
                pair = pixels[2 * y][x], pixels[2 * y + 1][x]
                if pair not in styles:
                    styles[pair] = Style(color=RichColor.parse(pair[0]),
                                         bgcolor=RichColor.parse(pair[1]))
                row.append(" " if pair[0] == pair[1] else "▀", styles[pair])
            rows.append(row)
        return rows

    def axis(width, marks):
        """A line of labels centred on their columns, dropping any that collide."""
        line, taken = [" "] * width, set()
        for column, label in marks:
            start = max(0, min(width - len(label), column - len(label) // 2))
            span = range(start, start + len(label))
            if start < 0 or taken & set(range(start - 2, start + len(label) + 2)):
                continue
            taken |= set(span)
            for i, letter in zip(span, label):
                line[i] = letter
        return "".join(line)

    class Tab(Static):
        def __init__(self, name, label):
            super().__init__(f" {label} ", id=f"tab-{name}")
            self.page = name

        def on_click(self):
            self.app.action_page(self.page)

    class Plot(Widget):
        GUTTER = 5

        def on_mount(self):
            self.hover = None

        def on_mouse_move(self, event):
            self.hover = event.x - self.GUTTER
            self.refresh()

        def on_leave(self):
            self.hover = None
            self.refresh()

        def size_ok(self):
            return self.size.width - self.GUTTER >= 16 and self.size.height >= 5

    class Curve(Plot):
        """Chance of having the drop, run by run."""

        def render(self):
            if not self.size_ok():
                return ""
            app = self.app
            drop, target, copies = app.drop, app.target, app.copies
            runs, accent = app.runs, app.accent
            width, height = self.size.width - self.GUTTER, self.size.height - 2
            last = max(4, round(runs * 1.35))
            tall = height * 2
            at = [last * (x + 1) / width for x in range(width)]
            chances = [dm.chance_after(int(run), drop, copies) for run in at]
            goal_x = min(range(width), key=lambda x: abs(at[x] - runs))
            goal_y = round((1 - target) * (tall - 1))
            hover = self.hover if self.hover is not None and 0 <= self.hover < width else None
            pixels = [[PANEL] * width for _ in range(tall)]
            for x, chance in enumerate(chances):
                top = round((1 - chance) * (tall - 1))
                done = x <= goal_x
                fill = mix(PANEL, accent, 0.30 if done else 0.13)
                for y in range(top, tall):
                    pixels[y][x] = fill
                pixels[top][x] = accent if done else mix(PANEL, accent, 0.5)
            for x in range(0, goal_x, 2):
                pixels[goal_y][x] = mix(PANEL, TEXT, 0.55)
            for y in range(goal_y, tall):
                pixels[y][goal_x] = TEXT
            if hover is not None:
                for y in range(tall):
                    pixels[y][hover] = mix(pixels[y][hover], TEXT, 0.5)
            out = Text(no_wrap=True)
            if hover is None:
                out.append("Chance you have it by each run", TEXT)
                if width > 55:
                    out.append("   point at the chart to read it", DIM)
            else:
                run = max(1, int(at[hover]))
                out.append(f"After {run:,} run{'s' * (run != 1)}: ", TEXT)
                out.append(dm.percent(dm.chance_after(run, drop, copies)), f"bold {accent}")
            labels = {0: "100%", height // 2: "50%", height - 1: "0%"}
            for y, row in enumerate(paint(pixels, width, height)):
                out.append("\n" + labels.get(y, "").rjust(4) + " ", DIM)
                out.append_text(row)
            marks = [(goal_x, f"{runs:,}"), (0, "1"), (width - 1, f"{last:,}")]
            out.append("\n" + " " * self.GUTTER + axis(width, marks), DIM)
            return out

    class Histogram(Plot):
        """Where 10,000 made-up players got their drop."""

        def render(self):
            app = self.app
            if not self.size_ok():
                return ""
            if not app.results:
                return Text("\nPress Enter and 10,000 made-up players will farm this drop.\n"
                            "You'll see how long it takes the lucky ones and the unlucky ones.", DIM)
            width, height = self.size.width - self.GUTTER, self.size.height - 2
            last = max(width // 2, dm.runs_needed(app.drop, 0.995, app.copies))
            # Whole runs per column (or whole columns per run), so that uneven
            # rounding can't draw spikes that aren't in the data.
            step = -(-last // width)
            wide = max(1, width // last)
            count = min(width // wide, -(-last // step))
            bins, past = [0] * count, 0
            for runs in app.results:
                slot = (runs - 1) // step
                if slot < count:
                    bins[slot] += 1
                else:
                    past += 1
            tall, peak = height * 2, max(bins) or 1
            pixels = [[PANEL] * width for _ in range(tall)]
            goal = (app.runs - 1) // step
            used = count * wide
            for x in range(used):
                slot = x // wide
                bar = round(bins[slot] / peak * tall)
                if bins[slot] and not bar:
                    bar = 1
                color = app.accent if slot <= goal else mix(PANEL, app.accent, 0.4)
                for y in range(tall - bar, tall):
                    pixels[y][x] = color
            out = Text(no_wrap=True)
            slot = self.hover // wide if self.hover is not None and self.hover >= 0 else -1
            if 0 <= slot < count:
                low, high = slot * step + 1, (slot + 1) * step
                span = f"run {low:,}" if low == high else f"runs {low:,} to {high:,}"
                out.append(f"{bins[slot]:,} players finished on {span}", TEXT)
            else:
                out.append("Players finishing on each run", TEXT)
                if past and width > 60:
                    out.append(f"   {past:,} took longer than this chart shows", DIM)
            for row in paint(pixels, width, height):
                out.append("\n" + " " * self.GUTTER)
                out.append_text(row)
            marks = [(goal * wide, f"{app.runs:,}"), (0, "1"), (used - 1, f"{count * step:,}")]
            out.append("\n" + " " * self.GUTTER + axis(width, marks), DIM)
            return out

    class Field(Input):
        """A box you type in. Up and Down move between boxes."""

        def __init__(self, value, **kwargs):
            super().__init__(value, compact=True, select_on_focus=True, **kwargs)

        def on_key(self, event):
            if event.key == "ctrl+a":
                self.select_all()
                event.stop()
                event.prevent_default()
                return
            moves = {"up": self.screen.focus_previous, "down": self.screen.focus_next,
                     "enter": self.screen.focus_next}
            if self.id == "before":
                if event.key in ("enter", "escape", "space", "up", "down"):
                    self.app.set_focus(None)
                    event.stop()
                    event.prevent_default()
            elif event.key in moves:
                moves[event.key]()
                event.stop()
                event.prevent_default()

    FIELDS = (
        ("drop", "Drop chance per run", "5", dm.parse_drop),
        ("target", "How sure do you want to be?", "90", dm.parse_target),
        ("copies", "How many do you want?", "1", dm.parse_copies),
        ("time", "Time per run", "5:00", dm.parse_time),
    )
    PAGES = (("calculator", "F1 Calculator"), ("tracker", "F2 Run tracker"),
             ("simulator", "F3 Luck simulator"))

    class ProbabilityApp(App):
        TITLE = "Probability Calculator"
        ENABLE_COMMAND_PALETTE = False
        CSS = f"""
        Screen {{ background: {INK}; color: {TEXT}; }}
        #bar {{ height: 1; margin: 1 2 0 2; }}
        #tabs {{ width: 1fr; }}
        Tab {{ width: auto; margin-right: 1; color: {DIM}; }}
        Tab:hover {{ color: {TEXT}; }}
        #badge {{ width: auto; }}
        ContentSwitcher {{ height: 1fr; margin: 1 2 0 2; }}
        #calculator {{ layout: horizontal; }}
        #form {{ width: 34; background: {PANEL}; padding: 1 2; margin-right: 1; }}
        #answers {{ width: 1fr; }}
        .label {{ height: 1; }}
        .hint {{ height: 1; margin-bottom: 1; color: {DIM}; }}
        #tip {{ height: 1fr; color: {DIM}; content-align: left bottom; }}
        Field, Field:focus {{ height: 1; border: none; padding: 0 1; background: {FIELD}; color: {TEXT}; }}
        Field:focus {{ background: #30374a; }}
        #hero {{ height: 6; background: {PANEL}; padding: 1 2; margin-bottom: 1; }}
        #hero Static {{ width: 1fr; }}
        Plot {{ height: 1fr; background: {PANEL}; padding: 0 2; }}
        #milestones {{ height: 4; background: {PANEL}; padding: 0 2; }}
        #now {{ height: 6; background: {PANEL}; padding: 1 2; margin-bottom: 1; }}
        #now Static {{ width: 1fr; }}
        #story {{ height: 1fr; background: {PANEL}; padding: 1 2; }}
        #beforerow {{ height: 3; background: {PANEL}; padding: 0 2 1 2; }}
        #beforerow Static {{ width: auto; margin-right: 1; }}
        #before {{ width: 12; }}
        #crowd {{ height: 5; background: {PANEL}; padding: 1 2; margin-bottom: 1; }}
        Footer {{ background: {INK}; }}
        FooterKey {{ background: {INK}; color: {DIM}; }}
        FooterKey .footer-key--key {{ background: {INK}; color: {TEXT}; }}
        Toast {{ background: {FIELD}; border: none; padding: 1 2; }}
        """
        BINDINGS = [
            Binding("f1", "page('calculator')", "Calculator", key_display="F1", show=False),
            Binding("f2", "page('tracker')", "Tracker", key_display="F2", show=False),
            Binding("f3", "page('simulator')", "Simulator", key_display="F3", show=False),
            Binding("space", "run", "Next run", key_display="Space"),
            Binding("g", "got", "Got it", key_display="G"),
            Binding("p", "pause", "Pause", key_display="P"),
            Binding("u", "undo", "Undo", key_display="U"),
            Binding("b", "before", "Earlier", key_display="B"),
            Binding("t", "use_time", "Use time", key_display="T"),
            Binding("r", "reset", "Reset", key_display="R"),
            Binding("enter", "simulate", "Send in 10,000 players", key_display="Enter"),
            Binding("ctrl+q", "quit", "Quit", key_display="Ctrl+Q", priority=True),
        ]
        TRACKER_ACTIONS = {"run", "got", "pause", "undo", "before", "use_time", "reset"}

        def __init__(self):
            super().__init__()
            self.saved, self.tracker = load_save()
            self.values = {}
            for name, _, default, parse in FIELDS:
                text = self.saved.get(name, default)
                try:
                    self.values[name] = parse(text)
                except ValueError:
                    text = default
                    self.values[name] = parse(text)
                self.saved[name] = text
            self.runs = 0
            self.results = []
            self.sim_timer = None
            self.reset_asked = 0.0
            self.save_failed = False

        drop = property(lambda self: self.values["drop"])
        target = property(lambda self: self.values["target"])
        copies = property(lambda self: self.values["copies"])
        accent = property(lambda self: RARITY_COLOR[dm.rarity(self.drop)])

        def compose(self):
            with Horizontal(id="bar"):
                with Horizontal(id="tabs"):
                    for name, label in PAGES:
                        yield Tab(name, label)
                yield Static(id="badge")
            with ContentSwitcher(initial="calculator"):
                with Horizontal(id="calculator"):
                    with Vertical(id="form"):
                        for name, label, _, _ in FIELDS:
                            yield Static(label, classes="label")
                            yield Field(self.saved[name], id=name, max_length=16)
                            yield Static(id=f"{name}-hint", classes="hint")
                        yield Static("Up and Down move between boxes.", id="tip")
                    with Vertical(id="answers"):
                        with Horizontal(id="hero"):
                            yield Static(id="hero-runs")
                            yield Static(id="hero-time")
                        yield Curve(id="curve")
                        yield Static(id="milestones")
                with Vertical(id="tracker"):
                    with Horizontal(id="now"):
                        yield Static(id="now-time")
                        yield Static(id="now-runs")
                        yield Static(id="now-drops")
                    yield Static(id="story")
                    with Horizontal(id="beforerow"):
                        yield Static("Runs you did before tracking, with no drop:")
                        yield Field(str(self.tracker.before), id="before",
                                    max_length=7, restrict=r"[0-9]*")
                with Vertical(id="simulator"):
                    yield Static(id="crowd")
                    yield Histogram(id="histogram")
            yield Footer(show_command_palette=False, compact=True)

        def on_mount(self):
            self.register_theme(Theme(name="drops", primary=TEXT, background=INK,
                                      surface=PANEL, foreground=TEXT, dark=True))
            self.theme = "drops"
            for name, *_ in FIELDS:
                self.show_hint(name)
            self.recalculate()
            self.query_one("#drop").focus()
            self.set_interval(0.25, self.tick)

        # -- moving around --

        @property
        def page(self):
            return self.query_one(ContentSwitcher).current

        def action_page(self, name):
            self.query_one(ContentSwitcher).current = name
            if name == "calculator":
                self.query_one("#drop").focus()
            else:
                self.set_focus(None)
            self.redraw()
            self.refresh_bindings()

        def check_action(self, action, parameters):
            if action in self.TRACKER_ACTIONS:
                return self.page == "tracker"
            if action == "simulate":
                return self.page == "simulator"
            return True

        # -- calculator --

        @on(Input.Changed)
        def typed(self, event):
            name = event.input.id
            if name == "before":
                self.tracker.before = int(event.value or 0)
                self.save()
                self.redraw()
                return
            parse = next(f[3] for f in FIELDS if f[0] == name)
            try:
                value = parse(event.value)
            except ValueError as error:
                self.show_hint(name, str(error))
                return
            self.show_hint(name)
            if value != self.values[name]:
                self.values[name] = value
                self.show_hint(name)
                self.stop_simulation()
                self.recalculate()
            self.saved[name] = event.value
            self.save()

        def show_hint(self, name, problem=None):
            hint = self.query_one(f"#{name}-hint")
            if problem:
                hint.update(Text(problem, BAD))
                return
            value = self.values[name]
            hint.update(Text({
                "drop": lambda: f"{dm.percent(value)}, or {dm.one_in(value)}",
                "target": lambda: f"{dm.percent(value)} sure to have it",
                "copies": lambda: "just the one" if value == 1 else f"{value} separate drops",
                "time": lambda: f"{dm.short_time(value)} a run" if value else "try 5, 1:30 or 90s",
            }[name]()))

        def recalculate(self):
            self.runs = dm.runs_needed(self.drop, self.target, self.copies)
            self.redraw()

        def on_resize(self):
            self.call_after_refresh(self.redraw)

        # -- tracker --

        def action_run(self):
            if self.tracker.running:
                self.tracker.finish(False)
                self.save()
            else:
                self.tracker.start()
            self.redraw()

        def action_got(self):
            tracker = self.tracker
            if tracker.running or tracker.banked:
                tracker.finish(True)
                tracker.pause()
                tracker.banked = 0.0
            elif tracker.runs and not tracker.runs[-1][1]:
                tracker.runs[-1][1] = True
            else:
                self.notify("Press Space to start a run first.")
                return
            self.save()
            self.redraw()
            if tracker.drops == self.copies:
                self.notify(f"You did it in {tracker.total:,} runs. GG!")
            else:
                self.notify("Nice! Press Space to start the next run.")

        def action_pause(self):
            if self.tracker.running:
                self.tracker.pause()
            elif self.tracker.banked:
                self.tracker.start()
            self.redraw()

        def action_undo(self):
            if self.tracker.runs:
                self.tracker.runs.pop()
                self.save()
                self.redraw()

        def action_before(self):
            self.query_one("#before").focus()

        def action_use_time(self):
            average = self.tracker.average
            if average is None:
                self.notify("Finish a timed run first.")
                return
            self.query_one("#time").value = dm.clock(max(1, min(86400, round(average))))
            self.action_page("calculator")
            self.notify("Your average run time is in the calculator.")

        def action_reset(self):
            if time.monotonic() - self.reset_asked > 4:
                self.reset_asked = time.monotonic()
                self.notify("Press R again to clear every run.")
                return
            self.reset_asked = 0.0
            self.tracker = Tracker()
            self.query_one("#before").value = "0"
            self.save()
            self.redraw()

        def tick(self):
            if self.query("#now-time") and self.page == "tracker" and self.tracker.running:
                self.draw_now()

        # -- simulator --

        def stop_simulation(self):
            if self.sim_timer:
                self.sim_timer.stop()
                self.sim_timer = None
            self.results = []

        def action_simulate(self):
            self.stop_simulation()
            self.sim_timer = self.set_interval(0.05, self.send_players)

        def send_players(self):
            if not self.query("#crowd"):  # closing down
                return
            # Slow start so you can watch it build, and light work for big farms.
            batch = min(PLAYERS - len(self.results), max(10, len(self.results) // 8))
            batch = min(batch, max(10, 20_000 // self.copies))
            self.results += [dm.simulate(self.drop, self.copies) for _ in range(batch)]
            if len(self.results) >= PLAYERS:
                self.sim_timer.stop()
                self.sim_timer = None
            self.draw_simulator()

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
            badge = f"{dm.rarity(self.drop)} drop"
            if self.size.width >= 90:
                badge += f", {dm.one_in(self.drop)}"
            self.query_one("#badge").update(Text(badge, accent))
            if page == "calculator":
                self.draw_calculator()
            elif page == "tracker":
                self.draw_now()
                self.draw_story()
            else:
                self.draw_simulator()

        def stat(self, widget_id, value, caption, color):
            """A big number, or plain bold text where the big one won't fit."""
            widget = self.query_one(widget_id)
            number = big(value, color)
            room = widget.size.width - 2
            if len(number.plain.split("\n")[0]) > room:
                number = Text(f"\n{value}\n", f"bold {color}")
            caption = Text(caption, DIM, no_wrap=True, overflow="ellipsis")
            widget.update(Text("\n").join([number, caption]))

        def draw_calculator(self):
            seconds = self.values["time"]
            total = self.runs * seconds
            sure = dm.percent(self.target)
            self.stat("#hero-runs", f"{self.runs:,}",
                      f"run{'s' * (self.runs != 1)}, {sure} sure", self.accent)
            if seconds:
                self.stat("#hero-time", dm.short_time(total),
                          f"to play ({dm.clock(total)})", TEXT)
            else:
                self.stat("#hero-time", "-", "add a time per run", DIM)
            self.query_one("#curve").refresh()
            strip = self.query_one("#milestones")
            room = strip.size.width - 9
            chances = MILESTONES if room >= 50 else (0.50, 0.90, 0.99)
            column = max(9, room // len(chances))
            rows = [Text("Chance  ", DIM), Text("Runs    ", DIM), Text("Time    ", DIM)]
            for chance in chances:
                runs = dm.runs_needed(self.drop, chance, self.copies)
                took = dm.short_time(runs * seconds) if seconds else "-"
                rows[0].append(f"{chance:.0%}".ljust(column), self.accent)
                rows[1].append(f"{runs:,}".ljust(column), TEXT)
                rows[2].append(took.ljust(column), TEXT)
            strip.update(Text("\n", no_wrap=True).join(rows))

        def draw_now(self):
            tracker = self.tracker
            state = ("this run" if tracker.running else
                     "paused, P to carry on" if tracker.banked else "Space to start")
            seconds = int(tracker.elapsed)
            timer = f"{seconds // 60}:{seconds % 60:02d}" if seconds < 3600 else dm.clock(seconds)
            self.stat("#now-time", timer, state, TEXT if tracker.running else DIM)
            average = tracker.average
            self.stat("#now-runs", f"{tracker.total:,}",
                      "runs done" + (f", {dm.short_time(average)} each" if average else ""), TEXT)
            self.stat("#now-drops", str(tracker.drops),
                      f"drop{'s' * (tracker.drops != 1)}, want {self.copies}", self.accent)

        def draw_story(self):
            tracker, accent = self.tracker, self.accent
            widget = self.query_one("#story")
            width = max(20, min(60, widget.size.width - 4))
            left = self.copies - tracker.drops
            story = Text()
            if left > 0:
                chance = dm.chance_after(tracker.total, self.drop, self.copies)
                filled = round(chance * width)
                thing = "it" if self.copies == 1 else f"all {self.copies}"
                story.append(f"{dm.percent(chance)} of players would have {thing} by now\n")
                story.append("█" * filled, accent)
                story.append("█" * (width - filled) + "\n\n", FIELD)
            story.append(luck_line(tracker, self.drop) + "\n\n")
            if left > 0:
                more = dm.runs_needed(self.drop, self.target, left)
                story.append("From here: ", DIM)
                story.append(f"{more:,} more run{'s' * (more != 1)}", f"bold {accent}")
                pace = tracker.average or self.values["time"]
                if pace:
                    story.append(f", about {dm.short_time(more * pace)},")
                story.append(f" to be {dm.percent(self.target)} sure.\n")
                story.append("Each run has the same chance, so past bad luck doesn't "
                             "bring the drop closer.", DIM)
            else:
                story.append(f"Done! You got what you wanted in {tracker.total:,} runs.", f"bold {accent}")
            widget.update(story)

        def draw_simulator(self):
            crowd, results = Text(), sorted(self.results)
            if results:
                count = len(results)
                on_time = sum(runs <= self.runs for runs in results) / count
                crowd.append(f"{count:,} players", f"bold {self.accent}")
                crowd.append(f"   {dm.percent(on_time)} had it within {self.runs:,} runs "
                             f"(the maths says {dm.percent(dm.chance_after(self.runs, self.drop, self.copies))})\n\n")
                for label, value in (("Luckiest", results[0]), ("Typical", results[count // 2]),
                                     ("Unluckiest", results[-1])):
                    crowd.append(f"{label} ", DIM)
                    crowd.append(f"{value:,} run{'s' * (value != 1)}     ", TEXT)
            else:
                crowd.append("What does this drop look like for everyone else?\n\n", "bold")
                crowd.append(f"{dm.percent(self.drop)} drop chance, wanting {self.copies}. "
                             "Change it in the calculator.", DIM)
            self.query_one("#crowd").update(crowd)
            self.query_one("#histogram").refresh()

        # -- saving --

        def save(self):
            if not write_save(self.saved, self.tracker) and not self.save_failed:
                self.save_failed = True
                self.notify("Couldn't save, so this won't be here next time.")

    return ProbabilityApp


def main():
    args = build_parser().parse_args()
    if any(v is not None for v in (args.drop, args.success, args.copies, args.time)):
        print_answer(args)
        return
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        sys.exit("The full app needs a terminal window. For a quick answer, try: "
                 "Probability -d 5 -s 90 -t 5:00")
    if os.name == "nt":
        os.system("title Probability Calculator")
    build_app()().run()


if __name__ == "__main__":
    main()
