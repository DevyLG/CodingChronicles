"""What a profile is made of, and how it is saved.

Conditions and actions are plain dicts so profiles stay readable JSON. The
CONDITIONS and ACTIONS tables describe every type once: the engine reads the
values, and the editor builds its form from the fields.
"""

import base64
import copy
import json
import os
import re
import sys
import uuid
from pathlib import Path


def new_id():
    return uuid.uuid4().hex[:10]


def data_dir():
    override = os.environ.get("STELLAR_HOME")
    if override:
        root = Path(override)
    elif sys.platform == "win32":
        root = Path(os.environ.get("APPDATA", Path.home())) / "StellarGames"
    else:
        root = Path.home() / ".stellargames"
    (root / "profiles").mkdir(parents=True, exist_ok=True)
    (root / "images").mkdir(parents=True, exist_ok=True)
    return root


# ---------------------------------------------------------------- fields

def field(key, label, kind, default, **extra):
    return dict(key=key, label=label, kind=kind, default=default, **extra)


def when(key, *values):
    """Only show a field when another field has one of these values."""
    return lambda item: item.get(key) in values


CONDITIONS = {
    "image": dict(name="Picture is on screen", icon="image", fields=[
        field("image", "Picture", "image", ""),
        field("region", "Look in", "region", None, optional="Whole game"),
        field("confidence", "How exact (%)", "int", 85, lo=30, hi=100),
    ]),
    "pixel": dict(name="Pixel is a color", icon="pixel", fields=[
        field("point", "Pixel", "pixel", None),
        field("color", "Color", "color", "#ffffff"),
        field("tolerance", "Allow difference", "int", 20, lo=0, hi=255),
    ]),
    "color": dict(name="Color shows up in an area", icon="palette", fields=[
        field("region", "Look in", "region", None, optional="Whole game"),
        field("color", "Color", "color", "#ff3b30"),
        field("tolerance", "Allow difference", "int", 25, lo=0, hi=255),
        field("percent", "At least (% of the area)", "float", 0.5, lo=0.0, hi=100.0),
    ]),
    "change": dict(name="Something moves in an area", icon="motion", fields=[
        field("region", "Watch", "region", None, optional="Whole game"),
        field("percent", "At least (% of the area)", "float", 2.0, lo=0.01, hi=100.0),
    ]),
    "timer": dict(name="Every so often", icon="clock", fields=[
        field("seconds", "Every (seconds)", "float", 10.0, lo=0.05, hi=86400.0),
        field("instant", "Also right when I press start", "bool", True),
    ]),
    "always": dict(name="Always", icon="loop", fields=[]),
    "count": dict(name="Another trigger fired enough", icon="count", fields=[
        field("trigger", "Trigger", "trigger", ""),
        field("times", "Times", "int", 5, lo=1, hi=99999),
    ]),
    "idle": dict(name="Nothing fired for a while", icon="moon", fields=[
        field("seconds", "For (seconds)", "float", 30.0, lo=0.1, hi=86400.0),
    ]),
    "clock": dict(name="Time of day", icon="clock", fields=[
        field("time", "At (24 hour, 18:30)", "time", "18:30"),
    ]),
    "variable": dict(name="Counter or variable", icon="variable", fields=[
        field("name", "Name", "text", "loops"),
        field("op", "Is", "choice", "==",
              options=[("==", "equal to"), ("!=", "not equal to"),
                       (">", "more than"), ("<", "less than")]),
        field("value", "Value", "text", "0"),
    ]),
}

WHERE = [("found", "Where it was found"), ("point", "A spot I pick"),
         ("cursor", "Wherever the mouse is")]
BUTTONS = [("left", "Left"), ("right", "Right"), ("middle", "Middle")]

ACTIONS = {
    "click": dict(name="Click", icon="mouse", fields=[
        field("where", "Where", "choice", "found", options=WHERE),
        field("point", "Spot", "point", None, show=when("where", "point")),
        field("offset", "Shift by (x, y)", "pair", [0, 0], show=when("where", "found")),
        field("button", "Button", "choice", "left", options=BUTTONS),
        field("mode", "Keep going", "choice", "count",
              options=[("count", "For a number of clicks"), ("time", "For some time")]),
        field("clicks", "Clicks", "int", 1, lo=1, hi=1000000, show=when("mode", "count")),
        field("seconds", "Seconds", "float", 3.0, lo=0.05, hi=86400.0, show=when("mode", "time")),
        field("cps", "Clicks per second", "float", 10.0, lo=0.1, hi=500.0),
        field("duty", "Hold button (% of each click)", "int", 45, lo=0, hi=95),
        field("double", "Double click", "bool", False),
        field("smooth", "Glide the mouse there", "bool", False),
        field("restore", "Put the mouse back after", "bool", False),
    ]),
    "key": dict(name="Press a key", icon="key", fields=[
        field("keys", "Key", "keys", "e"),
        field("hold", "Hold for (ms)", "int", 40, lo=1, hi=600000),
        field("times", "Times", "int", 1, lo=1, hi=100000),
        field("gap", "Gap between (ms)", "int", 60, lo=0, hi=600000,
              show=lambda item: item.get("times", 1) > 1),
    ]),
    "wait": dict(name="Wait", icon="clock", fields=[
        field("ms", "Wait (ms)", "int", 500, lo=0, hi=86400000),
        field("random", "Plus up to (ms)", "int", 0, lo=0, hi=86400000),
    ]),
    "text": dict(name="Type text", icon="text", fields=[
        field("text", "Text", "text", ""),
        field("enter", "Press Enter after", "bool", False),
    ]),
    "macro": dict(name="Play a recording", icon="record", fields=[
        field("macro", "Recording", "macro", ""),
        field("speed", "Speed (%)", "int", 100, lo=10, hi=1000),
    ]),
    "keydown": dict(name="Hold a key down", icon="down", fields=[
        field("keys", "Key", "keys", "w"),
    ]),
    "keyup": dict(name="Let go of a key", icon="up", fields=[
        field("keys", "Key", "keys", "w"),
    ]),
    "move": dict(name="Move the mouse", icon="move", fields=[
        field("where", "Where", "choice", "point", options=WHERE[:2]),
        field("point", "Spot", "point", None, show=when("where", "point")),
        field("offset", "Shift by (x, y)", "pair", [0, 0], show=when("where", "found")),
    ]),
    "drag": dict(name="Drag", icon="drag", fields=[
        field("point", "From", "point", None),
        field("to", "To", "point", None),
        field("ms", "Takes (ms)", "int", 400, lo=20, hi=60000),
    ]),
    "scroll": dict(name="Scroll", icon="scroll", fields=[
        field("amount", "Notches (minus is down)", "int", -3, lo=-100, hi=100),
    ]),
    "sound": dict(name="Play a sound", icon="sound", fields=[
        field("sound", "Sound", "choice", "ding",
              options=[("ding", "Ding"), ("alert", "Alert"), ("beep", "Beep")]),
    ]),
    "trigger": dict(name="Turn a trigger on or off", icon="switch", fields=[
        field("trigger", "Trigger", "trigger", ""),
        field("op", "Do", "choice", "off",
              options=[("on", "Turn on"), ("off", "Turn off"), ("flip", "Flip"),
                       ("run", "Run its steps now")]),
    ]),
    "setvar": dict(name="Change a variable", icon="variable", fields=[
        field("name", "Name", "text", "loops"),
        field("value", "Value (+1 adds, -1 takes away)", "text", "+1"),
    ]),
    "stop": dict(name="Stop everything", icon="stop", fields=[]),
}

SCREEN_CONDITIONS = ("image", "pixel", "color", "change")


def make(table, kind, **values):
    item = {"type": kind, "id": new_id()}
    for f in table[kind]["fields"]:
        item[f["key"]] = copy.deepcopy(f["default"])
    item.update(values)
    return item


def condition(kind, **values):
    return make(CONDITIONS, kind, **{"not": False, **values})


def action(kind, **values):
    return make(ACTIONS, kind, **values)


def trigger(name="New trigger", conditions=None, actions=None, **values):
    return {"id": new_id(), "name": name, "enabled": True, "match": "all",
            "cooldown": 500, "lane": "Main",
            "conditions": conditions or [], "actions": actions or [], **values}


def profile(name="My game"):
    return {"id": new_id(), "name": name, "window": None, "size": None,
            "only_focused": True, "triggers": [], "macros": []}


# ---------------------------------------------------------------- plain words

def find_name(items, item_id, missing="(pick one)"):
    return next((i["name"] for i in items if i["id"] == item_id), missing)


def number(value):
    return f"{value:g}"


def spot(point):
    return f"{point[0]}, {point[1]}" if point else "(pick a spot)"


def describe_condition(c, prof):
    k = c["type"]
    text = {
        "image": lambda: "a picture is on screen" if c["image"] else "a picture (not picked yet)",
        "pixel": lambda: f"the pixel at {spot(c['point'])} is {c['color']}",
        "color": lambda: f"{c['color']} shows up in {'an area' if c['region'] else 'the game'}",
        "change": lambda: f"something moves in {'an area' if c['region'] else 'the game'}",
        "timer": lambda: f"{number(c['seconds'])} seconds pass",
        "always": lambda: "always",
        "count": lambda: f"\"{find_name(prof['triggers'], c['trigger'])}\" fired {c['times']} times",
        "idle": lambda: f"nothing fired for {number(c['seconds'])} seconds",
        "clock": lambda: f"it's {c['time']}",
        "variable": lambda: f"{c['name']} {c['op']} {c['value']}",
    }[k]()
    if not c.get("not"):
        return text
    for yes, no in ((" is ", " is NOT "), ("shows up", "does NOT show up"),
                    ("something moves", "nothing moves")):
        if yes in text and k != "clock":
            return text.replace(yes, no, 1)
    return f"NOT: {text}"


def describe_action(a, prof):
    k = a["type"]

    def click():
        what = "double click" if a["double"] else "click"
        if a["button"] != "left":
            what = f"{a['button']} {what}"
        where = {"found": "where it was found", "cursor": "at the mouse",
                 "point": f"at {spot(a['point'])}"}[a["where"]]
        if a["mode"] == "time":
            return f"{what} {where} for {number(a['seconds'])} s at {number(a['cps'])}/s"
        many = f" {a['clicks']} times" if a["clicks"] > 1 else ""
        return f"{what} {where}{many}"

    def key():
        times = f" {a['times']} times" if a["times"] > 1 else ""
        return f"press {a['keys'].upper()}{times}"

    return {
        "click": click,
        "key": key,
        "wait": lambda: f"wait {a['ms']} ms" + (f" plus up to {a['random']}" if a["random"] else ""),
        "text": lambda: f"type \"{a['text']}\"" + (" and press Enter" if a["enter"] else ""),
        "macro": lambda: f"play \"{find_name(prof['macros'], a['macro'])}\"",
        "keydown": lambda: f"hold {a['keys'].upper()} down",
        "keyup": lambda: f"let go of {a['keys'].upper()}",
        "move": lambda: "move the mouse to " + ("where it was found" if a["where"] == "found" else spot(a["point"])),
        "drag": lambda: f"drag from {spot(a['point'])} to {spot(a['to'])}",
        "scroll": lambda: f"scroll {'up' if a['amount'] > 0 else 'down'} {abs(a['amount'])}",
        "sound": lambda: f"play a {a['sound']}",
        "trigger": lambda: {"on": "turn on", "off": "turn off", "flip": "flip", "run": "run"}[a["op"]]
        + f" \"{find_name(prof['triggers'], a['trigger'])}\"",
        "setvar": lambda: f"set {a['name']} to {a['value']}" if a["value"][:1] not in "+-" or not a["value"]
        else f"change {a['name']} by {a['value']}",
        "stop": lambda: "stop everything",
    }[k]()


def describe_trigger(t, prof):
    joiner = " and " if t["match"] == "all" else " or "
    conds = joiner.join(describe_condition(c, prof) for c in t["conditions"]) or "(nothing yet)"
    acts = ", then ".join(describe_action(a, prof) for a in t["actions"]) or "(nothing yet)"
    return f"When {conds}: {acts}"


def problems(t, prof):
    """Reasons this trigger can't run, in words the person can act on."""
    out = []
    if not t["conditions"]:
        out.append("it has no condition")
    if not t["actions"]:
        out.append("it has no action")
    trigger_ids = {x["id"] for x in prof["triggers"]}
    macro_ids = {m["id"] for m in prof["macros"]}
    for c in t["conditions"]:
        if c["type"] == "image":
            if not c["image"]:
                out.append("a picture hasn't been picked")
            elif not (data_dir() / "images" / c["image"]).exists():
                out.append("a picture file is missing")
        if c["type"] == "pixel" and not c["point"]:
            out.append("a pixel hasn't been picked")
        if c["type"] == "count" and c["trigger"] not in trigger_ids:
            out.append("it counts a trigger that isn't picked")
        if c["type"] == "clock" and parse_time(c["time"]) is None:
            out.append("the time of day should look like 18:30")
    gives_spot = any(c["type"] in ("image", "pixel", "color", "change") and not c.get("not")
                     for c in t["conditions"])
    for a in t["actions"]:
        if a["type"] in ("click", "move"):
            if a["where"] == "point" and not a["point"]:
                out.append(f"a {a['type']} spot hasn't been picked")
            if a["where"] == "found" and not gives_spot:
                out.append("it clicks \"where it was found\" but looks for nothing on screen")
        if a["type"] == "drag" and not (a["point"] and a["to"]):
            out.append("a drag needs both spots")
        if a["type"] == "macro" and a["macro"] not in macro_ids:
            out.append("a recording hasn't been picked")
        if a["type"] == "trigger" and a["trigger"] not in trigger_ids:
            out.append("it switches a trigger that isn't picked")
        if a["type"] in ("key", "keydown", "keyup") and not a["keys"]:
            out.append("a key hasn't been picked")
    return list(dict.fromkeys(out))


def parse_time(text):
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", text or "")
    if m and int(m[1]) < 24 and int(m[2]) < 60:
        return int(m[1]) * 60 + int(m[2])
    return None


# ---------------------------------------------------------------- positions

def shift_positions(prof, dx, dy):
    """Move every saved position, used when the game window is changed."""
    def move(value):
        if value:
            value[0] += dx
            value[1] += dy

    for t in prof["triggers"]:
        for item in t["conditions"] + t["actions"]:
            for key in ("point", "to", "region"):
                move(item.get(key))
    for m in prof["macros"]:
        for e in m["events"]:
            if e["type"] in ("move", "down", "up", "wheel"):
                e["x"] += dx
                e["y"] += dy


# ---------------------------------------------------------------- saving

def upgrade(prof):
    """Fill in anything a hand-edited or older file left out."""
    base = profile(prof.get("name", "My game"))
    base.update(prof)
    triggers = []
    for t in base["triggers"]:
        fixed = trigger()
        fixed.update(t)
        fixed["conditions"] = [condition(c["type"], **c) for c in fixed["conditions"]
                               if c.get("type") in CONDITIONS]
        fixed["actions"] = [action(a["type"], **a) for a in fixed["actions"]
                            if a.get("type") in ACTIONS]
        triggers.append(fixed)
    base["triggers"] = triggers
    return base


def write_json(path, value):
    """Write beside the file, then swap, so a crash can't leave half a file."""
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def save_profile(prof):
    write_json(data_dir() / "profiles" / f"{prof['id']}.json", prof)


def load_profiles():
    """Returns (profiles, names of files that could not be read)."""
    good, bad = [], []
    for path in sorted((data_dir() / "profiles").glob("*.json")):
        try:
            good.append(upgrade(json.loads(path.read_text(encoding="utf-8"))))
        except Exception:
            bad.append(path.name)
    good.sort(key=lambda p: p["name"].lower())
    return good, bad


def delete_profile(prof):
    (data_dir() / "profiles" / f"{prof['id']}.json").unlink(missing_ok=True)


def fresh_ids(prof):
    """Copy a profile with new ids, keeping its links between triggers."""
    text = json.dumps(prof)
    ids = {prof["id"]}
    for t in prof["triggers"]:
        ids |= {t["id"], *(x["id"] for x in t["conditions"] + t["actions"])}
    ids |= {m["id"] for m in prof["macros"]}
    for old in ids:
        text = text.replace(f'"{old}"', f'"{new_id()}"')
    return json.loads(text)


def used_images(prof):
    return sorted({c["image"] for t in prof["triggers"] for c in t["conditions"]
                   if c["type"] == "image" and c["image"]})


def export_profile(prof, path):
    images = {}
    for name in used_images(prof):
        file = data_dir() / "images" / name
        if file.exists():
            images[name] = base64.b64encode(file.read_bytes()).decode()
    write_json(path, {"stellar": 2, "profile": prof, "images": images})


def import_file(path):
    """Open an exported profile, or a detector/workflow from the old app."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    name = Path(path).name.split(".")[0]
    if isinstance(data, dict) and data.get("stellar"):
        prof = fresh_ids(upgrade(data["profile"]))
        for old, content in data.get("images", {}).items():
            new = f"{new_id()}.png"
            (data_dir() / "images" / new).write_bytes(base64.b64decode(content))
            for t in prof["triggers"]:
                for c in t["conditions"]:
                    if c.get("image") == old:
                        c["image"] = new
        return prof
    return import_old(data, name, Path(path).parent)


def import_old(data, name, folder):
    rules = data if isinstance(data, list) else data.get("rules") or data.get("active_rules")
    if rules is None and isinstance(data, dict) and "type" in data:
        rules = [{"name": name, "data": data, "actions": []}]
    if not rules:
        raise ValueError("This isn't a Stellar Games profile.")
    prof = profile(name)
    for rule in rules:
        prof["triggers"].append(old_rule(rule, folder))
    return prof


def old_rule(rule, folder):
    d = rule.get("data", {})
    inverted = bool(rule.get("invert_match", d.get("invert_match", False)))
    conds = []
    if d.get("type") == "pixel":
        rgb = [int(float(v)) for v in str(d["rgb"]).split(",")]
        conds.append(condition("pixel", point=[int(float(d["x"])), int(float(d["y"]))],
                               color="#%02x%02x%02x" % tuple(rgb[:3]),
                               tolerance=int(float(rule.get("tolerance", d.get("tolerance", 20)))),
                               **{"not": inverted}))
    elif d.get("type") == "image":
        image = ""
        source = folder / str(d.get("image_path", ""))
        if source.is_file():
            image = f"{new_id()}.png"
            (data_dir() / "images" / image).write_bytes(source.read_bytes())
        conds.append(condition("image", image=image,
                               confidence=round(float(d.get("confidence", 0.8)) * 100),
                               **{"not": inverted}))
    elif d.get("type") in ("always", "timer"):
        conds.append(condition("always"))
    var = rule.get("precondition_var")
    if var:
        conds.append(condition("variable", name=var, op=rule.get("precondition_op", "=="),
                               value=str(rule.get("precondition_val", ""))))
    cooldown = rule.get("cooldown_ms", float(rule.get("cooldown", 0.5)) * 1000)
    actions = [a for a in map(old_action, rule.get("actions", [])) if a]
    return trigger(Path(str(rule.get("name", "Imported"))).stem, conds, actions,
                   cooldown=int(cooldown), enabled=rule.get("enabled", True))


def old_action(a):
    kind, value = a.get("type", ""), str(a.get("value", ""))

    def whole(default):
        try:
            return int(float(value))
        except ValueError:
            return default

    def spot(numbers):  # an unreadable spot stays empty, so the editor asks for it
        return numbers if len(numbers) == 2 else None

    def ints():
        return [int(float(v)) for v in value.split(",")[:4] if re.fullmatch(r"\s*[+-]?\d+(\.\d+)?\s*", v)]

    button = "right" if "Right" in kind + value else "left"
    double = "Double" in kind + value
    if "Found Spot" in kind:
        nums = ints()
        return action("click", button=button, double=double,
                      offset=nums[:2] if len(nums) >= 2 else [0, 0])
    if "Click Custom" in kind:
        return action("click", where="point", point=spot(ints()[:2]), button=button, double=double)
    if "Move Mouse" in kind:
        return action("move", point=spot(ints()[:2]))
    if kind == "Wait (ms)":
        return action("wait", ms=max(0, whole(500)))
    if kind in ("Press Key", "Hotkey Combo"):
        return action("key", keys=value.lower().replace(" ", ""))
    if kind.startswith("Key Down"):
        return action("keydown", keys=value.lower())
    if kind.startswith("Key Up"):
        return action("keyup", keys=value.lower())
    if kind == "Type Text":
        return action("text", text=value)
    if kind == "Mouse Scroll":
        return action("scroll", amount=max(-100, min(100, whole(1))))
    if kind == "Drag and Drop":
        n = ints()
        return action("drag", point=spot(n[:2]), to=spot(n[2:4]))
    if kind == "Set State Variable" and "=" in value:
        name, new = value.split("=", 1)
        return action("setvar", name=name.strip(), value=new.strip())
    if kind == "Sound Alert":
        return action("sound", sound="alert" if "Error" in value else "ding")
    if kind == "Stop Engine":
        return action("stop")
    return None


def macro_to_trigger(macro):
    """Turn a recording into steps that can be edited one by one."""
    actions, last, mouse = [], 0.0, None
    events = [e for e in macro["events"] if e["type"] != "move"]
    i = 0
    while i < len(events):
        e = events[i]
        gap = round((e["t"] - last) * 1000)
        if gap >= 15:
            actions.append(action("wait", ms=gap))
        last = e["t"]
        if e["type"] == "wheel" and mouse != [e["x"], e["y"]]:
            actions.append(action("move", point=[e["x"], e["y"]]))
        if "x" in e:
            mouse = [e["x"], e["y"]]
        nxt = events[i + 1] if i + 1 < len(events) else None
        if e["type"] == "down":
            if nxt and nxt["type"] == "up" and nxt["button"] == e["button"]:
                moved = abs(nxt["x"] - e["x"]) + abs(nxt["y"] - e["y"]) > 12
                held = nxt["t"] - e["t"]
                if e["button"] == "left" and (moved or held > 0.3):
                    actions.append(action("drag", point=[e["x"], e["y"]], to=[nxt["x"], nxt["y"]],
                                          ms=max(20, round(held * 1000))))
                    mouse = [nxt["x"], nxt["y"]]
                else:
                    actions.append(action("click", where="point", point=[e["x"], e["y"]],
                                          button=e["button"]))
                last = nxt["t"]
                i += 1
            else:
                actions.append(action("click", where="point", point=[e["x"], e["y"]],
                                      button=e["button"]))
        elif e["type"] == "keydown":
            if nxt and nxt["type"] == "keyup" and nxt["key"] == e["key"]:
                actions.append(action("key", keys=e["key"],
                                      hold=max(1, round((nxt["t"] - e["t"]) * 1000))))
                last = nxt["t"]
                i += 1
            else:
                actions.append(action("keydown", keys=e["key"]))
        elif e["type"] == "keyup":
            actions.append(action("keyup", keys=e["key"]))
        elif e["type"] == "wheel":
            actions.append(action("scroll", amount=e["amount"]))
        i += 1
    return trigger(macro["name"], [condition("timer", seconds=60.0)], actions)


# ---------------------------------------------------------------- settings

DEFAULT_SETTINGS = {
    "hotkey_run": "f6",
    "hotkey_stop": "f7",
    "hotkey_clicker": "f8",
    "hotkey_record": "f9",
    "corner_stop": True,
    "sounds": True,
    "on_top": False,
    "last_profile": "",
    "clicker": {"mode": "toggle", "what": "left", "key": "e", "cps": 25.0, "duty": 45,
                "variation": 0, "double": False, "limit_on": False, "limit": 1000,
                "time_on": False, "time": 60.0, "point": None},
}


def load_settings():
    settings = copy.deepcopy(DEFAULT_SETTINGS)
    path = data_dir() / "settings.json"
    if path.exists():
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            clicker = {**settings["clicker"], **saved.pop("clicker", {})}
            settings.update(saved)
            settings["clicker"] = clicker
        except Exception:
            pass
    return settings


def save_settings(settings):
    write_json(data_dir() / "settings.json", settings)
