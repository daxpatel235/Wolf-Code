<p align="center"><img src="docs/banner.png" alt="Wolf Code" width="100%"></p>

[![CI](https://github.com/daxpatel235/Wolf-Code/actions/workflows/ci.yml/badge.svg)](https://github.com/daxpatel235/Wolf-Code/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/daxpatel235/Wolf-Code)](https://github.com/daxpatel235/Wolf-Code/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-7c3aed)](LICENSE)

Wolf Code is a desktop code editor with a debugging agent, built for **local LLMs**. It runs on your own GPU, Mac or CPU through Ollama, LM Studio or llama.cpp, works offline, and needs no API key. It finds bugs, proposes fixes, and checks every fix against your project's tests before you see it.

**[⬇ Download the latest version](https://github.com/daxpatel235/Wolf-Code/releases/latest)** · [What's new](CHANGELOG.md) · [Build from source](DEVELOPMENT.md)

## Features

- **Local LLMs first.** Ollama (the default), LM Studio, llama.cpp and other local servers. No key, no internet. Finds models you already have from other apps.
- **Sets itself up.** No AI engine on your computer? On first launch Wolf Code installs Ollama and downloads a model that fits your hardware, with progress. No terminal needed.
- **Fits your machine.** Wolf Code reads each model's size and context window and your free GPU memory, then sets the context, how much code goes into each request and how many requests run at once. This works the same for a 4 GB laptop GPU, an RTX 4090, several GPUs, a Mac with 512 GB of unified memory, or a CPU-only PC.
- **Hardware panel.** Click the GPU (or the Apple chip) in the status bar to see live load, VRAM, memory bandwidth, clocks, cores, power and temperature, and which models are loaded.
- **Model recommendations.** Shows which models fit on your GPU, which split across GPU and RAM, and roughly how fast each will run.
- **Debug agent.** Reviews your files, runs your tests in a separate copy of the project, keeps only changes that don't break a passing test, then rewrites the functions behind tests that still fail.
- **Review every change.** Red/green side-by-side diffs. Accept all, some, or none. Files are backed up before a fix is written, and **Revert last fix** undoes it.
- **Cloud models too, if you want them.** Anthropic, OpenAI, Google Gemini, Groq, OpenRouter, DeepSeek, Mistral and xAI with your own key.
- **Git aware.** Load only changed files, and commit accepted fixes to a separate `wolf-code/fixes-…` branch.
- **Languages:** Python, JavaScript/JSX, TypeScript/TSX, Java, C, C++, Go, Rust, PHP, Ruby, Swift and Kotlin. Fixes are checked against your tests in Python projects that use pytest.

## Install

Download the file for your computer from the [latest release](https://github.com/daxpatel235/Wolf-Code/releases/latest):

| Your computer | File |
|---|---|
| Windows 10/11 (64-bit) | `WolfCode-<version>-x64-setup.exe` (**recommended**, no admin needed) |
| Windows, managed by IT | `WolfCode-<version>-x64.msi` |
| Mac with Apple silicon (M1 and later) | `WolfCode-<version>-aarch64.dmg` |
| Mac with an Intel processor | `WolfCode-<version>-x64.dmg` |
| Ubuntu, Debian, Linux Mint, Pop!_OS | `WolfCode-<version>-amd64.deb` |
| Fedora, RHEL, openSUSE | `WolfCode-<version>-x86_64.rpm` |
| Any other Linux (64-bit) | `WolfCode-<version>-amd64.AppImage` |

Not sure which Mac you have? Apple menu → **About This Mac**: "Chip: Apple M…" means Apple silicon, "Processor: Intel" means Intel.

### Windows

1. Run `WolfCode-<version>-x64-setup.exe`.
2. If SmartScreen says "Windows protected your PC", click **More info → Run anyway**. The app isn't code-signed yet.
3. Accept the license, pick a folder, and start Wolf Code from the Start menu.

Wolf Code needs the Microsoft Edge WebView2 Runtime. It comes with Windows 11 and up-to-date Windows 10; if it's missing, Wolf Code tells you and you can get it from [Microsoft](https://developer.microsoft.com/microsoft-edge/webview2/).

For IT departments: the `.msi` installs for all users and supports silent installs (`msiexec /i WolfCode-<version>-x64.msi /qn`), Intune and Group Policy.

### macOS

1. Open the `.dmg` and drag **Wolf Code** to **Applications**.
2. The first time, right-click Wolf Code in Applications and choose **Open**, then **Open** again. (Or allow it in **System Settings → Privacy & Security**.) The app isn't notarized by Apple yet.

Needs macOS 11 Big Sur or later.

### Linux

Ubuntu, Debian and similar:

```bash
sudo apt install ./WolfCode-<version>-amd64.deb
```

Fedora, RHEL, openSUSE:

```bash
sudo dnf install ./WolfCode-<version>-x86_64.rpm      # openSUSE: sudo zypper install ./WolfCode-<version>-x86_64.rpm
```

The packages install everything Wolf Code needs. Start it from your app menu or run `wolf-code`.
Tested on Ubuntu 22.04, Ubuntu 24.04 and Fedora.

**AppImage** (no install):

```bash
chmod +x WolfCode-<version>-amd64.AppImage
./WolfCode-<version>-amd64.AppImage
```

The AppImage uses the Qt libraries already on your system. If it doesn't start, use the `.deb` or `.rpm` instead. If it says FUSE is missing, run it with `--appimage-extract-and-run`.

### Check your download (optional)

Each release has `SHA256SUMS.txt`. Put it next to the file you downloaded and run:

- Linux: `sha256sum -c SHA256SUMS.txt --ignore-missing`
- macOS: `shasum -a 256 -c SHA256SUMS.txt --ignore-missing`
- Windows (PowerShell): `Get-FileHash .\WolfCode-<version>-x64-setup.exe`, then compare it with the line in `SHA256SUMS.txt`

## Getting started

1. Start Wolf Code. If your computer has no AI engine yet, the **Set up Wolf Code** screen opens:
   - **Install Ollama** (recommended): Wolf Code downloads [Ollama](https://ollama.com), the free engine that runs AI models on your own computer, and installs it for you. You'll see the download progress. No admin rights are needed.
   - Then pick a **model**. Wolf Code suggests the ones that fit your GPU or Mac and downloads the one you choose, with progress.

   Already use LM Studio, or prefer a cloud model with your own API key? Pick that option instead, or click **Skip for now**. To open the setup again later, click **Set up local AI** on the Welcome screen.
2. Open a project folder and click **Debug**.
3. Review the proposed fixes in the side-by-side diff and accept the ones you want. **Revert last fix** undoes them.

More models, and what fits your hardware, are in **Settings → Local AI & GPU**. To use a cloud model, open **Settings → Models**, pick a provider and paste your API key.

## Privacy and safety

- With a local model, your code never leaves your computer and Wolf Code works offline.
- With a cloud model, the code being analyzed is sent to the provider you chose, with your key.
- API keys are saved in your user profile, readable only by your user account, never in the project folder, and are never sent to the UI.
- Your files are only changed when you accept a fix, and each one is backed up first.
- Setup downloads only when you click: Ollama from its official GitHub release, and models from Ollama's library. Wolf Code checks Ollama's download against the checksums Ollama publishes before installing it, and on a Mac it also checks Apple's signature.
- **Debug asks before running code.** To check fixes, Debug runs the project's tests (pytest) and the fixes the model proposes, on your computer, with your user account's permissions. This happens in a temporary copy of the project, so your files stay untouched, but the code itself is not isolated from the rest of your computer. So the first time you debug a folder with tests, Wolf Code asks: **Run tests** or **Check without running**. Choose to run only for code you trust. Your answer is remembered per folder and can be changed in **Settings → Analysis**. Projects without tests are only checked, never run.

## Local models and memory

A loaded local model holds GPU memory (or RAM) until something unloads it.

- **Loading** a model takes a few seconds to a few minutes, depending on its size and your disk. Wolf Code shows the progress, then whether the model fits on your GPU or partly runs from RAM (slower). If it doesn't fit, pick a smaller model.
- **When you close Wolf Code**, it unloads the models it loaded. If Wolf Code started Ollama or LM Studio's server for you, it stops it too. Models that another app loaded are left alone.
- **While Wolf Code is open**, if a model it loaded sits unused (no Debug or question running) for 10 minutes, Wolf Code asks whether to **Unload** it or **Keep loaded**.
- Both can be changed in **Settings → Local AI & GPU**. Unloading LM Studio models needs LM Studio's `lms` command-line tool.

## Your data, logs and uninstalling

Settings, backups and the log file (`wolfcode.log`) are in:

| | Folder |
|---|---|
| Windows | `%APPDATA%\WolfCode` |
| macOS, Linux | `~/.config/WolfCode` |

To uninstall:

- **Windows:** Settings → Apps → Installed apps → Wolf Code → Uninstall.
- **macOS:** drag Wolf Code from Applications to the Trash.
- **Linux:** `sudo apt remove wolf-code` or `sudo dnf remove wolf-code`. For the AppImage, delete the file.

Uninstalling keeps your settings. Delete the folder above to remove them too.

If Wolf Code installed Ollama for you, Ollama is a separate program and stays installed. To remove it as well:

- **Windows:** Settings → Apps → Installed apps → Ollama → Uninstall.
- **macOS:** drag Ollama from Applications (or `~/Applications`) to the Trash.
- **Linux:** `rm -rf ~/.local/bin/ollama ~/.local/lib/ollama`.

Downloaded models are in `~/.ollama` (Windows: `%USERPROFILE%\.ollama`). Delete that folder to free the space.

## Troubleshooting

| Problem | What to do |
|---|---|
| "Windows protected your PC" | Click **More info → Run anyway**. The app isn't code-signed yet. |
| "Wolf Code can't be opened" on a Mac | Right-click the app → **Open**, or allow it in **System Settings → Privacy & Security**. |
| Windows: error about WebView2 | Install the [WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/), then start Wolf Code again. |
| No local models listed | Click **Set up local AI** on the Welcome screen: it installs Ollama and downloads a model that fits your computer. |
| Installing Ollama fails | Check your internet connection and free disk space (Ollama needs about 2 GB to download, and on Linux about 5 GB once unpacked), then try again. Or install it yourself from [ollama.com](https://ollama.com/download) and choose **Re-check** in **Settings → Local AI & GPU**. |
| A model is very slow | Pick a smaller model from the recommendations: models marked **Fits on GPU** are the fastest. |
| Linux AppImage doesn't start | Install the `.deb` or `.rpm` instead, or run the AppImage from a terminal to see the error. |
| Anything else | Check `wolfcode.log` in the folder above and [open an issue](https://github.com/daxpatel235/Wolf-Code/issues) with it. |

## For developers

Architecture, building from source, tests, installers and releases: see **[DEVELOPMENT.md](DEVELOPMENT.md)**.

## License

Wolf Code is released under the [MIT License](LICENSE). The installers include third-party components under their own licenses, listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). The Linux packages include PyQt6, which is GPL v3.
