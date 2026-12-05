# Wolf Code: developer guide

How Wolf Code is built, how to run and test it from source, and how installers and releases are made.
If you only want to use Wolf Code, download it from the
[Releases page](https://github.com/daxpatel235/Wolf-Code/releases/latest) and see the [README](README.md).

## Architecture

Wolf Code is a Python desktop app with a web UI in a native window:

```
main.py                    starts the window (pywebview) and loads Web/index.html
  │
  ├─ Web/                  the built UI (generated from frontend/, not edited by hand)
  │    React 19 + TypeScript + Monaco editor + Tailwind, bundled by Vite
  │
  └─ backend/bridge.py     ApiBridge: every method is callable from the UI as window.pywebview.api.<name>()
       ├─ agent.py         the debug agent: review → check → run tests in a sandbox → repair failing tests
       ├─ ai_service.py    analysis and follow-up questions for any provider; splits large files into chunks
       ├─ providers.py     cloud providers (bring your own key) and local OpenAI-compatible servers
       ├─ local_models.py  finds models already on the computer (Ollama, LM Studio, GGUF files, …)
       ├─ model_profile.py context size, chunk size and parallel requests for the model + machine
       ├─ hardware.py      GPU / Apple silicon / CPU detection, live usage, model recommendations
       ├─ model_sessions.py local models this app loaded: unloaded on exit, offered for unloading when idle
       ├─ model_loading.py shows a model loading: progress from the runner's read bytes, then GPU/RAM split
       ├─ ai_setup.py      first-launch setup: installs Ollama (checksum-verified), downloads models (/api/pull)
       ├─ verify.py        checks a proposed fix (syntax, tests) before the user sees it
       ├─ units.py         splits Python into functions so one function is rewritten at a time
       ├─ diffing.py       turns (original, fixed) into hunks and applies the accepted ones
       ├─ storage.py       backups for undo, analysis cache
       ├─ git_tools.py     changed files, fixes branch (degrades gracefully without git)
       ├─ file_manager.py  loading files and folders
       ├─ config.py        settings and the app-data folder
       └─ window_chrome.py the custom title bar on Windows
```

The UI never talks to the network or the file system directly: everything goes through `ApiBridge`.
API keys stay in the backend (`config.py`) and are never sent to the UI.

### Security model

- **Local only.** pywebview serves `Web/` from a server bound to `127.0.0.1`; the bridge is not reachable
  over HTTP. Model output is rendered as text by `Markdown.tsx` (no HTML), so an answer can't inject script.
- **Private app data.** `config.app_data_dir()` is `0700` and `atomic_write_json()` writes `0600` files on
  macOS/Linux: settings hold API keys, and `backups/` holds copies of the user's code.
- **Debug runs code.** `verify.Sandbox` is a temporary *copy* of the project, not an isolation boundary:
  pytest, the project's own `.venv` Python and model-written fixes run with the user's permissions and
  environment. The copy protects the user's files only: `Sandbox.write()` replaces symlinks inside the
  copy before writing, so a fix can never write through a link into a real file. Keep it that way, and
  keep tests out of anything that runs without the user clicking Debug.
- **Asked per folder.** A project's tests (and its `.venv` Python) run only in folders where the user
  answered **Run tests** (`Settings.test_choice()`); otherwise `DebugAgent` stops before `find_test_runner`.
- **Installing Ollama.** `ai_setup` pins one release (the tag `releases/latest` redirects to) and checks
  every file against that release's `sha256sum.txt` before running or unpacking it. Linux archives are
  unpacked with tarfile's `data` filter (nothing outside `~/.local`, no links pointing out). On macOS the
  app must also pass `codesign --verify` and `spctl --assess`. It downloads only when the user clicks.
- `WOLF_DEBUG_PORT` exposes the page, and with it the bridge, to local DevTools: development only.

### What differs per platform

The Python backend and the UI are the same on every OS. Only the window shell and packaging differ:

| | Windows | macOS | Linux |
|---|---|---|---|
| Web engine (pywebview GUI) | Edge WebView2 (`edgechromium`) | WebKit (`cocoa`) | Qt WebEngine (`qt`, PyQt6, bundled) |
| Window | Frameless, custom title bar (`window_chrome.py`) | Native | Native |
| Installers | `x64-setup.exe` (Inno Setup, per user), `.msi` (WiX, per machine) | `.dmg` per architecture, ad-hoc signed | `.deb`, `.rpm` (fpm), `.AppImage` |
| App data | `%APPDATA%\WolfCode` | `~/.config/WolfCode` | `~/.config/WolfCode` |
| GPU detection | NVML, registry/WMI for AMD/Intel | Apple silicon via `sysctl` / `ioreg` | NVML, sysfs for AMD |
| Model load progress | runner's read bytes (`GetProcessIoCounters`) | elapsed time only | runner's read bytes (`/proc/<pid>/io`) |

On Windows, every program Wolf Code starts must pass `CREATE_NO_WINDOW`, or the user sees a console
window flash up. Background servers use `local_models.SERVER_FLAGS`, never `DETACHED_PROCESS`: a
server without a console makes each console program it starts (Ollama's runners) open a visible one.

On Linux, `main.py` turns off the Chromium sandbox only when AppArmor blocks unprivileged user
namespaces (Ubuntu 24.04+), which would otherwise leave the window blank.

## Repository layout

| Path | What it is |
|---|---|
| `main.py` | Entry point, window setup, `--self-test` |
| `backend/` | Python backend (see above). The version is in `backend/version.py` |
| `frontend/` | UI source: `src/components/` (panels), `src/lib/bridge.ts` (calls into Python), `src/lib/mock.ts` (fake backend for browser dev and tests), `src/store.ts` (state) |
| `Web/` | UI build output that `main.py` loads. Generated by `npm run build` |
| `tests/` | pytest suite, including a headless-browser UI smoke test |
| `scripts/` | Build, check and release scripts for each OS, icon and banner generators |
| `packaging/` | Installer definitions (`WolfCode.iss`, `WolfCode.wxs`), icons, Linux dependency lists and desktop entry |
| `.github/workflows/` | CI (`ci.yml`), installer builds (`build.yml`), releases (`release.yml`) |

## Setup

Requirements: **Python 3.12**, **Node.js 22+**, and git. Windows, macOS or Linux.

Windows:

```powershell
py -3.12 -m venv venv
venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
```

macOS / Linux:

```bash
python3.12 -m venv venv
source venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
pip install -r requirements-linux.txt   # Linux only: the Qt window backend
```

Build the UI once, then run the app:

```bash
cd frontend && npm ci && npm run build && cd ..
python main.py
```

## Day-to-day development

| Task | Command |
|---|---|
| Run the app from source | `python main.py` |
| Work on the UI with hot reload | `cd frontend && npm run dev`, open http://localhost:5173/?mock (uses the mock backend) |
| Type-check and build the UI | `cd frontend && npm run check` |
| Lint Python | `ruff check .` |
| Run all tests | `python -m pytest` |
| Inspect the UI inside the desktop app (Windows, Linux) | set `WOLF_DEBUG_PORT=9222`, start the app, open `chrome://inspect` |
| Check a built app without a window | `WolfCode --self-test [report.txt]` |

Logs are written to `wolfcode.log` in the app-data folder.

After changing the UI, run `npm run build` again before `python main.py`: the app loads `Web/`, not the dev server.

### Tests

`python -m pytest` runs everything in `tests/`:

- `test_agent.py`: the debug agent end to end with a scripted fake model
- `test_pipeline.py`: function units, static checks, sandboxed test runs
- `test_backend.py`: bridge, settings, backups, diffs, git, sandboxed test runs
- `test_local_models.py`, `test_model_profile.py`: model discovery, context sizing, hardware summaries, recommendations
- `test_model_sessions.py`, `test_model_loading.py`: unloading models on exit and when idle, load progress,
  and model servers that start without console windows and stop with all their processes
- `test_ai_setup.py`: installing Ollama from a fake GitHub release (checksums, unsafe archives, cancel,
  offline), the silent Windows installer call, model downloads, when the setup screen opens
- `test_frontend_contract.py`: static checks that the UI (`frontend/src`) and the Python bridge agree
- `test_frontend_smoke.py`: renders the built UI in headless Chrome/Edge (skipped if neither is installed)
- `test_window_chrome.py`: the Windows title bar (Windows only)
- `test_packaging.py`: installer definitions, versions, release asset names, Linux dependency lists

CI runs lint and tests on Windows, macOS and Linux for every push and pull request.

### Code style

- Python: ruff with `F` and `E9` rules, 120-character lines (`pyproject.toml`). Target Python 3.12.
- TypeScript: strict type check (`npm run check` must pass).
- Never put an API key in the repository or a build: anyone with the installer could extract it.

## Building installers

Each platform builds on its own OS. Every build script has a check script that installs or mounts
the result and runs the app's `--self-test`:

| OS | Build | Check | Output in `dist/` | Extra tools |
|---|---|---|---|---|
| Windows | `.\scripts\build.ps1` | `.\scripts\check_windows.ps1` (elevated) | `x64-setup.exe`, `x64.msi` | Inno Setup 6.3+, WiX v5 (`dotnet tool install --global wix --version 5.0.2`) |
| macOS | `bash scripts/build_macos.sh` | `bash scripts/check_macos.sh` | `.dmg` for the Mac's architecture | none |
| Linux | `bash scripts/build_linux.sh` | `bash scripts/check_linux.sh` | `.AppImage`, `.deb`, `.rpm` | `fpm`, `rpm`, Docker, `sudo` |

The logo, app icons and installer artwork come from `python scripts/make_icons.py`; the README
banner from `python scripts/make_banner.py`.

### Linux packaging rules

The Linux build bundles Python, PyQt6 and Qt WebEngine, but uses the **system's** copies of
libraries that belong to the user's distro (graphics, X11/Wayland, ALSA, NSS, Kerberos, …):

- `packaging/linux/qt-sonames.txt` lists every system library the bundled Qt needs. The `.rpm`
  depends on these sonames directly.
- `packaging/linux/deb-depends.txt` maps them to Debian/Ubuntu packages. `tests/test_packaging.py`
  checks that the two lists match.
- Where Ubuntu 24.04 renamed a package for 64-bit time (`libasound2t64`, `libglib2.0-0t64`), the
  **t64 name goes first** and the old name last: `libasound2t64 | libasound2`. On 24.04 the old
  name is a virtual package provided only by salsa-lib, which lacks the ALSA sequencer and breaks
  Qt WebEngine (`undefined symbol: snd_midi_event_free`). A test enforces the order.
- `build_linux.sh` deletes the copies of these libraries that PyInstaller picks up from the build
  machine, plus Mesa/Wayland internals and the whole Kerberos set, so the app always loads the
  user's own matching versions.
- Build on the **oldest** supported distro (CI uses Ubuntu 22.04): binaries built there run on newer ones.
- `check_linux.sh` installs the `.deb` on Ubuntu 22.04 and in clean Ubuntu 24.04, and the `.rpm` in a
  clean Fedora container. Each time it runs the self-test and `scripts/linux_ldd_check.sh`, which fails
  if a Qt binary needs a library no package provides.

When upgrading PyQt6, regenerate `qt-sonames.txt` from the `DT_NEEDED` entries of the Qt libraries,
platform plugins and `QtWebEngineProcess`, then add any new package to `deb-depends.txt`.

## Continuous integration

| Workflow | Runs on | What it does |
|---|---|---|
| `ci.yml` | every push to `main` and pull request | ruff, UI type check + build, pytest on Windows, macOS and Linux; then `build.yml` |
| `build.yml` | called by `ci.yml` and `release.yml` | builds all 7 installers (Windows, macOS Apple silicon + Intel, Linux) and runs each OS's check script. The installers are kept as workflow artifacts |
| `release.yml` | a `v*.*.*` tag, or **Actions → Release → Run workflow** | checks the version, runs the tests, runs `build.yml`, then publishes the GitHub release |

Installers from a normal CI run are build artifacts only (download them from the run's page while
signed in to GitHub). Only `release.yml` publishes a release.

## Releasing

1. Set the new version in `backend/version.py` and `frontend/package.json`.
2. Add a `## [x.y.z] - YYYY-MM-DD` section to `CHANGELOG.md`. It becomes the release notes word for word
   (`scripts/release_notes.py` extracts it), so write it for the people who will download the release.
3. Push to `main` and wait for CI to pass.
4. Start the release, either:
   - on GitHub: **Actions → Release → Run workflow** (tick *draft* to review the release before it goes public), or
   - with a tag: `git tag -a vx.y.z -m "Wolf Code x.y.z"` then `git push origin vx.y.z`.

The Release workflow builds and checks every installer again, then publishes the release with all
seven installers and `SHA256SUMS.txt`, marked as the **Latest** release. A version that was already
released is refused: raise the version first.

## Roadmap

Planned work is tracked in [TODO.md](TODO.md).

## License

MIT, see [LICENSE](LICENSE). Third-party components and their licenses are listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). The Linux packages include PyQt6 (GPL v3).
