"""The Windows calls everything else is built on. You never need this directly."""

import ctypes
import sys
from ctypes import wintypes

if sys.platform != "win32":
    raise ImportError("DevysAuto only works on Windows.")

# Our own copies of the DLLs, so other packages can't change how we call them.
user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
winmm = ctypes.WinDLL("winmm")

winmm.timeBeginPeriod(1)  # makes short sleeps accurate


def _use_real_pixels():
    """Without this, positions are wrong on screens scaled to 125%, 150%, etc."""
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except (OSError, AttributeError):
        user32.SetProcessDPIAware()


_use_real_pixels()


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _InputUnion(ctypes.Union):
    # Both have to be here: Windows ignores the input if the size is off.
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _InputUnion)]


user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
user32.MapVirtualKeyW.restype = wintypes.UINT
user32.VkKeyScanW.argtypes = [wintypes.WCHAR]
user32.VkKeyScanW.restype = ctypes.c_short
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetKeyState.argtypes = [ctypes.c_int]
user32.GetKeyState.restype = ctypes.c_short
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
gdi32.GetPixel.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.GetPixel.restype = wintypes.COLORREF

OUR_INPUT = 0xFF5A0001


class InputBlocked(RuntimeError):
    """Windows refused a click or key press."""


def send(*events):
    batch = (INPUT * len(events))(*events)
    if user32.SendInput(len(events), batch, ctypes.sizeof(INPUT)) != len(events):
        raise InputBlocked("Windows blocked that click or key press. If the game runs as "
                           "administrator, run your script as administrator too.")


def mouse_event(flags, data=0):
    event = INPUT(type=0)
    event.mi = MOUSEINPUT(0, 0, data & 0xFFFFFFFF, flags, 0, OUR_INPUT)
    return event


def key_event(vk, scan, flags):
    event = INPUT(type=1)
    event.ki = KEYBDINPUT(vk, scan, flags, 0, OUR_INPUT)
    return event


def is_down(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)
