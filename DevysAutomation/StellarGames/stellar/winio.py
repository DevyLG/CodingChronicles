"""Everything that talks to Windows: Blur's click engine, keys, windows, hooks."""

import ctypes
import os
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"

# Marks our own input, so recordings and hotkeys can ignore it.
OUR_INPUT = 0x800DA5A5  # the same value Blur's engine uses

# ---------------------------------------------------------------- key names

KEYS = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "pause": 0x13, "capslock": 0x14,
    "esc": 0x1B, "space": 0x20, "pageup": 0x21, "pagedown": 0x22, "end": 0x23,
    "home": 0x24, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "printscreen": 0x2C, "insert": 0x2D, "delete": 0x2E,
    "shift": 0x10, "ctrl": 0x11, "alt": 0x12, "win": 0x5B,
    "lshift": 0xA0, "rshift": 0xA1, "lctrl": 0xA2, "rctrl": 0xA3, "lalt": 0xA4, "ralt": 0xA5,
    "num*": 0x6A, "num+": 0x6B, "num-": 0x6D, "num.": 0x6E, "num/": 0x6F,
    "numlock": 0x90, "scrolllock": 0x91,
    ";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF, "`": 0xC0,
    "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE,
    "mouse4": 0x05, "mouse5": 0x06,
}
KEYS.update({chr(c).lower(): c for c in range(0x41, 0x5B)})
KEYS.update({str(d): 0x30 + d for d in range(10)})
KEYS.update({f"num{d}": 0x60 + d for d in range(10)})
KEYS.update({f"f{n}": 0x6F + n for n in range(1, 25)})
ALIASES = {"escape": "esc", "return": "enter", "control": "ctrl", "del": "delete",
           "ins": "insert", "pgup": "pageup", "pgdn": "pagedown", "spacebar": "space",
           "left_ctrl": "lctrl", "left_shift": "lshift", "right_shift": "rshift",
           "left_alt": "lalt", "windows": "win"}
NAMES = {vk: name for name, vk in KEYS.items()}
EXTENDED = {KEYS[k] for k in ("pageup", "pagedown", "end", "home", "left", "up", "right", "down",
                              "printscreen", "insert", "delete", "win", "rctrl", "ralt",
                              "num/", "numlock")}


def parse_keys(text):
    """'ctrl+shift+e' -> list of virtual key codes. Raises ValueError."""
    text = (text or "").strip().lower()
    # "+" separates keys, and "num+" is itself a key.
    parts = [p.replace("num\0", "num+") for p in text.replace("num+", "num\0").split("+")]
    codes = []
    for part in parts:
        part = part.strip()
        part = ALIASES.get(part, part)
        if part not in KEYS:
            raise ValueError(f"\"{part or text}\" isn't a key I know")
        codes.append(KEYS[part])
    return codes


# ---------------------------------------------------------------- Win32

if IS_WINDOWS:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                    ("dwExtraInfo", ctypes.c_size_t)]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class _INPUTUNION(ctypes.Union):
        # Both members are needed: Windows rejects the call if the size is off.
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    class KBDLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD),
                    ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                    ("dwExtraInfo", ctypes.c_size_t)]

    class MSLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD),
                    ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                    ("dwExtraInfo", ctypes.c_size_t)]

    class BlurJob(ctypes.Structure):
        _fields_ = [("cps", ctypes.c_double), ("variation", ctypes.c_double),
                    ("duty", ctypes.c_double), ("time_limit", ctypes.c_double),
                    ("limit", ctypes.c_int64), ("x", ctypes.c_int32), ("y", ctypes.c_int32),
                    ("has_position", ctypes.c_int32), ("button", ctypes.c_int32),
                    ("key_code", ctypes.c_int32), ("double_click", ctypes.c_int32),
                    ("smooth_move", ctypes.c_int32)]

    HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT
    user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
    user32.VkKeyScanW.argtypes = [wintypes.WCHAR]
    user32.VkKeyScanW.restype = ctypes.c_short
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    user32.SetWindowsHookExW.restype = wintypes.HHOOK
    user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    user32.CallNextHookEx.restype = ctypes.c_ssize_t
    user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
    user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    for name in ("IsWindow", "IsWindowVisible", "IsIconic", "SetForegroundWindow", "GetWindowTextLengthW"):
        getattr(user32, name).argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE

    blur = ctypes.CDLL(str(Path(__file__).parent / "bin" / "blur_engine.dll"))
    blur.blur_run.argtypes = [ctypes.POINTER(BlurJob), ctypes.POINTER(ctypes.c_int32),
                              ctypes.POINTER(ctypes.c_int64)]
    blur.blur_run.restype = ctypes.c_int64
    blur.blur_move.argtypes = [ctypes.c_int32, ctypes.c_int32]
    blur.blur_button.argtypes = [ctypes.c_int32, ctypes.c_int32]

MOUSE_BUTTONS = {"left": 1, "right": 2, "middle": 3}


class InputBlocked(Exception):
    """Windows refused the input, usually because the game runs as admin."""


# ---------------------------------------------------------------- mouse

def blur_click(cancel, *, pos=None, button="left", clicks=0, seconds=0.0, cps=10.0, duty=45,
               variation=0, double=False, smooth=False, key=None, live=None):
    """Click with Blur's engine until done, or until cancel is set."""
    job = BlurJob(cps=cps, variation=variation, duty=duty, time_limit=seconds,
                  limit=clicks * (2 if double else 1),
                  x=pos[0] if pos else 0, y=pos[1] if pos else 0, has_position=bool(pos),
                  button=MOUSE_BUTTONS.get(button, 1), key_code=parse_keys(key)[-1] if key else 0,
                  double_click=double, smooth_move=smooth)
    done = blur.blur_run(ctypes.byref(job), ctypes.byref(cancel),
                         ctypes.byref(live) if live is not None else None)
    if done < 0:
        raise InputBlocked
    return done


def move_mouse(x, y):
    blur.blur_move(int(x), int(y))


def mouse_button(button, down):
    if not blur.blur_button(MOUSE_BUTTONS[button], int(down)):
        raise InputBlocked


def mouse_position():
    point = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    return point.x, point.y


def scroll(amount):
    step = 1 if amount > 0 else -1
    for _ in range(abs(int(amount))):
        event = INPUT(type=0)
        event.mi = MOUSEINPUT(0, 0, (step * 120) & 0xFFFFFFFF, 0x0800, 0, OUR_INPUT)
        _send(event)
        time.sleep(0.015)


# ---------------------------------------------------------------- keyboard

def _send(*events):
    batch = (INPUT * len(events))(*events)
    if user32.SendInput(len(events), batch, ctypes.sizeof(INPUT)) != len(events):
        raise InputBlocked


def _key_event(vk, up):
    # Games read scan codes, not virtual keys.
    raw = user32.MapVirtualKeyW(vk, 4)
    flags = 0x0008 | (0x0002 if up else 0) | (0x0001 if raw >> 8 or vk in EXTENDED else 0)
    event = INPUT(type=1)
    event.ki = KEYBDINPUT(vk, raw & 0xFF, flags, 0, OUR_INPUT)
    return event


def key_event(vk, down):
    if vk in (0x05, 0x06):  # mouse side buttons
        event = INPUT(type=0)
        event.mi = MOUSEINPUT(0, 0, vk - 4, 0x0080 if down else 0x0100, 0, OUR_INPUT)
    else:
        event = _key_event(vk, not down)
    note_sent(vk)
    _send(event)


def type_char(ch):
    if ch == "\n":
        ch = "\r"
    code = user32.VkKeyScanW(ch) if ord(ch) < 0x10000 else -1
    if code != -1 and not (code >> 8) & 6:
        shift, vk = (code >> 8) & 1, code & 0xFF
        note_sent(vk)
        events = [_key_event(vk, False), _key_event(vk, True)]
        if shift:
            events = [_key_event(0x10, False), *events, _key_event(0x10, True)]
        _send(*events)
        return
    raw = ch.encode("utf-16-le")
    for i in range(0, len(raw), 2):
        unit = int.from_bytes(raw[i:i + 2], "little")
        for flags in (0x0004, 0x0006):
            event = INPUT(type=1)
            event.ki = KEYBDINPUT(0, unit, flags, 0, OUR_INPUT)
            _send(event)


# ---------------------------------------------------------------- windows

def window_exe(hwnd):
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    handle = kernel32.OpenProcess(0x1000, False, pid.value)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buffer = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return os.path.basename(buffer.value)
        return ""
    finally:
        kernel32.CloseHandle(handle)


def is_our_window(hwnd):
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value == os.getpid()


def window_title(hwnd):
    length = user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def client_rect(hwnd):
    """The game's picture area on screen as (x, y, width, height)."""
    rect, origin = wintypes.RECT(), wintypes.POINT(0, 0)
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return None
    user32.ClientToScreen(hwnd, ctypes.byref(origin))
    return origin.x, origin.y, rect.right, rect.bottom


def list_windows():
    found = []

    def each(hwnd, _):
        if user32.IsWindowVisible(hwnd) and not is_our_window(hwnd):
            title = window_title(hwnd)
            if title and title != "Program Manager":
                found.append({"hwnd": hwnd, "title": title, "exe": window_exe(hwnd)})
        return True

    user32.EnumWindows(WNDENUMPROC(each), 0)
    return found


def find_window(wanted):
    """Find the game again by its program name, using the title to break ties."""
    if not wanted:
        return None
    exe, title = wanted.get("exe", "").lower(), wanted.get("title", "")
    matches = [w for w in list_windows()
               if (w["exe"].lower() == exe if exe else w["title"] == title)]
    if not matches:
        return None

    def score(w):
        rect = client_rect(w["hwnd"]) or (0, 0, 0, 0)
        return w["title"] == title, rect[2] * rect[3]

    return max(matches, key=score)["hwnd"]


def is_foreground(hwnd):
    return user32.GetForegroundWindow() == hwnd


def window_ok(hwnd):
    return bool(hwnd and user32.IsWindow(hwnd) and not user32.IsIconic(hwnd))


def window_exists(hwnd):
    return bool(hwnd and user32.IsWindow(hwnd))


def bring_to_front(hwnd):
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
    user32.SetForegroundWindow(hwnd)


def mouse_over_us():
    point = wintypes.POINT(*mouse_position())
    hwnd = user32.WindowFromPoint(point)
    return bool(hwnd) and is_our_window(hwnd)


def is_admin():
    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def restart_as_admin():
    if getattr(sys, "frozen", False):
        program, args = sys.executable, ""
    else:
        program, args = sys.executable, f'"{os.path.abspath(sys.argv[0])}"'
    return ctypes.windll.shell32.ShellExecuteW(None, "runas", program, args, os.getcwd(), 1) > 32


def play_sound(kind):
    import winsound
    if kind == "beep":
        winsound.Beep(1000, 200)
    else:
        winsound.MessageBeep(winsound.MB_ICONHAND if kind == "alert" else winsound.MB_OK)


# ---------------------------------------------------------------- hotkeys

def key_is_down(name):
    return bool(user32.GetAsyncKeyState(KEYS[name]) & 0x8000)


_sent = {}


def note_sent(vk):
    _sent[vk] = time.monotonic()


class Hotkeys(threading.Thread):
    """Watches for hotkeys without taking the key away from the game."""

    def __init__(self):
        super().__init__(daemon=True, name="hotkeys")
        self.bindings = {}
        self.stops = lambda name: False
        self.paused = False
        self._held = set()

    def set(self, bindings, stops=None):
        """bindings: {name: (keys, on_press, on_release or None)}
        stops(name) says whether that hotkey would stop something right now."""
        parsed = {}
        for name, (keys, press, release) in bindings.items():
            try:
                parsed[name] = (parse_keys(keys), press, release)
            except ValueError:
                continue
        self.stops = stops or (lambda name: False)
        self.bindings = parsed

    @staticmethod
    def _down(vk):
        return bool(user32.GetAsyncKeyState(vk) & 0x8000)

    def run(self):
        while True:
            time.sleep(0.008)
            for name, (codes, press, release) in list(self.bindings.items()):
                *mods, main = codes
                down = self._down(main) and all(self._down(m) for m in mods)
                if down and not mods and not self.stops(name):
                    # F6 alone shouldn't start on Ctrl+F6 or Alt+F6. Stopping has
                    # to work even while the game or a trigger holds Ctrl.
                    down = name in self._held or not any(self._down(m) for m in (0x11, 0x12, 0x5B))
                if down and name not in self._held:
                    self._held.add(name)
                    ours = time.monotonic() - _sent.get(main, -10) < 0.15
                    if not ours and not self.paused:
                        press()
                elif not down and name in self._held:
                    self._held.discard(name)
                    if release:
                        release()


# ---------------------------------------------------------------- recording

class Recorder:
    """Records keys and mouse with low-level hooks, only while recording."""

    MOUSE = {0x0201: ("down", "left"), 0x0202: ("up", "left"),
             0x0204: ("down", "right"), 0x0205: ("up", "right"),
             0x0207: ("down", "middle"), 0x0208: ("up", "middle")}

    def __init__(self, ignore_keys=()):
        self.events = []
        self.ignore = set(ignore_keys)
        self._start = 0.0
        self._last_move = 0.0
        self._keys_down = set()
        self._buttons_down = set()
        self._thread_id = None
        self._ready = threading.Event()
        self._error = None

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True, name="recorder")
        self._thread.start()
        self._ready.wait(2)
        if self._error:
            raise OSError(self._error)

    def stop(self):
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)
            self._thread.join(2)
        # Close anything still held, so playback can't leave a key stuck.
        t = self.events[-1]["t"] if self.events else 0
        for vk in self._keys_down:
            self.events.append({"t": t, "type": "keyup", "key": NAMES[vk]})
        for button in self._buttons_down:
            x, y = mouse_position()
            self.events.append({"t": t, "type": "up", "button": button, "x": x, "y": y})
        return self.events

    def _add(self, **event):
        self.events.append({"t": round(time.perf_counter() - self._start, 4), **event})

    def _on_key(self, code, wparam, lparam):
        if code == 0:
            info = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            vk = info.vkCode
            if info.dwExtraInfo != OUR_INPUT and vk in NAMES and vk not in self.ignore:
                if wparam in (0x0100, 0x0104):
                    if vk not in self._keys_down:  # skip auto-repeat
                        self._keys_down.add(vk)
                        self._add(type="keydown", key=NAMES[vk])
                elif vk in self._keys_down:
                    self._keys_down.discard(vk)
                    self._add(type="keyup", key=NAMES[vk])
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def _on_mouse(self, code, wparam, lparam):
        if code == 0:
            info = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            x, y = info.pt.x, info.pt.y
            if info.dwExtraInfo != OUR_INPUT:
                if wparam == 0x0200:
                    now = time.perf_counter()
                    if now - self._last_move > 0.012:
                        self._last_move = now
                        self._add(type="move", x=x, y=y)
                elif wparam in self.MOUSE:
                    kind, button = self.MOUSE[wparam]
                    if kind == "down":
                        self._buttons_down.add(button)
                        self._add(type=kind, button=button, x=x, y=y)
                    elif button in self._buttons_down:
                        self._buttons_down.discard(button)
                        self._add(type=kind, button=button, x=x, y=y)
                elif wparam == 0x020A:
                    amount = ctypes.c_short(info.mouseData >> 16).value
                    notches = round(amount / 120) or (1 if amount > 0 else -1)
                    self._add(type="wheel", amount=notches, x=x, y=y)
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def _run(self):
        self._thread_id = kernel32.GetCurrentThreadId()
        key_proc, mouse_proc = HOOKPROC(self._on_key), HOOKPROC(self._on_mouse)
        module = kernel32.GetModuleHandleW(None)
        self._start = time.perf_counter()
        hooks = [user32.SetWindowsHookExW(13, key_proc, module, 0),
                 user32.SetWindowsHookExW(14, mouse_proc, module, 0)]
        if not all(hooks):
            self._error = "Windows didn't allow recording."
        self._ready.set()
        msg = wintypes.MSG()
        while not self._error and user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass
        for hook in hooks:
            if hook:
                user32.UnhookWindowsHookEx(hook)
