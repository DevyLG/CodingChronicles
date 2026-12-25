"""Moving, clicking, dragging and scrolling."""

import ctypes
from ctypes import wintypes
from typing import Tuple

from ._win import mouse_event, send, user32

_BUTTONS = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}
_ALIASES = {"lmb": "left", "rmb": "right", "mmb": "middle"}

_held = set()


def _button(name):
    name = str(name).lower()
    name = _ALIASES.get(name, name)
    if name not in _BUTTONS:
        raise ValueError(f"The mouse button should be left, right or middle, not \"{name}\".")
    return name


def _down(button):
    _held.add(button)
    send(mouse_event(_BUTTONS[button][0]))


def _up(button):
    _held.discard(button)
    send(mouse_event(_BUTTONS[button][1]))


def _move(x, y):
    user32.SetCursorPos(round(x), round(y))


def release_all():
    for button in list(_held):
        _up(button)


def get_position() -> Tuple[int, int]:
    """Where the mouse is right now, as (x, y)."""
    point = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    return point.x, point.y


def mouse_down(button: str = "left") -> None:
    """Push a mouse button down and leave it down until mouse_up()."""
    control.check()
    _down(_button(button))


def mouse_up(button: str = "left") -> None:
    """Let go of a mouse button."""
    _up(_button(button))


def move(x, y=None) -> bool:
    """Move the mouse: move(500, 300), or move("play button") for something you saved."""
    control.check()
    point = look.locate(x, y)
    if point is None:
        return False
    _move(*point)
    return True


def click(x=None, y=None, button: str = "left", clicks: int = 1, interval: float = 0.0,
          hold_ms: float = 20.0, *, wait: float = 0, offset: Tuple[int, int] = (0, 0),
          confidence: float = 0.8, region=None) -> bool:
    """
    Click somewhere. Says True if it clicked, or False if the picture isn't on screen.

        auto.click()                        where the mouse is now
        auto.click(500, 300)                a position
        auto.click("play button")           a spot or picture you saved in the helper
        auto.click("play button", wait=10)  give the picture up to 10 seconds to show up
        auto.click(500, 300, "right")       right click
    """
    control.check()
    if isinstance(y, str):  # click("play button", "right")
        y, button = None, y
    button = _button(button)
    if x is not None or y is not None:
        point = look.locate(x, y, wait=wait, confidence=confidence, region=region)
        if point is None:
            return False
        _move(point[0] + offset[0], point[1] + offset[1])
        control.sleep(0.005)
    for i in range(clicks):
        if i and interval > 0:
            control.sleep(interval)
        control.check()
        try:
            _down(button)
            control.sleep(hold_ms / 1000)
        finally:
            _up(button)
    return True


def right_click(x=None, y=None, **options) -> bool:
    """Right click. Takes the same places as click()."""
    return click(x, y, "right", **options)


def double_click(x=None, y=None, **options) -> bool:
    """Double click. Takes the same places as click()."""
    return click(x, y, clicks=2, **{"interval": 0.05, **options})


def drag(*places, duration: float = 0.2, button: str = "left", steps: int = 20) -> bool:
    """
    Drag from one place to another.

        auto.drag(100, 200, 400, 200)
        auto.drag("item", "backpack")
    """
    control.check()
    if len(places) == 4:
        places = places[:2], places[2:]
    if len(places) != 2:
        raise TypeError("drag() needs a start and an end, like drag(100, 200, 400, 200).")
    button = _button(button)
    start, end = look.locate(places[0]), look.locate(places[1])
    if start is None or end is None:
        return False
    _move(*start)
    control.sleep(0.01)
    try:
        _down(button)
        control.sleep(0.02)
        for i in range(1, steps + 1):
            _move(start[0] + (end[0] - start[0]) * i / steps,
                  start[1] + (end[1] - start[1]) * i / steps)
            control.sleep(duration / steps)
        control.sleep(0.02)
    finally:
        _up(button)
    return True


def scroll(direction: str, amount: int = 1) -> None:
    """Turn the mouse wheel: scroll("down", 3) or scroll("up")."""
    if direction not in ("up", "down"):
        raise ValueError(f"scroll() goes \"up\" or \"down\", not {direction!r}.")
    for _ in range(amount):
        control.check()
        send(mouse_event(0x0800, 120 if direction == "up" else -120))
        control.sleep(0.015)


from . import control, look  # noqa: E402  (they need this module first)
