"""Finding pictures on screen, using OpenCV."""

import sys
import threading
from pathlib import Path
from typing import List, NamedTuple, Optional

from . import saved


class Match(NamedTuple):
    """Where something was found. x and y are its center."""
    x: int
    y: int
    width: int
    height: int


_local = threading.local()
_cache = {}
_last_found = None


def _packages():
    """Loaded only when needed, so scripts that just click start fast and need nothing extra."""
    try:
        import cv2
        import mss
        import numpy
    except ImportError as error:
        raise ImportError(
            f"Looking for pictures needs a package that isn't installed ({error.name}). "
            f"Run this to get it:\n    \"{sys.executable}\" -m pip install "
            "opencv-python mss numpy") from None
    return cv2, mss, numpy


def _grab(region=None):
    """A screenshot, and the position of its top left corner."""
    cv2, mss, numpy = _packages()
    if not hasattr(_local, "mss"):
        _local.mss = mss.mss()
    if region:
        left, top, width, height = map(int, region)
        area = {"left": left, "top": top, "width": width, "height": height}
    else:
        area = _local.mss.monitors[0]  # every screen together
    shot = numpy.asarray(_local.mss.grab(area))
    return cv2.cvtColor(shot, cv2.COLOR_BGRA2BGR), area["left"], area["top"]


def capture_screen(region=None):
    """A screenshot as an OpenCV picture. region is (x, y, width, height)."""
    return _grab(region)[0]


def is_plain(picture):
    """True for a picture that's all one color, which would match almost anywhere."""
    return float(picture.std(axis=(0, 1)).max()) < 2


def read_picture(file):
    cv2, _, numpy = _packages()
    # cv2.imread can't open paths with accents or emoji in them.
    picture = cv2.imdecode(numpy.frombuffer(Path(file).read_bytes(), numpy.uint8),
                           cv2.IMREAD_COLOR)
    if picture is None:
        raise ValueError(f"{file} isn't a picture I can open.")
    return picture


def write_picture(file, picture):
    cv2, _, _ = _packages()
    file = Path(file)
    if not file.suffix:
        file = file.with_name(file.name + ".png")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(cv2.imencode(file.suffix, picture)[1].tobytes())
    return file


def _load(template):
    cv2, _, numpy = _packages()
    if isinstance(template, numpy.ndarray):
        return template if template.ndim == 3 else cv2.cvtColor(template, cv2.COLOR_GRAY2BGR)
    file = template if isinstance(template, Path) else saved.find(template)
    if isinstance(file, saved.Spot):
        raise TypeError(f"\"{template}\" is a spot, not a picture.")
    changed = file.stat().st_mtime_ns
    if _cache.get(file, (None,))[0] != changed:
        picture = read_picture(file)
        if is_plain(picture):
            raise ValueError(f"{file.name} is all one color, so it would match almost anywhere. "
                             "Snip a part with some detail, or save it as a spot instead.")
        _cache[file] = changed, picture
    return _cache[file][1]


def matches(template, confidence=0.8, region=None, check_color=True):
    """Yields each place the picture is on screen, best match first."""
    cv2, _, numpy = _packages()
    picture = _load(template)
    screen, left, top = _grab(region)
    height, width = picture.shape[:2]
    if height > screen.shape[0] or width > screen.shape[1]:
        return
    # Comparing in gray is three times as fast, then the color is checked where it matched.
    scores = cv2.matchTemplate(cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY),
                               cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY), cv2.TM_CCOEFF_NORMED)
    while True:
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score < confidence:
            return
        found = screen[y:y + height, x:x + width]
        if not check_color or float(cv2.absdiff(found, picture).mean(axis=(0, 1)).max()) < 40:
            yield Match(left + x + width // 2, top + y + height // 2, width, height)
        # Cross out this one, so the next round finds a different copy.
        scores[max(0, y - height // 2):y + height // 2 + 1,
               max(0, x - width // 2):x + width // 2 + 1] = -1


def find_picture(template, confidence=0.8, region=None, check_color=True) -> Optional[Match]:
    global _last_found
    match = next(matches(template, confidence, region, check_color), None)
    _last_found = (match.x, match.y) if match else None
    return match


# ------------------------------------------------ the original names, for older scripts

def find_image(template, confidence: float = 0.8, region=None,
               grayscale: bool = True) -> Optional[Match]:
    """Older name for see(). It ignores color unless you pass grayscale=False."""
    control.check()
    return find_picture(template, confidence, region, check_color=not grayscale)


def find_all_images(template, confidence: float = 0.8, region=None,
                    grayscale: bool = True) -> List[Match]:
    """Older name for see_all()."""
    control.check()
    return list(matches(template, confidence, region, check_color=not grayscale))


def wait_for_image(template, confidence: float = 0.8, timeout: float = 10.0, region=None,
                   grayscale: bool = True, interval: float = 0.05) -> Optional[Match]:
    """Older name for wait_for()."""
    return control.wait_until(
        lambda: find_picture(template, confidence, region, not grayscale), timeout, interval)


def get_last_found_pos():
    """The center of the last picture that was found, or None."""
    return _last_found


from . import control  # noqa: E402
