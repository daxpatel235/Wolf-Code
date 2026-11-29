<p align="center"><img src="docs/banner.png" alt="Wolf Code" width="100%"></p>

[![CI](https://github.com/daxpatel235/Wolf-Code/actions/workflows/ci.yml/badge.svg)](https://github.com/daxpatel235/Wolf-Code/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/daxpatel235/Wolf-Code)](https://github.com/daxpatel235/Wolf-Code/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-7c3aed)](LICENSE)

Wolf Code is a desktop code editor with a debugging agent, built for **local LLMs**. It runs on your own GPU, Mac or CPU through Ollama, LM Studio or llama.cpp, works offline, and needs no API key. It finds bugs, proposes fixes, and checks every fix against your project's tests before you see it.

## Download

Get the latest version from the [Releases page](https://github.com/daxpatel235/Wolf-Code/releases/latest):

| Platform | File | Notes |
|---|---|---|
| Windows | `WolfCode-<version>-x64-setup.exe` | **Recommended.** Installs for your user, no admin needed |
| Windows | `WolfCode-<version>-x64.msi` | For companies: Intune, Group Policy, `msiexec /qn` |
| macOS (Apple silicon) | `WolfCode-<version>-aarch64.dmg` | Open, drag Wolf Code to Applications |
| macOS (Intel) | `WolfCode-<version>-x64.dmg` | Open, drag Wolf Code to Applications |
| Linux | `WolfCode-<version>-amd64.AppImage` | `chmod +x` and run, works on most distros |
| Linux (Debian/Ubuntu) | `WolfCode-<version>-amd64.deb` | `sudo apt install ./WolfCode-<version>-amd64.deb` |
| Linux (Fedora/RHEL/openSUSE) | `WolfCode-<version>-x86_64.rpm` | `sudo dnf install ./WolfCode-<version>-x86_64.rpm` |

`SHA256SUMS.txt` in each release lists checksums for every file.

**First launch:** the apps aren't code-signed yet.
- **Windows:** SmartScreen may warn. Click **More info → Run anyway**. Needs the Microsoft Edge WebView2 Runtime, which comes with Windows 11 and up-to-date Windows 10.
- **macOS:** right-click the app and choose **Open**, or allow it in **System Settings → Privacy & Security**. Needs macOS 11 or later.

See [CHANGELOG.md](CHANGELOG.md) for what's new in each version.

## Features

- **Local LLMs first.** Ollama (the default), LM Studio, llama.cpp and other local servers. No key, no internet. Finds models you already have from other apps.
- **Fits your machine.** Wolf Code reads each model's size and context window and your free GPU memory, then sets the context, how much code goes into each request and how many requests run at once. This works the same for a 4 GB laptop GPU, an RTX 4090, several GPUs, a Mac with 512 GB of unified memory, or a CPU-only PC.
- **Hardware panel.** Click the GPU (or the Apple chip) in the status bar to see live load, VRAM, memory bandwidth, clocks, cores, power and temperature, and which models are loaded.
- **Model recommendations.** Shows which models fit on your GPU, which split across GPU and RAM, and roughly how fast each will run.
- **Debug agent.** Reviews your files, runs your tests in a separate copy of the project, keeps only changes that don't break a passing test, then rewrites the functions behind tests that still fail.
- **Review every change.** Red/green side-by-side diffs. Accept all, some, or none. Files are backed up before a fix is written, and **Revert last fix** undoes it.
- **Cloud models too, if you want them.** Anthropic, OpenAI, Google Gemini, Groq, OpenRouter, DeepSeek, Mistral and xAI with your own key.
- **Git aware.** Load only changed files, and commit accepted fixes to a separate `wolf-code/fixes-…` branch.
- **Languages:** Python, JavaScript/JSX, TypeScript/TSX, Java, C, C++, Go, Rust, PHP, Ruby, Swift and Kotlin. Fixes are checked against your tests in Python projects that use pytest.

## Getting started

1. Install [Ollama](https://ollama.com/download). Wolf Code uses it by default.
2. Open **Settings → Local AI & GPU**. Wolf Code shows the models that fit your hardware and the command to download each one, and lists models you already have.
3. Open a project folder and click **Debug**.

**Optional, cloud models:** open **Settings → Models**, pick a provider and paste your API key. Keys are saved in your user profile (`%APPDATA%\WolfCode` on Windows, `~/.config/WolfCode` elsewhere), never in the project folder, and are never sent to the UI.

Logs are in the same folder (`wolfcode.log`) if something goes wrong.

## Development

```bash
py -3.12 -m venv venv
venv\Scripts\activate                 # macOS/Linux: source venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
(cd frontend && npm ci && npm run build)

python main.py          # run from source
ruff check .            # lint
python -m pytest        # tests (the UI smoke test uses headless Chrome/Edge if installed)
```

On Linux, also run `pip install -r requirements-linux.txt` (Qt backend).

### Building installers

Each platform builds on its own OS. Every build script has a matching check script that installs or mounts the result and runs the app's `--self-test`:

| OS | Build | Check | Extra tools |
|---|---|---|---|
| Windows | `.\scripts\build.ps1` | `.\scripts\check_windows.ps1` (elevated) | Inno Setup 6.3+, WiX v5 (`dotnet tool install --global wix --version 5.0.2`) |
| macOS | `bash scripts/build_macos.sh` | `bash scripts/check_macos.sh` | none |
| Linux | `bash scripts/build_linux.sh` | `bash scripts/check_linux.sh` | `fpm`, `rpm`, Docker (for the rpm check) |

`WolfCode --self-test [report.txt]` checks an installed or built app without opening a window.

The logo, app icons and installer artwork come from `python scripts/make_icons.py`. The README banner and GitHub social preview (`docs/`) come from `python scripts/make_banner.py`.

### Releasing

1. Set the new version in `backend/version.py` and `frontend/package.json`, and add a section for it to `CHANGELOG.md`. That section becomes the release notes.
2. Push to `main` and wait for CI to pass. CI builds and checks every installer on Windows, macOS (Apple silicon and Intel) and Linux.
3. Start the release, either:
   - on GitHub: **Actions → Release → Run workflow** (tick *draft* to review the release before it goes public), or
   - with a tag: `git tag -a v0.1.0 -m "Wolf Code 0.1.0"` then `git push origin v0.1.0`.

   The Release workflow builds and checks every installer again, then publishes the GitHub release with all seven installers and `SHA256SUMS.txt`.

## License

Wolf Code is released under the [MIT License](LICENSE). The installers include third-party components under their own licenses, listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). The Linux packages include PyQt6, which is GPL v3.
