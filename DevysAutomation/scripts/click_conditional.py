"""Keeps clicking one place, and clicks a second place when a color shows up."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # finds DevysAuto

import DevysAuto as auto

# Get these from the DevysAuto Helper.
MAIN = 666, 801
CHECK = 666, 801
CHECK_COLOR = "#00ff00"
SECOND = 658, 940

while auto.running():
    auto.click(MAIN)
    auto.sleep(0.2)  # gives the game time to update

    if auto.is_color(CHECK, CHECK_COLOR):
        print("Color matched, clicking the second place.")
        auto.click(SECOND)
        auto.sleep(0.5)

    auto.sleep(0.2)
