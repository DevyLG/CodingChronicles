"""Checks that DevysAuto works on this PC. It clicks once, wherever your mouse is."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # finds DevysAuto

import DevysAuto as auto

auto.set_stop_key("f13")

x, y = auto.get_position()
color = auto.color_at(x, y)
print(f"Your mouse is at {x}, {y}, on {auto.color_name(color)} {color}.")

auto.click()
print("Clicked.")

print("Color check works:", auto.is_color(x, y, color))
