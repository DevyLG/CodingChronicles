"""
DevysAuto: easy game automation.

    import DevysAuto as auto

    while auto.running():              # F12 stops it
        auto.click("play button")      # something you saved in the helper
        auto.sleep(1)

Open the helper to save spots and pictures: double-click "DevysAuto Helper.bat",
or run auto.helper().
"""

from typing import Tuple

from ._win import InputBlocked
from .control import (Stopped, running, set_stop_key, sleep, stop, wait_for_key, wait_until)
from .keyboard import hold, hotkey, is_pressed, key_down, key_up, press, write
from .look import see, see_all, wait_for, wait_until_gone
from .mouse import (click, double_click, drag, get_position, mouse_down, mouse_up, move,
                    right_click, scroll)
from .pixel import (color_at, color_name, get_pixel, is_color, pixel_matches, wait_for_change,
                    wait_for_color, wait_for_pixel, wait_until_pixel_changes)
from .saved import NotSaved
from .vision import (Match, capture_screen, find_all_images, find_image, get_last_found_pos,
                     wait_for_image)


def helper() -> None:
    """Open the window for saving spots and pictures."""
    from .tools import open_helper
    open_helper()


# ------------------------------------------------ the original names, for older scripts

is_running = running
move_to = move
findimg = find_image
pick = helper


def clickfoundimg(button: str = "left", offset: Tuple[int, int] = (0, 0), clicks: int = 1,
                  interval: float = 0.0) -> bool:
    """Click the last picture that was found."""
    found = get_last_found_pos()
    return found is not None and click(*found, button, clicks, interval, offset=offset)


def find_and_click(template, confidence: float = 0.8, timeout: float = 0.0, button: str = "left",
                   offset: Tuple[int, int] = (0, 0), region=None) -> bool:
    """Older name for click("picture", wait=5)."""
    found = wait_for_image(template, confidence, timeout, region)
    return found is not None and click(found.x, found.y, button, offset=offset)


def grab_template(output_path: str, region=None) -> None:
    """Save part of the screen as a picture. Without a region, you drag a box around it."""
    if region is None:
        from .tools import snip_once
        picture = snip_once()
        if picture is None:
            return
    else:
        picture = capture_screen(region)
    from .vision import write_picture
    print(f"[DevysAuto] Saved {write_picture(output_path, picture)}")


__all__ = [
    "running", "stop", "sleep", "set_stop_key", "wait_for_key", "wait_until", "Stopped",
    "click", "right_click", "double_click", "move", "drag", "scroll", "mouse_down", "mouse_up",
    "get_position",
    "press", "hold", "write", "key_down", "key_up", "is_pressed",
    "see", "see_all", "wait_for", "wait_until_gone", "Match", "capture_screen",
    "color_at", "is_color", "color_name", "wait_for_color", "wait_for_change",
    "helper", "NotSaved", "InputBlocked",
    # original names
    "is_running", "move_to", "hotkey", "findimg", "find_image", "find_all_images",
    "clickfoundimg", "find_and_click", "wait_for_image", "get_last_found_pos", "get_pixel",
    "pixel_matches", "wait_for_pixel", "wait_until_pixel_changes", "pick", "grab_template",
]
