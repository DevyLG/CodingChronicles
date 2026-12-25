"""Looking at the screen: grabbing it, and finding pictures, colors and movement."""

import threading

import cv2
import mss
import numpy as np
from mss.exception import ScreenShotError as GrabFailed

_local = threading.local()


def grab(region=None):
    """Screen pixels as a BGR array. region is (x, y, width, height)."""
    sct = getattr(_local, "sct", None)
    if sct is None:
        sct = _local.sct = mss.mss()
    if region is None:
        area = sct.monitors[0]
    else:
        x, y, w, h = (int(v) for v in region)
        area = {"left": x, "top": y, "width": max(1, w), "height": max(1, h)}
    try:
        shot = sct.grab(area)
    except GrabFailed:
        _local.sct = None  # start fresh next time
        raise
    return np.frombuffer(shot.bgra, np.uint8).reshape(shot.height, shot.width, 4)[:, :, :3]


def desktop():
    """The whole desktop as (x, y, width, height)."""
    with mss.mss() as sct:
        m = sct.monitors[0]
    return m["left"], m["top"], m["width"], m["height"]


def clip(region, bounds):
    x1, y1 = max(region[0], bounds[0]), max(region[1], bounds[1])
    x2 = min(region[0] + region[2], bounds[0] + bounds[2])
    y2 = min(region[1] + region[3], bounds[1] + bounds[3])
    return (x1, y1, x2 - x1, y2 - y1) if x2 > x1 and y2 > y1 else None


def hex_to_bgr(text):
    text = text.lstrip("#")
    return int(text[4:6], 16), int(text[2:4], 16), int(text[0:2], 16)


def bgr_to_hex(pixel):
    b, g, r = (int(v) for v in pixel[:3])
    return f"#{r:02x}{g:02x}{b:02x}"


def load_image(path):
    # cv2.imread can't open paths with accents or emoji on Windows.
    try:
        data = np.fromfile(str(path), np.uint8)
    except OSError:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None


def save_image(path, bgr):
    ok, data = cv2.imencode(".png", bgr)
    if not ok:
        raise OSError("The picture couldn't be saved.")
    data.tofile(str(path))


def color_mask(frame, color, tolerance):
    target = np.array(hex_to_bgr(color), np.int16)
    low = np.clip(target - tolerance, 0, 255).astype(np.uint8)
    high = np.clip(target + tolerance, 0, 255).astype(np.uint8)
    return cv2.inRange(np.ascontiguousarray(frame), low, high)


def find_image(frame, template):
    """Best match as (score 0 to 1, center x, center y) inside the frame."""
    th, tw = template.shape[:2]
    if th > frame.shape[0] or tw > frame.shape[1]:
        return 0.0, 0, 0
    frame = np.ascontiguousarray(frame)
    if template.reshape(-1, 3).std(axis=0).max() < 1.0:
        # A one-color picture has no pattern to correlate, so compare colors.
        diff = cv2.matchTemplate(frame, template, cv2.TM_SQDIFF)
        _, _, best, _ = cv2.minMaxLoc(diff)
        low = float(diff[best[1], best[0]])
        score = 1.0 - (max(low, 0.0) / (th * tw * 3)) ** 0.5 / 255.0
    else:
        result = cv2.matchTemplate(frame, template, cv2.TM_CCOEFF_NORMED)
        result[~np.isfinite(result)] = 0
        _, score, _, best = cv2.minMaxLoc(result)
        # Correlation ignores brightness, so a greyed-out button would match
        # its lit version. Take the overall color difference into account.
        wanted = template.mean(axis=(0, 1))
        patch = frame[best[1]:best[1] + th, best[0]:best[0] + tw]
        shift = max(0.0, np.abs(patch.mean(axis=(0, 1)) - wanted).max() / 255.0 - 0.06)
        if shift and score >= 0.3:  # below that, no spot could match anyway
            # Do it for every spot, or a greyed-out copy would hide a lit one.
            means = cv2.blur(frame, (tw, th), anchor=(0, 0))[:result.shape[0], :result.shape[1]]
            off = cv2.absdiff(means.astype(np.float32), np.full_like(means, wanted, np.float32))
            result -= np.maximum(off.max(axis=2) / 255.0 - 0.06, 0)
            _, score, _, best = cv2.minMaxLoc(result)
            shift = 0.0
        score = max(0.0, score - shift)
    return float(score), best[0] + tw // 2, best[1] + th // 2


def find_color(frame, color, tolerance):
    """(percent of the area, x, y) where x, y is a matching pixel near the middle
    of the biggest patch of that color."""
    mask = color_mask(frame, color, tolerance)
    hits = cv2.countNonZero(mask)
    if not hits:
        return 0.0, 0, 0
    count, labels, stats, centers = cv2.connectedComponentsWithStats(mask, connectivity=8)
    big = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    x0, y0, w, h = stats[big][:4]
    ys, xs = np.nonzero(labels[y0:y0 + h, x0:x0 + w] == big)
    cx, cy = centers[big][0] - x0, centers[big][1] - y0
    near = int(np.argmin((xs - cx) ** 2 + (ys - cy) ** 2))
    return 100.0 * hits / mask.size, int(xs[near] + x0), int(ys[near] + y0)


def movement(before, now):
    """(percent of the area that changed, x, y of the middle of the change)."""
    if before is None or before.shape != now.shape:
        return 0.0, 0, 0
    diff = cv2.absdiff(before, now).max(axis=2) > 24
    hits = int(np.count_nonzero(diff))
    if not hits:
        return 0.0, 0, 0
    ys, xs = np.nonzero(diff)
    return 100.0 * hits / diff.size, int(np.median(xs)), int(np.median(ys))
