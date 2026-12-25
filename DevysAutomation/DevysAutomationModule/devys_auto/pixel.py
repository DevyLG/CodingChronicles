"""Reading and checking colors on screen."""

import colorsys
from typing import Tuple

from ._win import gdi32, user32
from .saved import Spot, find

COLOR_NAMES = ("red", "orange", "yellow", "green", "cyan", "blue", "purple", "pink",
               "brown", "black", "gray", "white")


def color_name(rgb) -> str:
    """The everyday name for a color, like "green"."""
    hue, saturation, value = colorsys.rgb_to_hsv(*(part / 255 for part in rgb))
    hue *= 360
    if value < 0.2:
        return "black"
    if saturation < 0.18:
        return "white" if value > 0.85 else "gray"
    if (hue < 15 or hue >= 345) and saturation < 0.5 and value > 0.7:
        return "pink"
    if hue < 15 or hue >= 345:
        return "red"
    if hue < 45:
        return "brown" if value < 0.65 else "orange"
    for end, name in ((68, "yellow"), (165, "green"), (195, "cyan"), (255, "blue"),
                      (290, "purple")):
        if hue < end:
            return name
    return "pink"


def _parse(color):
    """A color name stays a name. Anything else becomes (r, g, b)."""
    if isinstance(color, (tuple, list)) and len(color) >= 3:
        return tuple(int(part) for part in color[:3])
    if isinstance(color, str):
        text = color.strip().lower().replace("grey", "gray")
        if text in COLOR_NAMES:
            return text
        try:
            if "," in text:
                red, green, blue = (int(part) for part in text.strip("()").split(","))
                return red, green, blue
            digits = text.lstrip("#")
            if len(digits) == 6:
                return tuple(bytes.fromhex(digits))
        except ValueError:
            pass
    raise ValueError(f"I don't know the color {color!r}. Use a name ({', '.join(COLOR_NAMES)}), "
                     "a code like \"#00ff00\", or (red, green, blue).")


def _same(actual, wanted, tolerance):
    if actual is None:
        return False
    if isinstance(wanted, str):
        return color_name(actual) == wanted
    return all(abs(a - w) <= tolerance for a, w in zip(actual, wanted))


def get_pixel(x: int, y: int):
    """The color at a position as (red, green, blue), or None if it's off the screen."""
    screen = user32.GetDC(None)
    try:
        value = gdi32.GetPixel(screen, int(x), int(y))
    finally:
        user32.ReleaseDC(None, screen)
    if value == 0xFFFFFFFF:
        return None
    return value & 0xFF, (value >> 8) & 0xFF, (value >> 16) & 0xFF


def _read_place(args, function):
    """Splits (x, y, ...), ((x, y), ...) or ("spot name", ...) into a Spot and the rest."""
    if args and isinstance(args[0], str):
        spot = find(args[0])
        if not isinstance(spot, Spot):
            raise TypeError(f"\"{args[0]}\" is a picture, and {function}() needs a spot. "
                            f"To check for a picture, use see(\"{args[0]}\").")
        return spot, args[1:]
    if args and isinstance(args[0], (tuple, list)):
        return Spot(int(args[0][0]), int(args[0][1])), args[1:]
    if len(args) >= 2:
        return Spot(int(args[0]), int(args[1])), args[2:]
    raise TypeError(f"{function}() needs a place, like {function}(500, 300) "
                    f"or {function}(\"spot name\").")


def _read_place_and_color(args, function):
    spot, rest = _read_place(args, function)
    color = rest[0] if rest else spot.color
    if color is None:
        raise TypeError(f"{function}() needs a color too, like {function}(500, 300, \"red\").")
    return spot, _parse(color)


def color_at(*place) -> Tuple[int, int, int]:
    """The color somewhere: color_at(500, 300) or color_at("health bar")."""
    spot, _ = _read_place(place, "color_at")
    return get_pixel(spot.x, spot.y)


def is_color(*place_and_color, tolerance: int = 20) -> bool:
    """
    Check the color somewhere.

        auto.is_color(500, 300, "red")         any kind of red
        auto.is_color(500, 300, "#ff0000")     that exact red, give or take
        auto.is_color("health bar", "red")     at a spot you saved
        auto.is_color("health bar")            still the color it was when you saved it
    """
    spot, color = _read_place_and_color(place_and_color, "is_color")
    return _same(get_pixel(spot.x, spot.y), color, tolerance)


def wait_for_color(*place_and_color, timeout=10.0, tolerance: int = 20) -> bool:
    """Wait for a color to show up. False if it takes longer than `timeout` seconds."""
    spot, color = _read_place_and_color(place_and_color, "wait_for_color")
    return bool(control.wait_until(
        lambda: _same(get_pixel(spot.x, spot.y), color, tolerance), timeout, 0.02))


def wait_for_change(*place, timeout=10.0, tolerance: int = 20) -> bool:
    """Wait for the color somewhere to change from what it is right now."""
    spot, _ = _read_place(place, "wait_for_change")
    return wait_until_pixel_changes(spot.x, spot.y, None, tolerance, timeout)


# ------------------------------------------------ the original names, for older scripts

def pixel_matches(x: int, y: int, expected_rgb, tolerance: int = 20) -> bool:
    """Older name for is_color()."""
    return is_color(x, y, expected_rgb, tolerance=tolerance)


def wait_for_pixel(x: int, y: int, expected_rgb, tolerance: int = 20, timeout: float = 10.0,
                   interval: float = 0.02) -> bool:
    """Older name for wait_for_color()."""
    return wait_for_color(x, y, expected_rgb, timeout=timeout, tolerance=tolerance)


def wait_until_pixel_changes(x: int, y: int, initial_rgb=None, tolerance: int = 20,
                             timeout: float = 10.0, interval: float = 0.02) -> bool:
    """Older name for wait_for_change()."""
    start = get_pixel(x, y) if initial_rgb is None else _parse(initial_rgb)
    if start is None:
        return False
    return bool(control.wait_until(
        lambda: not _same(get_pixel(x, y), start, tolerance), timeout, interval))


from . import control  # noqa: E402
