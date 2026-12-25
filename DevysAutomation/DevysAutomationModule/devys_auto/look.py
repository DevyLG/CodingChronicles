"""Looking for the things you saved, by name."""

from typing import List, Optional

from . import control, pixel, saved, vision
from .vision import Match


def _see(name, confidence, region, any_color):
    thing = saved.find(name) if isinstance(name, str) else name
    if isinstance(thing, saved.Spot):
        if thing.color is None or pixel.is_color(thing.x, thing.y, thing.color):
            return Match(thing.x, thing.y, 1, 1)
        return None
    return vision.find_picture(thing, confidence, region, not any_color)


def see(name, *, confidence: float = 0.8, region=None, any_color: bool = False) -> Optional[Match]:
    """
    Is this on screen right now?

        if auto.see("play button"):
            auto.click("play button")

    For a picture, it looks over the whole screen. For a spot, it checks that the spot is
    still the color it was when you saved it. You get back where it is (.x and .y), or None.

    confidence  how closely it has to match, from 0 to 1. Lower it if it misses.
    region      only look inside (x, y, width, height), which is faster.
    any_color   True to match the shape even if the color is different.
    """
    control.check()
    return _see(name, confidence, region, any_color)


def see_all(name, *, confidence: float = 0.8, region=None, any_color: bool = False) -> List[Match]:
    """Every copy of a picture on screen, best match first."""
    control.check()
    return list(vision.matches(name, confidence, region, not any_color))


def wait_for(name, timeout=10.0, **options) -> Optional[Match]:
    """Wait for something to show up. None if it takes longer than `timeout` seconds."""
    return control.wait_until(lambda: see(name, **options), timeout)


def wait_until_gone(name, timeout=10.0, **options) -> bool:
    """Wait for something to go away, like a loading screen. False if it's still there."""
    return bool(control.wait_until(lambda: not see(name, **options), timeout))


def locate(x, y=None, wait=0, confidence=0.8, region=None):
    """Turns whatever someone passes to click() into (x, y). None if a picture isn't there."""
    if isinstance(x, (int, float)) and isinstance(y, (int, float)):
        return x, y
    if y is None and isinstance(x, (tuple, list)) and len(x) >= 2:
        return x[0], x[1]
    if y is not None or x is None or isinstance(x, (int, float)):
        raise TypeError("That needs both x and y, like click(500, 300), "
                        "or a name, like click(\"play button\").")
    thing = saved.find(x) if isinstance(x, str) else x
    if isinstance(thing, saved.Spot):
        return thing.x, thing.y
    match = control.wait_until(lambda: vision.find_picture(thing, confidence, region), wait)
    return (match.x, match.y) if match else None
