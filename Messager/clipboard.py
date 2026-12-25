"""The Windows clipboard, so copy and paste work in every kind of terminal window."""
import os
import time

if os.name == "nt":
    import ctypes
    from ctypes import wintypes as w

    UNICODE_TEXT, MOVEABLE = 13, 2
    user = ctypes.WinDLL("user32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    for function, result, arguments in (
        (user.OpenClipboard, w.BOOL, [w.HWND]),
        (user.CloseClipboard, w.BOOL, []),
        (user.EmptyClipboard, w.BOOL, []),
        (user.GetClipboardData, w.HANDLE, [w.UINT]),
        (user.SetClipboardData, w.HANDLE, [w.UINT, w.HANDLE]),
        (kernel.GlobalAlloc, w.HGLOBAL, [w.UINT, ctypes.c_size_t]),
        (kernel.GlobalLock, w.LPVOID, [w.HGLOBAL]),
        (kernel.GlobalUnlock, w.BOOL, [w.HGLOBAL]),
        (kernel.GlobalFree, w.HGLOBAL, [w.HGLOBAL]),
    ):
        function.restype, function.argtypes = result, arguments

    def _open():
        for _ in range(10):  # another program may be holding it for a moment
            if user.OpenClipboard(None):
                return True
            time.sleep(0.02)
        return False

    def copy(text):
        """Returns True once the text is on the clipboard."""
        data = text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-16-le", "replace") + b"\0\0"
        if not _open():
            return False
        try:
            user.EmptyClipboard()
            handle = kernel.GlobalAlloc(MOVEABLE, len(data))
            spot = handle and kernel.GlobalLock(handle)
            if not spot:
                return False
            ctypes.memmove(spot, data, len(data))
            kernel.GlobalUnlock(handle)
            if not user.SetClipboardData(UNICODE_TEXT, handle):
                kernel.GlobalFree(handle)
                return False
            return True
        finally:
            user.CloseClipboard()

    def paste():
        """The text on the clipboard, or None if it can't be read."""
        if not _open():
            return None
        try:
            handle = user.GetClipboardData(UNICODE_TEXT)
            spot = handle and kernel.GlobalLock(handle)
            if not spot:
                return ""
            try:
                return ctypes.wstring_at(spot).replace("\r\n", "\n")
            finally:
                kernel.GlobalUnlock(handle)
        finally:
            user.CloseClipboard()
else:
    def copy(text):
        return False

    def paste():
        return None
