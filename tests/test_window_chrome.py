"""Window controls of the frameless Windows window (backend/window_chrome.py)."""
import sys

import pytest

from backend import window_chrome
from backend.window_chrome import WindowChrome

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="frameless window is Windows only")


def test_find_own_window_ignores_other_processes():
    # Explorer keeps a same-titled 'TabProxyWindow'; only this process's windows may match.
    assert window_chrome.find_own_window("Wolf Code test window that does not exist") == 0


def test_taskbar_identity_matches_the_installer_shortcuts():
    """The window's AppUserModelID must match the shortcuts', or the taskbar shows it as Python."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    assert Path(window_chrome.ICON_FILE).is_file()
    app_id = window_chrome.APP_USER_MODEL_ID
    assert f'AppUserModelID: "{app_id}"' in (root / "packaging" / "WolfCode.iss").read_text(encoding="utf-8")
    assert f'Value="{app_id}"' in (root / "packaging" / "WolfCode.wxs").read_text(encoding="utf-8")


def test_starts_maximized_and_restores_inside_the_screen(monkeypatch):
    chrome = WindowChrome()
    chrome.hwnd = 1
    moves = []
    monkeypatch.setattr(chrome, "_work_area", lambda: (0, 0, 1920, 1032))
    monkeypatch.setattr(chrome, "_move", lambda *r: moves.append(r))
    monkeypatch.setattr(chrome, "_rect", lambda: (0, 0, 1920, 1032))
    monkeypatch.setattr(chrome, "_frame_style", lambda: None)

    chrome._start_maximized()
    assert chrome.maximized and moves[-1] == (0, 0, 1920, 1032)

    assert chrome.toggle_maximize() is False  # restore: centred, 80% of the screen
    x, y, w, h = moves[-1]
    assert (w, h) == (1536, 825) and x + w <= 1920 and y + h <= 1032

    assert chrome.toggle_maximize() is True
    assert moves[-1] == (0, 0, 1920, 1032)
