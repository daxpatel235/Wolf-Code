"""
Window controls for the frameless window on Windows.

The app draws its own title bar (logo, menus, window buttons). A frameless WinForms window has
no native resize border or maximize, so those are done here with Win32: the UI's edge handles call
set_bounds(), and maximize fills the monitor's work area (the taskbar stays visible).
On macOS and Linux the native window frame is kept and none of this is used.
"""
import ctypes
import os
import sys

FRAMELESS = sys.platform == "win32"

# The app's identity in the Windows taskbar. Without it, a run from source shows up as Python
# (pythonw.exe's icon, grouped with other Python windows). The installers' shortcuts use the same ID.
APP_USER_MODEL_ID = "DaxPatel.WolfCode"
_ICONS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "packaging", "icons")
ICON_FILE = os.path.join(_ICONS, "wolfcode.ico" if sys.platform == "win32" else "wolfcode-256.png")


def window_icon():
    """The W logo for the window when running from source (otherwise the window shows Python's
    icon). Installed builds return None: WolfCode.exe / the .app / the .desktop entry carry the icon."""
    return None if getattr(sys, "frozen", False) or not os.path.isfile(ICON_FILE) else ICON_FILE


def set_app_identity():
    """Call before the window is created: the taskbar then shows Wolf Code, not Python."""
    if FRAMELESS:
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
        except (AttributeError, OSError):
            pass

if FRAMELESS:
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    dwmapi = ctypes.windll.dwmapi

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    SWP_NOZORDER, SWP_NOACTIVATE = 0x0004, 0x0010
    MONITOR_DEFAULTTONEAREST = 2


def find_own_window(title):
    """This process's visible top-level window with the given title. A plain FindWindow(title) is not
    enough: Windows' shell keeps a 'TabProxyWindow' with the same title in explorer.exe, and moving
    that one does nothing to the app."""
    if not FRAMELESS:
        return 0
    own_pid = ctypes.windll.kernel32.GetCurrentProcessId()
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def check(hwnd, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == own_pid and user32.IsWindowVisible(hwnd):
            text = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, text, 512)
            if text.value == title:
                found.append(hwnd)
                return False
        return True

    user32.EnumWindows(check, 0)
    return int(found[0]) if found else 0


class WindowChrome:
    MIN_W, MIN_H = 1000, 640

    def __init__(self):
        self.hwnd = 0
        self.maximized = False
        self._restore = None  # (x, y, w, h) before maximizing

    def attach(self, window, title):
        """Finds the native window handle once the window exists, rounds its corners (Windows 11)
        and makes sure the window fits on the screen. Safe to call more than once."""
        if not FRAMELESS or self.hwnd:
            return
        try:
            self.hwnd = int(window.native.Handle.ToInt64())
        except Exception:  # WinForms refuses Handle off its UI thread
            self.hwnd = find_own_window(title)
        if self.hwnd:
            self._start_maximized()

    def _set_dwm(self, attribute, value):
        val = ctypes.c_uint(value)
        dwmapi.DwmSetWindowAttribute(self.hwnd, attribute, ctypes.byref(val), ctypes.sizeof(val))

    def _frame_style(self):
        """Windows 11 look: rounded corners and a thin border when floating; square and borderless
        when maximized, so the window meets the screen edges exactly."""
        DWMWA_WINDOW_CORNER_PREFERENCE, DWMWA_BORDER_COLOR = 33, 34
        DWMWCP_DONOTROUND, DWMWCP_ROUND = 1, 2
        DWMWA_COLOR_NONE, DWMWA_COLOR_DEFAULT = 0xFFFFFFFE, 0xFFFFFFFF
        self._set_dwm(DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_DONOTROUND if self.maximized else DWMWCP_ROUND)
        self._set_dwm(DWMWA_BORDER_COLOR, DWMWA_COLOR_NONE if self.maximized else DWMWA_COLOR_DEFAULT)

    def _work_area(self):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        monitor = user32.MonitorFromWindow(self.hwnd, MONITOR_DEFAULTTONEAREST)
        user32.GetMonitorInfoW(monitor, ctypes.byref(info))
        work = info.rcWork
        return work.left, work.top, work.right - work.left, work.bottom - work.top

    def _start_maximized(self):
        """The app opens filling the screen (taskbar stays visible). Restore goes to a centred window
        80% of the screen, never bigger than the screen so the window buttons stay reachable."""
        wx, wy, ww, wh = self._work_area()
        w, h = max(self.MIN_W, ww * 4 // 5), max(self.MIN_H, wh * 4 // 5)
        self._restore = (wx + (ww - w) // 2, wy + (wh - h) // 2, w, h)
        self._move(wx, wy, ww, wh)
        self.maximized = True
        self._frame_style()

    def _rect(self):
        r = wintypes.RECT()
        user32.GetWindowRect(self.hwnd, ctypes.byref(r))
        return r.left, r.top, r.right - r.left, r.bottom - r.top

    def _move(self, x, y, w, h):
        user32.SetWindowPos(self.hwnd, 0, int(x), int(y), int(w), int(h), SWP_NOZORDER | SWP_NOACTIVATE)

    def set_bounds(self, x, y, w, h):
        """Resize from the UI's edge handles. Values are physical pixels."""
        if not self.hwnd:
            return False
        if self.maximized:
            self.maximized = False
            self._frame_style()
        self._move(x, y, max(self.MIN_W, w), max(self.MIN_H, h))
        return True

    def toggle_maximize(self):
        if not self.hwnd:
            return self.maximized
        if self.maximized and self._restore:
            self._move(*self._restore)
            self.maximized = False
        else:
            self._restore = self._rect()
            self._move(*self._work_area())
            self.maximized = True
        self._frame_style()
        return self.maximized
