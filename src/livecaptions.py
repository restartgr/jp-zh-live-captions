"""Read the text of Windows 11 Live Captions (LiveCaptions.exe) through UI Automation.

All methods must be called from the one thread that created the reader.
"""
import ctypes
import subprocess
import time
from ctypes import wintypes as w

import uiautomation as auto

CLASS_NAME = "LiveCaptionsDesktopWindow"
TEXT_ID = "CaptionsTextBlock"
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x80
SW_MINIMIZE, SW_RESTORE = 6, 9

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.FindWindowW.restype = w.HWND
user32.FindWindowW.argtypes = [w.LPCWSTR, w.LPCWSTR]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.GetWindowLongPtrW.argtypes = [w.HWND, ctypes.c_int]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [w.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
user32.IsWindow.argtypes = [w.HWND]
user32.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
user32.MoveWindow.argtypes = [w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.BOOL]
user32.SetForegroundWindow.argtypes = [w.HWND]
user32.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]


class LiveCaptionsError(RuntimeError):
    pass


def find_window():
    return user32.FindWindowW(CLASS_NAME, None)


class Reader:
    def __init__(self):
        self.hwnd = None
        self.text_block = None
        self.launched = False

    def open(self, timeout=20):
        """Find the Live Captions window, starting LiveCaptions.exe if needed."""
        self.hwnd = find_window()
        if not self.hwnd:
            try:
                subprocess.Popen(["LiveCaptions.exe"], creationflags=subprocess.CREATE_NO_WINDOW)
            except OSError as exc:
                raise LiveCaptionsError(
                    "找不到系统「实时辅助字幕」(LiveCaptions.exe)。需要 Windows 11 22H2 或更新版本。") from exc
            self.launched = True
            deadline = time.monotonic() + timeout
            while not self.hwnd and time.monotonic() < deadline:
                time.sleep(0.2)
                self.hwnd = find_window()
            if not self.hwnd:
                raise LiveCaptionsError("实时辅助字幕没有启动成功，请按 Win+Ctrl+L 手动打开一次再试。")
        self.text_block = None
        self._fix_position()

    def alive(self):
        return bool(self.hwnd) and bool(user32.IsWindow(self.hwnd))

    def read(self):
        """Return the caption text, or None while the text area is not available yet."""
        if not self.alive():
            raise LiveCaptionsError("实时辅助字幕窗口被关闭了。")
        if self.text_block is None:
            window = auto.ControlFromHandle(self.hwnd)
            block = window.Control(AutomationId=TEXT_ID) if window else None
            if not block or not block.Exists(0, 0):
                return None
            self.text_block = block
        try:
            return self.text_block.Name or ""
        except Exception:
            self.text_block = None
            return None

    def _fix_position(self):
        # If the window is off-screen or tiny, it may stop rendering text.
        rect = w.RECT()
        if user32.GetWindowRect(self.hwnd, ctypes.byref(rect)):
            if rect.left < -1000 or rect.top < -1000 or rect.right - rect.left < 100 \
                    or rect.bottom - rect.top < 60:
                user32.MoveWindow(self.hwnd, 200, 200, 700, 200, True)

    def hide(self):
        if self.alive():
            style = user32.GetWindowLongPtrW(self.hwnd, GWL_EXSTYLE)
            user32.ShowWindow(self.hwnd, SW_MINIMIZE)
            user32.SetWindowLongPtrW(self.hwnd, GWL_EXSTYLE, style | WS_EX_TOOLWINDOW)

    def show(self):
        if self.alive():
            style = user32.GetWindowLongPtrW(self.hwnd, GWL_EXSTYLE)
            user32.SetWindowLongPtrW(self.hwnd, GWL_EXSTYLE, style & ~WS_EX_TOOLWINDOW)
            user32.ShowWindow(self.hwnd, SW_RESTORE)
            user32.SetForegroundWindow(self.hwnd)

    def close(self, quit=False):
        """Give the window back to the user; close Live Captions if we started it, or if quit."""
        if not self.alive():
            return
        if quit or self.launched:
            user32.PostMessageW(self.hwnd, 0x0010, 0, 0)  # WM_CLOSE
            deadline = time.monotonic() + 1.5
            while self.alive() and time.monotonic() < deadline:
                time.sleep(0.1)
            if self.alive():
                try:
                    subprocess.run(["taskkill", "/IM", "LiveCaptions.exe", "/F"], capture_output=True,
                                   creationflags=subprocess.CREATE_NO_WINDOW, timeout=3)
                except (OSError, subprocess.SubprocessError):
                    pass
            if not self.alive():
                return
        style = user32.GetWindowLongPtrW(self.hwnd, GWL_EXSTYLE)
        user32.SetWindowLongPtrW(self.hwnd, GWL_EXSTYLE, style & ~WS_EX_TOOLWINDOW)
        user32.ShowWindow(self.hwnd, SW_RESTORE)
