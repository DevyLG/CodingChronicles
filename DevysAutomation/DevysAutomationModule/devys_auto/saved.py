"""The spots and pictures you save in the helper, and finding them by name."""

import difflib
import json
import os
import sys
from pathlib import Path
from typing import NamedTuple, Optional

PICTURE_TYPES = (".png", ".jpg", ".jpeg", ".bmp")


class Spot(NamedTuple):
    x: int
    y: int
    color: Optional[str] = None


class NotSaved(FileNotFoundError):
    """There's no spot or picture with that name."""


def home() -> Path:
    """The DevysAutomation folder, or the current folder if this was installed elsewhere."""
    if os.environ.get("DEVYSAUTO_HOME"):
        return Path(os.environ["DEVYSAUTO_HOME"])
    root = Path(__file__).resolve().parents[2]
    return root if (root / "DevysAuto.py").exists() else Path.cwd()


def _spots_file():
    return home() / "spots.json"


def spots() -> dict:
    """Every saved spot, by name."""
    try:
        data = json.loads(_spots_file().read_text("utf-8"))
        return {name: Spot(s["x"], s["y"], s.get("color")) for name, s in data.items()}
    except FileNotFoundError:
        return {}
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise ValueError(f"{_spots_file()} is damaged and can't be read: {error}") from None


def _write_spots(all_spots):
    file = _spots_file()
    text = json.dumps({name: spot._asdict() for name, spot in all_spots.items()},
                      indent=2, ensure_ascii=False)
    temporary = file.with_suffix(".tmp")
    temporary.write_text(text, "utf-8")
    temporary.replace(file)


def save_spot(name, x, y, color=None):
    _write_spots({**spots(), name.strip().lower(): Spot(x, y, color)})


def delete_spot(name):
    _write_spots({key: spot for key, spot in spots().items() if key != name})


def picture_folder() -> Path:
    return home() / "images"


def pictures() -> dict:
    """Every picture in the images folder, by name."""
    if not picture_folder().is_dir():
        return {}
    return {file.stem.lower(): file for file in sorted(picture_folder().iterdir())
            if file.suffix.lower() in PICTURE_TYPES}


def _picture_file(name):
    endings = [""] if Path(name).suffix.lower() in PICTURE_TYPES else PICTURE_TYPES
    script = getattr(sys.modules.get("__main__"), "__file__", None)
    folders = [picture_folder(), Path.cwd(), home()]
    if script:
        folders[1:1] = [Path(script).resolve().parent, Path(script).resolve().parent / "images"]
    for folder in folders:
        for ending in endings:
            if (folder / (name + ending)).is_file():
                return folder / (name + ending)
    return None


def find(name):
    """The Spot, or the picture's Path, saved under this name."""
    name = str(name)
    spot = spots().get(name.strip().lower())
    if spot:
        return spot
    file = _picture_file(name)
    if file:
        return file
    known = [*spots(), *pictures()]
    close = difflib.get_close_matches(name.lower(), known, 1)
    if close:
        hint = f"Did you mean \"{close[0]}\"?"
    elif known:
        hint = "You have: " + ", ".join(known) + "."
    else:
        hint = "Save one with the DevysAuto Helper first."
    raise NotSaved(f"There's no spot or picture called \"{name}\". {hint}")
