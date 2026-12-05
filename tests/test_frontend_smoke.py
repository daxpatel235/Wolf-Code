"""
Loads the built UI (Web/) in headless Chrome/Edge with the browser mock of the Python bridge
(?mock=demo opens a sample project and runs a debug), then checks the rendered DOM.
Catches JS errors and blank-window problems without starting the desktop app.

The UI must be built first (cd frontend && npm run build); CI does that before the tests.
The browser is taken from $BROWSER_BIN, else Edge/Chrome/Chromium in the usual places.
"""
import functools
import http.server
import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "Web"


def find_browser():
    candidates = [os.environ.get("BROWSER_BIN")]
    candidates += [shutil.which(n) for n in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "msedge", "chrome")]
    candidates += [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    ]
    return next((c for c in candidates if c and os.path.exists(c)), None)


@pytest.fixture(scope="module")
def server():
    """Serves Web/ over HTTP, like pywebview does (ES modules and workers don't load from file://)."""
    if not (WEB / "index.html").exists():
        pytest.skip("UI not built: run `npm run build` in frontend/")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(WEB))
    handler.log_message = lambda *a, **k: None
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def render(browser, url):
    with tempfile.TemporaryDirectory() as tmp:
        result = subprocess.run(
            [browser, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run",
             f"--user-data-dir={Path(tmp) / 'profile'}", "--window-size=1440,900",
             "--virtual-time-budget=12000", "--dump-dom", url],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
        )
    return result.stdout


@pytest.fixture(scope="module")
def browser():
    b = find_browser()
    if not b:
        pytest.skip("no Chrome/Edge/Chromium found (set BROWSER_BIN)")
    return b


def body_attr(dom, name):
    m = re.search(rf'<body[^>]*\sdata-{name}="([^"]*)"', dom)
    return m.group(1) if m else None


def test_demo_session_renders_without_errors(server, browser):
    dom = render(browser, f"{server}/index.html?mock=demo")
    assert body_attr(dom, "booted") == "1", f"the app did not finish starting.\n{dom[-3000:]}"
    assert body_attr(dom, "ui-errors") is None, f"UI errors: {body_attr(dom, 'ui-error-text')}"
    # workbench parts
    for text in ("Explorer", "shop-api", "Agent", "Problems", "Output"):
        assert text in dom, f"missing '{text}'"
    # the debug run produced a reviewable fix, shown side by side in Monaco's diff editor
    assert "monaco-diff-editor" in dom
    assert "Proposed fix" in dom and "Current code" in dom
    assert "Accept all" in dom and "Reject" in dom
    assert "Resource leak" in dom and "ZeroDivisionError" in dom


def test_debug_asks_before_running_a_projects_tests(server, browser):
    dom = render(browser, f"{server}/index.html?mock=demo&show=permission")
    assert body_attr(dom, "ui-errors") is None, f"UI errors: {body_attr(dom, 'ui-error-text')}"
    assert "Run this project's tests?" in dom or "Run this project&#39;s tests?" in dom
    assert "Run tests" in dom and "Check without running" in dom
    assert "Proposed fix" not in dom  # no debug result (and no diff) before the answer


def test_idle_local_model_notice(server, browser):
    dom = render(browser, f"{server}/index.html?mock=demo&show=idle")
    assert body_attr(dom, "ui-errors") is None, f"UI errors: {body_attr(dom, 'ui-error-text')}"
    assert "A local model is idle" in dom and "qwen2.5-coder:7b (unused for 12 min)" in dom
    assert "Unload" in dom and "Keep loaded" in dom


def test_model_loading_progress_is_shown(server, browser):
    dom = render(browser, f"{server}/index.html?mock=demo&show=loading")
    assert body_attr(dom, "ui-errors") is None, f"UI errors: {body_attr(dom, 'ui-error-text')}"
    assert 'data-model-loading="qwen2.5-coder:7b"' in dom and "Loading qwen2.5-coder:7b" in dom
    assert "42%" in dom and "Reading the model into memory: 2.0 GB of 4.7 GB" in dom


def test_first_launch_without_ollama_offers_to_install_it(server, browser):
    dom = render(browser, f"{server}/index.html?mock&show=setup")
    assert body_attr(dom, "ui-errors") is None, f"UI errors: {body_attr(dom, 'ui-error-text')}"
    assert "data-setup" in dom and "Set up Wolf Code" in dom
    assert "Run AI on this computer" in dom and "Install Ollama" in dom and "2.0 GB download" in dom
    assert "no admin needed" in dom and "Use a cloud model with my API key" in dom and "Skip for now" in dom


def test_setup_shows_the_ollama_download_progress(server, browser):
    dom = render(browser, f"{server}/index.html?mock&show=setup-installing")
    assert body_attr(dom, "ui-errors") is None, f"UI errors: {body_attr(dom, 'ui-error-text')}"
    assert 'data-setup-job="install"' in dom and "Installing Ollama v0.40.21" in dom
    assert "710 MB of 2.0 GB" in dom and "35%" in dom and "Cancel" in dom


def test_setup_suggests_models_that_fit_this_pc(server, browser):
    dom = render(browser, f"{server}/index.html?mock&show=setup-model")
    assert body_attr(dom, "ui-errors") is None, f"UI errors: {body_attr(dom, 'ui-error-text')}"
    assert "Recommended for this computer" in dom and "Best fast pick" in dom
    assert "qwen3:4b" in dom and "Download" in dom
    assert "devstral:24b" not in dom  # too big for this PC: not offered


def test_settings_show_providers_and_hardware(server, browser):
    dom = render(browser, f"{server}/index.html?mock=demo&show=settings-models")
    assert body_attr(dom, "ui-errors") is None, body_attr(dom, "ui-error-text")
    for name in ("Anthropic", "OpenAI", "Google Gemini", "Groq", "OpenRouter", "DeepSeek", "Mistral", "xAI", "Ollama"):
        assert name in dom, f"provider {name} not listed"
    dom = render(browser, f"{server}/index.html?mock=demo&show=settings-local")
    assert body_attr(dom, "ui-errors") is None, body_attr(dom, "ui-error-text")
    assert "RTX 2050" in dom and "qwen2.5-coder:3b" in dom and "Best fast pick" in dom
    # models found on the PC, from any app, with the action that makes each usable
    assert "Models on this PC" in dom
    assert "Phi-4-mini-instruct-Q4_K_M" in dom and "Add to Ollama" in dom and "Scan whole PC" in dom


def test_hardware_panel_shows_live_gpu_details(server, browser):
    dom = render(browser, f"{server}/index.html?mock&panel=hardware")
    assert body_attr(dom, "ui-errors") is None, body_attr(dom, "ui-error-text")
    assert "RTX 2050 · 4 GB" in dom  # status bar: just the GPU and its memory
    for text in ("GPU load", "VRAM", "Memory bandwidth", "112 GB/s", "64-bit", "CUDA cores", "Compute capability",
                 "PCIe link", "Loaded in Ollama", "100% GPU", "Active model", "Context window"):
        assert text in dom, f"missing '{text}'"


def test_light_theme_applies(server, browser):
    dom = render(browser, f"{server}/index.html?mock=demo&show=welcome&theme=light")
    assert re.search(r'<html[^>]*data-theme="light"', dom)
    assert "Ready to debug" in dom
