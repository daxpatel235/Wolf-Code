"""
Renders the README banner and the GitHub social preview from the logo (packaging/icons/wolfcode.svg):
  docs/banner.png          1280x320  (top of README.md)
  docs/social-preview.png  1280x640  (GitHub repo > Settings > Social preview)

Needs Chrome, Edge or Chromium (set BROWSER_BIN to choose one). Run after changing the logo:
  python scripts/make_icons.py && python scripts/make_banner.py
"""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"

PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>
  html, body {{ margin: 0; width: {w}px; height: {h}px; overflow: hidden; }}
  body {{ display: flex; align-items: center; justify-content: center; gap: {gap}px;
         background: radial-gradient(circle at 18% 30%, #2e1f5e 0%, transparent 55%),
                     radial-gradient(circle at 85% 80%, #3b1d5c 0%, transparent 50%), #0f0e17;
         font-family: "Segoe UI Variable Display", "Segoe UI", "SF Pro Display", Inter, system-ui, sans-serif; color: #fff; }}
  .logo {{ width: {logo}px; height: {logo}px; filter: drop-shadow(0 10px 40px rgba(124, 58, 237, .55)); }}
  h1 {{ margin: 0; font-size: {title}px; font-weight: 800; letter-spacing: -0.02em; line-height: 1; }}
  h1 span {{ background: linear-gradient(90deg, #a5b4fc, #e879f9); -webkit-background-clip: text; color: transparent; }}
  p {{ margin: {pgap}px 0 0; font-size: {tag}px; color: #c4c2d6; font-weight: 500; }}
  .chips {{ margin-top: {cgap}px; display: {chips}; gap: 10px; }}
  .chips b {{ font-weight: 600; font-size: 17px; color: #ddd6fe; border: 1px solid #4c3d7a; background: #1c1830;
             padding: 6px 14px; border-radius: 999px; }}
</style></head><body>
  <img class="logo" src="data:image/svg+xml;base64,{svg}">
  <div>
    <h1>Wolf <span>Code</span></h1>
    <p>Find and fix bugs with local LLMs. Any model, any GPU.</p>
    <div class="chips"><b>Ollama &amp; LM Studio</b><b>Runs offline</b><b>Debug agent</b><b>Runs your tests</b></div>
  </div>
</body></html>"""

LAYOUTS = {
    "banner.png": dict(w=1280, h=320, gap=40, logo=200, title=84, tag=28, pgap=14, cgap=0, chips="none"),
    "social-preview.png": dict(w=1280, h=640, gap=56, logo=280, title=112, tag=34, pgap=18, cgap=30, chips="flex"),
}


def find_browser():
    names = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "msedge", "chrome")
    candidates = [os.environ.get("BROWSER_BIN")] + [shutil.which(n) for n in names] + [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]
    found = next((c for c in candidates if c and os.path.exists(c)), None)
    if not found:
        raise SystemExit("No Chrome/Edge/Chromium found (set BROWSER_BIN)")
    return found


def main():
    import base64
    svg = base64.b64encode((ROOT / "packaging" / "icons" / "wolfcode.svg").read_bytes()).decode()
    DOCS.mkdir(exist_ok=True)
    browser = find_browser()
    with tempfile.TemporaryDirectory() as tmp:
        for name, layout in LAYOUTS.items():
            page = Path(tmp) / f"{name}.html"
            page.write_text(PAGE.format(svg=svg, **layout), encoding="utf-8")
            out = DOCS / name
            subprocess.run([browser, "--headless=new", "--disable-gpu", "--no-first-run", "--hide-scrollbars",
                            f"--user-data-dir={Path(tmp) / 'profile'}", f"--window-size={layout['w']},{layout['h']}",
                            f"--screenshot={out}", page.as_uri()], capture_output=True, timeout=120)
            if not out.exists():
                raise SystemExit(f"the browser did not write {out}")
            print(f"wrote {out}")


if __name__ == "__main__":
    main()
