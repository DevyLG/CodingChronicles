"""Pressing keys and typing. Sends scan codes, which is what games read."""

import difflib

from ._win import is_down as is_code_down
from ._win import key_event, send, user32

KEYS = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "pause": 0x13, "capslock": 0x14,
    "esc": 0x1B, "space": 0x20, "pageup": 0x21, "pagedown": 0x22, "end": 0x23, "home": 0x24,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "printscreen": 0x2C, "insert": 0x2D, "delete": 0x2E,
    "shift": 0x10, "ctrl": 0x11, "alt": 0x12, "win": 0x5B,
    "left_shift": 0xA0, "right_shift": 0xA1, "left_ctrl": 0xA2, "right_ctrl": 0xA3,
    "left_alt": 0xA4, "right_alt": 0xA5,
    "num*": 0x6A, "num+": 0x6B, "num-": 0x6D, "num.": 0x6E, "num/": 0x6F,
    "numlock": 0x90, "scrolllock": 0x91,
}
KEYS.update({chr(code).lower(): code for code in range(0x41, 0x5B)})
KEYS.update({str(n): 0x30 + n for n in range(10)})
KEYS.update({f"num{n}": 0x60 + n for n in range(10)})
KEYS.update({f"f{n}": 0x6F + n for n in range(1, 25)})
ALIASES = {
    "escape": "esc", "return": "enter", "control": "ctrl", "del": "delete", "ins": "insert",
    "pgup": "pageup", "pgdn": "pagedown", "spacebar": "space", "windows": "win",
    "caps": "capslock", "lshift": "left_shift", "rshift": "right_shift", "lctrl": "left_ctrl",
    "rctrl": "right_ctrl", "lalt": "left_alt", "ralt": "right_alt",
}
# These share a scan code with a number pad key, so Windows needs to be told which one it is.
_EXTENDED = {KEYS[name] for name in (
    "pageup", "pagedown", "end", "home", "left", "up", "right", "down", "printscreen",
    "insert", "delete", "win", "right_ctrl", "right_alt", "num/", "numlock")}
_SHIFT = KEYS["shift"]

_held = set()


def _split(text):
    """'ctrl+shift+e' -> ['ctrl', 'shift', 'e'], allowing for + itself being a key."""
    if text.endswith("num+"):
        return [part for part in text[:-4].split("+") if part] + ["num+"]
    if text.endswith("+"):
        return [part for part in text[:-1].split("+") if part] + ["+"]
    return text.split("+")


def parse(keys):
    """'ctrl+e' -> the Windows codes for those keys, in order."""
    if not isinstance(keys, str) or not keys:
        raise ValueError(f"A key should be text like \"e\" or \"ctrl+c\", not {keys!r}.")
    codes = []
    for part in _split(keys.lower()):
        name = part.strip() or part[:1] and "space"
        name = ALIASES.get(name, name)
        if name in KEYS:
            codes.append(KEYS[name])
            continue
        found = user32.VkKeyScanW(name) if len(name) == 1 and ord(name) < 0x10000 else -1
        if found == -1 or (found >> 8) & 6:
            close = difflib.get_close_matches(name, [*KEYS, *ALIASES], 1)
            hint = f" Did you mean \"{close[0]}\"?" if close else ""
            raise ValueError(f"There's no key called \"{part or keys}\".{hint}")
        if (found >> 8) & 1 and _SHIFT not in codes:
            codes.append(_SHIFT)
        codes.append(found & 0xFF)
    return codes


def _event(code, up):
    scan = user32.MapVirtualKeyW(code, 0)
    flags = 0x0008 | (0x0002 if up else 0) | (0x0001 if code in _EXTENDED else 0)
    return key_event(code, scan, flags)


def _down(code):
    _held.add(code)
    send(_event(code, False))


def _up(code):
    _held.discard(code)
    send(_event(code, True))


def release_all():
    for code in list(_held):
        _up(code)


def key_down(key: str) -> None:
    """Push a key down and leave it down until key_up()."""
    control.check()
    for code in parse(key):
        _down(code)


def key_up(key: str) -> None:
    """Let go of a key."""
    for code in reversed(parse(key)):
        _up(code)


def _tap(codes, seconds):
    control.check()
    pressed = []
    try:
        for code in codes:
            pressed.append(code)
            _down(code)
            if len(codes) > 1:
                control.sleep(0.005)
        control.sleep(seconds)
    finally:
        for code in reversed(pressed):
            _up(code)


def press(key: str, hold_ms: float = 20.0, times: int = 1, interval: float = 0.05) -> None:
    """
    Press a key, or a combo.

        auto.press("e")
        auto.press("ctrl+c")
        auto.press("space", times=3)
    """
    codes = parse(key)
    for i in range(times):
        if i:
            control.sleep(interval)
        _tap(codes, hold_ms / 1000)


def hold(key: str, seconds: float) -> None:
    """Hold a key down for some seconds, like walking with auto.hold("w", 2)."""
    _tap(parse(key), seconds)


def hotkey(*keys: str, hold_ms: float = 20.0) -> None:
    """The same as press("ctrl+c"), written as hotkey("ctrl", "c")."""
    _tap([code for key in keys for code in parse(key)], hold_ms / 1000)


def is_pressed(key: str) -> bool:
    """True while you're holding this key down."""
    return all(is_code_down(code) for code in parse(key))


def _type_character(char):
    char = {"\n": "\r"}.get(char, char)
    found = user32.VkKeyScanW(char) if ord(char) < 0x10000 else -1
    if found != -1 and not (found >> 8) & 6:
        code, shift = found & 0xFF, bool((found >> 8) & 1)
        if char.isalpha() and user32.GetKeyState(KEYS["capslock"]) & 1:
            shift = not shift
        events = [_event(code, False), _event(code, True)]
        if shift:
            events = [_event(_SHIFT, False), *events, _event(_SHIFT, True)]
        send(*events)
        return
    # Not on this keyboard, like an emoji: hand Windows the character itself.
    raw = char.encode("utf-16-le")
    for i in range(0, len(raw), 2):
        unit = int.from_bytes(raw[i:i + 2], "little")
        send(key_event(0, unit, 0x0004), key_event(0, unit, 0x0006))


def write(text: str, interval: float = 0.02) -> None:
    """Type some text, capitals and symbols included. \\n presses Enter."""
    for char in text.replace("\r\n", "\n"):
        control.check()
        _type_character(char)
        control.sleep(interval)


from . import control  # noqa: E402  (control needs this module first)
