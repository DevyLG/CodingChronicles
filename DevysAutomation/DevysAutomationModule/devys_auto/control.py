"""Starting, stopping and waiting."""

import atexit
import threading
import time

from . import keyboard, mouse

_stop_key = "f12"
_stop_codes = keyboard.parse(_stop_key)
_stop_pressed = threading.Event()
_running = True
_watching = False


class Stopped(SystemExit):
    """Ends the script quietly once the stop key has been pressed."""


def _release_everything():
    keyboard.release_all()
    mouse.release_all()


def _watch():
    while not _stop_pressed.is_set():
        if all(keyboard.is_code_down(code) for code in _stop_codes):
            _stop_pressed.set()
            _release_everything()
            print(f"\n[DevysAuto] {_stop_key.upper()} pressed, stopping.")
        time.sleep(0.01)


def _start_watching():
    global _watching
    if not _watching:
        _watching = True
        atexit.register(_release_everything)
        threading.Thread(target=_watch, daemon=True).start()
        print(f"[DevysAuto] Press {_stop_key.upper()} to stop.")


def check():
    """Every action calls this first, which is how the stop key ends a script."""
    _start_watching()
    if _stop_pressed.is_set():
        raise Stopped


def running() -> bool:
    """
    Use this for your main loop. It keeps going until you press the stop key (F12).

        while auto.running():
            auto.click(500, 300)
            auto.sleep(1)
    """
    _start_watching()
    return _running and not _stop_pressed.is_set()


def stop() -> None:
    """End the `while auto.running():` loop from inside your script."""
    global _running
    _running = False


def set_stop_key(key: str = "f12") -> None:
    """Use a different stop key. It's F12 unless you change it."""
    global _stop_key, _stop_codes
    codes = keyboard.parse(key)
    changed = codes != _stop_codes
    _stop_key, _stop_codes = key, codes
    if _watching and changed:
        print(f"[DevysAuto] Press {key.upper()} to stop.")
    _start_watching()


def sleep(seconds: float) -> None:
    """Wait this many seconds. The stop key cuts it short."""
    check()
    end = time.perf_counter() + seconds
    while (left := end - time.perf_counter()) > 0:
        # Short slices, so Ctrl+C works too.
        if _stop_pressed.wait(min(left, 0.05)):
            raise Stopped


def wait_until(test, timeout=10.0, interval=0.05):
    """
    Keep calling `test` until it gives back something true, and return that.
    Returns None if `timeout` seconds pass first. Use timeout=None to wait forever.
    """
    end = None if timeout is None else time.perf_counter() + timeout
    while True:
        check()
        result = test()
        if result:
            return result
        if end is not None and time.perf_counter() >= end:
            return None
        sleep(interval)


def wait_for_key(key: str) -> None:
    """Wait until you press a key. Good for starting a script once you're in the game."""
    codes = keyboard.parse(key)
    print(f"[DevysAuto] Press {key.upper()} to go.")
    wait_until(lambda: all(map(keyboard.is_code_down, codes)), timeout=None, interval=0.01)
    wait_until(lambda: not any(map(keyboard.is_code_down, codes)), timeout=None, interval=0.01)
