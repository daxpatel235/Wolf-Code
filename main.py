import importlib
import json
import logging
import os
import sys
import tempfile
import traceback
from logging.handlers import RotatingFileHandler

import webview

from backend.bridge import ApiBridge
from backend.config import app_data_dir
from backend.version import APP_NAME, __version__
from backend.window_chrome import FRAMELESS, set_app_identity, window_icon

log = logging.getLogger("wolfcode")
WINDOW_TITLE = "Wolf Code"  # taskbar / Alt+Tab name

# pywebview backend per platform. Windows needs WebView2 (Edge): without it pywebview could fall back
# to an engine that can't run the modern UI and the window would stay blank.
GUI_BY_PLATFORM = {"win32": "edgechromium", "darwin": "cocoa", "linux": "qt"}

# Modules a packaged build must contain to open its window, per platform.
SELF_TEST_MODULES = {
    "win32": ["webview.platforms.winforms", "webview.platforms.edgechromium"],
    "darwin": ["webview.platforms.cocoa"],
    # Import Qt WebEngine directly first: pywebview hides its import error behind a PyQt5 fallback.
    "linux": ["PyQt6.QtWebEngineWidgets", "webview.platforms.qt"],
}


def configure_linux_webengine():
    """
    Ubuntu 24.04+ blocks unprivileged user namespaces with AppArmor, which Qt WebEngine's
    (Chromium's) sandbox needs; the web view then crashes and the window stays blank.
    In that case only, run without the Chromium sandbox. The app only shows its own local UI.
    """
    if not sys.platform.startswith("linux") or "QTWEBENGINE_DISABLE_SANDBOX" in os.environ:
        return
    try:
        with open("/proc/sys/kernel/apparmor_restrict_unprivileged_userns", encoding="ascii") as f:
            restricted = f.read().strip() == "1"
    except OSError:
        restricted = False
    if restricted:
        os.environ["QTWEBENGINE_DISABLE_SANDBOX"] = "1"
        log.info("AppArmor restricts user namespaces; Qt WebEngine sandbox disabled")


def setup_logging():
    """Logs go to %APPDATA%\\WolfCode\\wolfcode.log so problems in the windowed .exe can be diagnosed."""
    try:
        handler = RotatingFileHandler(os.path.join(app_data_dir(), "wolfcode.log"),
                                      maxBytes=1_000_000, backupCount=2, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logging.basicConfig(level=logging.INFO, handlers=[handler])
    except OSError:
        logging.basicConfig(level=logging.INFO)


def show_fatal_error(message):
    """The .exe has no console, so startup errors are shown in a message box."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, message, APP_NAME, 0x10)
            return
        except Exception:
            pass
    print(message, file=sys.stderr)


def get_resource_path(relative_path):
    """Absolute path to a bundled resource, for both source runs and PyInstaller builds."""
    base_path = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_path, relative_path)


class WolfCodeApp:
    def __init__(self):
        self.api = ApiBridge()
        self.window = None

    def _background(self):
        """Window colour before the UI paints, matching the theme so there's no flash."""
        theme = self.api.get_settings().get("theme", "system")
        if theme == "system" and sys.platform == "win32":
            try:
                import winreg
                key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                     r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
                theme = "light" if winreg.QueryValueEx(key, "AppsUseLightTheme")[0] else "dark"
            except OSError:
                theme = "dark"
        return "#ffffff" if theme == "light" else "#0f1015"

    def on_drop(self, event):
        """Files/folders dropped anywhere on the window are added to the queue."""
        try:
            files = (event.get("dataTransfer") or {}).get("files") or []
            paths = [f.get("pywebviewFullPath") for f in files if f.get("pywebviewFullPath")]
            valid_files = self.api.files_from_paths(paths)
            if valid_files:
                # json.dumps keeps Windows backslashes valid inside the JS call
                self.window.evaluate_js(f"handleFolderFiles({json.dumps(valid_files)})")
            elif paths:
                self.window.evaluate_js("showToast('No supported code files in the dropped items', 'warning')")
        except Exception:
            log.exception("Drop handling failed")

    def bind_events(self, window):
        """Runs once the window is up. Drag & drop is optional; failure here must not stop the app."""
        try:
            self.api.attach_window(WINDOW_TITLE)
        except Exception:
            log.exception("Could not set up the custom title bar")
        try:
            from webview.dom import DOMEventHandler

            def ignore(_event):
                pass

            # prevent_default on dragover/drop stops WebView2 from navigating to the dropped file
            window.dom.document.events.dragover += DOMEventHandler(ignore, True, True, debounce=500)
            window.dom.document.events.drop += DOMEventHandler(self.on_drop, True, True)
        except Exception:
            log.exception("Could not enable drag & drop")

    def run(self):
        html_path = get_resource_path(os.path.join("Web", "index.html"))
        if not os.path.exists(html_path):
            raise FileNotFoundError(
                f"UI files are missing: {html_path}\n"
                "Build the UI first: cd frontend && npm install && npm run build")

        # A local path (not file://) makes pywebview serve Web/ over its built-in HTTP server,
        # which the UI's ES modules and the editor's web worker need.
        # On Windows the app draws its own title bar (logo, menus, window buttons): see
        # backend/window_chrome.py. Elements with the class pywebview-drag-region move the window.
        webview.settings["DRAG_REGION_DIRECT_TARGET_ONLY"] = True
        set_app_identity()  # taskbar: Wolf Code with its own icon, not "Python"
        # For troubleshooting the UI: WOLF_DEBUG_PORT=9222 exposes the page to Chrome DevTools.
        debug_port = os.environ.get("WOLF_DEBUG_PORT", "").strip()
        if debug_port.isdigit():
            webview.settings["REMOTE_DEBUGGING_PORT"] = int(debug_port)
        self.window = webview.create_window(
            title=WINDOW_TITLE,
            url=html_path,
            js_api=self.api,
            width=1440,
            height=900,
            min_size=(1000, 640),
            background_color=self._background(),
            resizable=True,
            frameless=FRAMELESS,
            easy_drag=False,
            shadow=True,
        )
        self.api.set_window(self.window)

        webview.start(self.bind_events, self.window, gui=GUI_BY_PLATFORM.get(sys.platform), debug=False,
                      icon=window_icon())
        # The window is closed: let go of the local models this session loaded.
        try:
            self.api.shutdown()
        except Exception:
            log.exception("Unloading models on exit failed")


def self_test(report_path=None, check_gui=True):
    """
    Checks a build without opening a window: the bundled UI files, the backend, and the
    platform's web engine modules. Used by CI on every installer. Returns an exit code.
    """
    problems = []
    if not os.path.exists(get_resource_path(os.path.join("Web", "index.html"))):
        problems.append("missing bundled file Web/index.html")
    assets = get_resource_path(os.path.join("Web", "assets"))
    if not (os.path.isdir(assets) and any(n.endswith(".js") for n in os.listdir(assets))):
        problems.append("missing bundled UI scripts in Web/assets")

    # Use a throwaway profile so the test never touches real settings.
    os.environ["APPDATA"] = tempfile.mkdtemp(prefix="wolfcode-selftest-")
    try:
        bridge = ApiBridge()
        if bridge.get_version() != __version__:
            problems.append("bridge reports the wrong version")
        # Imported lazily by the app, so check they were bundled (zstandard: unpacking Ollama on Linux).
        for module in ("anthropic", "openai", "zstandard"):
            importlib.import_module(module)
    except Exception as e:
        problems.append(f"backend: {e!r}")

    if check_gui:
        for module in SELF_TEST_MODULES.get(sys.platform, []):
            try:
                importlib.import_module(module)
            except Exception as e:
                problems.append(f"{module}: {e!r}")

    report = f"{APP_NAME} {__version__} self-test: " + (
        "OK" if not problems else "FAILED\n" + "\n".join(f"- {p}" for p in problems))
    if report_path:
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(report + "\n")
    if sys.stdout:  # None in the windowed Windows build
        print(report)
    return 0 if not problems else 1


def main():
    if "--self-test" in sys.argv:
        args = sys.argv[sys.argv.index("--self-test") + 1:]
        sys.exit(self_test(args[0] if args else None))

    setup_logging()
    log.info("Starting %s %s", APP_NAME, __version__)
    configure_linux_webengine()
    try:
        WolfCodeApp().run()
    except Exception as e:
        log.error("Fatal error:\n%s", traceback.format_exc())
        hint = ""
        if sys.platform == "win32" and ("webview2" in str(e).lower() or "edgechromium" in str(e).lower()):
            hint = "\n\nInstall the Microsoft Edge WebView2 Runtime and try again."
        show_fatal_error(f"{APP_NAME} could not start.\n\n{e}{hint}\n\n"
                         f"Details: {os.path.join(app_data_dir(), 'wolfcode.log')}")
        sys.exit(1)


if __name__ == "__main__":
    main()
