# Changelog

## [0.2.0] - 2026-12-06

Wolf Code now sets itself up: on a computer without an AI engine it installs Ollama and downloads a model that fits, with progress for each. Local models also behave better on Windows: no more flashing console windows, a progress card while a model loads, and models are unloaded when you close the app.

### Download

| Your computer | File |
|---|---|
| Windows 10/11 (64-bit) | `WolfCode-0.2.0-x64-setup.exe`: installs for your user, no admin needed |
| Windows, managed by IT | `WolfCode-0.2.0-x64.msi`: Intune, Group Policy, `msiexec /qn` |
| Mac with Apple silicon (M1 and later) | `WolfCode-0.2.0-aarch64.dmg` |
| Mac with an Intel processor | `WolfCode-0.2.0-x64.dmg` |
| Ubuntu, Debian, Linux Mint, Pop!_OS | `WolfCode-0.2.0-amd64.deb`: `sudo apt install ./WolfCode-0.2.0-amd64.deb` |
| Fedora, RHEL, openSUSE | `WolfCode-0.2.0-x86_64.rpm`: `sudo dnf install ./WolfCode-0.2.0-x86_64.rpm` |
| Any other Linux (64-bit) | `WolfCode-0.2.0-amd64.AppImage`: `chmod +x`, then run it |

`SHA256SUMS.txt` lists a checksum for every file. Installing over 0.1.0 keeps your settings. Installation steps for each system are in the [README](https://github.com/daxpatel235/Wolf-Code#install).

### Setup
- **First-launch setup.** If your computer has no AI engine, Wolf Code now opens a setup screen instead of leaving you with an error:
  - **Install Ollama** downloads Ollama from its official release and installs it, with a progress bar (download size, speed, time left). It checks the download against the checksums Ollama publishes before installing; on a Mac it also checks Apple's signature. It installs for your user, so no admin rights are needed:
    - Windows: Ollama's own installer, run silently
    - macOS: the Ollama app goes into Applications
    - Linux: Ollama goes into `~/.local`, plus AMD GPU support when you have an AMD GPU
  - Then it suggests the models that fit your GPU or Mac and downloads the one you pick, with progress. That model becomes the active one.
  - You can also choose LM Studio or a cloud API key, or skip. Reopen the setup with **Set up local AI** on the Welcome screen or from the command palette.
- **Download models in the app.** In **Settings → Local AI & GPU**, recommended models have a **Download** button with progress and Cancel, instead of a command to copy into a terminal. A cancelled download continues where it stopped next time.

### Security
- **Debug asks before running a project's code.** The first time you debug a folder that has tests, Wolf Code asks whether to **Run tests** or **Check without running**. With "check", no code from the project runs: fixes are checked for syntax errors and undefined names only. The answer is remembered per folder and can be changed in **Settings → Analysis**.
- Debug never changes your real files while it tries fixes, even when a project file or folder is a symbolic link to somewhere else. Before, a candidate fix for a linked file could be written through the link before you accepted it.
- On macOS and Linux, the settings folder (`~/.config/WolfCode`, which holds API keys and backups of your code) is now readable only by your user account.

### Local models
- **No more console windows on Windows.** When Wolf Code started Ollama, every model load (and Ollama's GPU checks) opened a terminal window or tab that closed again a moment later, dozens of times. Ollama now runs fully in the background.
- **Model loading is shown.** While a local model loads, a card shows what it is doing and how far it is ("Reading the model into memory: 1.2 GB of 4.7 GB", 26%), then how long it took and whether the model fits on the GPU or partly runs from RAM. The result is also written to the Output panel.
- **Models are let go.** Closing Wolf Code unloads the local models it loaded, and stops Ollama or LM Studio's server if Wolf Code started it. Models loaded by other apps are left alone.
- **Idle models.** If a model Wolf Code loaded sits unused for 10 minutes, Wolf Code asks whether to unload it and free the memory. Both can be changed in **Settings → Local AI & GPU**.

### Known issues
- **The setup screen is new.** Installing Ollama and downloading models are covered by automated tests on Windows, macOS and Linux, but haven't yet been tried by hand on a computer without Ollama, especially on a Mac or Linux. The same goes for the setup screen and the loading card in the installed app. If installing Ollama fails, install it from [ollama.com](https://ollama.com/download) and choose **Re-check** in **Settings → Local AI & GPU**. Please [open an issue](https://github.com/daxpatel235/Wolf-Code/issues) with your `wolfcode.log` so it can be fixed.
- **macOS hardware panel:** the CPU load figure stays empty, and on Intel Macs the graphics card isn't listed. Local models on an Intel Mac run on the CPU, and the recommendations already account for that. A fix is planned.
- **The apps aren't code-signed yet.** Windows SmartScreen may warn: click **More info → Run anyway**. On a Mac, right-click the app and choose **Open** the first time, or allow it in **System Settings → Privacy & Security**.
- **Linux AppImage** uses the Qt libraries already on your system. If it doesn't start, install the `.deb` or `.rpm` instead.
- Fixes are checked against your tests in **Python projects that use pytest**. In other languages Wolf Code still finds and fixes bugs, but can't run the tests.

### Coming later
- The macOS hardware panel fixes above
- Benchmark a model on your computer (tokens per second) from the hardware panel
- Code signing for Windows and macOS, so there's no "unknown publisher" warning
- A results dashboard: totals by severity, the files with the most issues, and issue types
- Run history
- Export results as Markdown, JSON or SARIF
- A command-line mode for CI

## [0.1.0] - 2026-12-05

The first release of **Wolf Code**: a desktop code editor with a debugging agent, built for local LLMs. It runs on your own GPU, Mac or CPU through Ollama, LM Studio or llama.cpp, works offline, and checks every fix against your tests before you see it.

### Download

| Your computer | File |
|---|---|
| Windows 10/11 (64-bit) | `WolfCode-0.1.0-x64-setup.exe`: installs for your user, no admin needed |
| Windows, managed by IT | `WolfCode-0.1.0-x64.msi`: Intune, Group Policy, `msiexec /qn` |
| Mac with Apple silicon (M1 and later) | `WolfCode-0.1.0-aarch64.dmg` |
| Mac with an Intel processor | `WolfCode-0.1.0-x64.dmg` |
| Ubuntu, Debian, Linux Mint, Pop!_OS | `WolfCode-0.1.0-amd64.deb`: `sudo apt install ./WolfCode-0.1.0-amd64.deb` |
| Fedora, RHEL, openSUSE | `WolfCode-0.1.0-x86_64.rpm`: `sudo dnf install ./WolfCode-0.1.0-x86_64.rpm` |
| Any other Linux (64-bit) | `WolfCode-0.1.0-amd64.AppImage`: `chmod +x`, then run it |

`SHA256SUMS.txt` lists a checksum for every file. Installation steps for each system are in the [README](https://github.com/daxpatel235/Wolf-Code#install).

### Highlights
- **Local LLMs first.** Works with Ollama (the default), LM Studio, llama.cpp or any OpenAI-compatible server on your PC. No API key, no internet. Wolf Code finds models already on your computer, from any app, and can add them to Ollama. It can also start Ollama, and it shows the command to download each recommended model.
- **Works with any model on any machine.** Wolf Code reads each model's size, context window and memory needs. It sets the context, how much code goes into each request, and how many requests run at once to fit your hardware: a 4 GB laptop GPU, a 24 GB RTX 4090, several GPUs, a Mac with up to 512 GB of unified memory, or a PC with no GPU. Settings has a "Context window" override.
- **Hardware panel.** Click the GPU in the status bar to see live GPU load and VRAM. It also shows memory bandwidth, bus width, clocks, CUDA cores, compute capability, power, temperature and the PCIe link. You can see which models Ollama has loaded and how much of each is on the GPU. On a Mac it shows the chip and its unified memory.
- **Model recommendations for your PC.** Models run from 1.5B to 671B parameters. Each recommendation says whether the model fits on the GPU, splits across GPU and RAM, or runs on the CPU, with an estimate of its top speed.
- **Debug agent.** It runs your project's tests in a separate copy of the project, reviews each file, and keeps only changes that don't break a passing test. Then it rewrites the functions behind any test that still fails, with up to three rounds. Your files are only written when you accept a fix.
- **Workbench.** A code editor with a file explorer, tabs, a command palette (Ctrl+K), Problems and Output panels, and light and dark themes. Fixes are shown as red/green side-by-side diffs. Accept all changes, only the ones you choose, or none.
- **Backups and undo.** Every file is backed up before a fix is written, and **Revert last fix** restores it.
- **Git aware.** Load only changed files, and commit accepted fixes to a separate `wolf-code/fixes-…` branch.
- **Cloud models too, if you want them.** Anthropic, OpenAI, Google Gemini, Groq, OpenRouter, DeepSeek, Mistral and xAI with your own key. Keys are stored in your user profile and never sent back to the UI.

### Tested on
Every installer in this release was installed and started (`--self-test`) by CI before publishing:
- **Windows:** `setup.exe` and `.msi` install, start, and uninstall on Windows Server 2025 (Windows 11 base).
- **macOS:** both `.dmg` files mount and start on macOS 15 (Apple silicon and Intel).
- **Linux:** the `.deb` on Ubuntu 22.04 and a clean Ubuntu 24.04, the `.rpm` on a clean Fedora, and the AppImage on Ubuntu 22.04. Each run also checks that every Qt library the app loads finds its system libraries.

### Known issues
- **The apps aren't code-signed yet.** Windows SmartScreen may warn: click **More info → Run anyway**. On a Mac, right-click the app and choose **Open** the first time, or allow it in **System Settings → Privacy & Security**.
- **macOS hardware panel:** the CPU load figure stays empty, and on Intel Macs the graphics card isn't listed. Local models on an Intel Mac run on the CPU, and the recommendations already account for that.
- **Linux AppImage** uses the Qt libraries already on your system. If it doesn't start, install the `.deb` or `.rpm` instead, which install everything it needs. If it says FUSE is missing, start it with `--appimage-extract-and-run`.
- Fixes are checked against your tests in **Python projects that use pytest**. In other languages Wolf Code still finds and fixes bugs, but can't run the tests.

### License
- Wolf Code is released under the **MIT License**. The Windows installers show it on a license page that you accept before installing. It is also included with the macOS and Linux packages. Third-party components are listed in `THIRD_PARTY_NOTICES.md`. The Linux packages include PyQt6, which is GPL v3.

### For developers
- **Stack:** Python 3.12 backend + React 19 / TypeScript / Monaco UI in a native window (pywebview): WebView2 on Windows, WebKit on macOS, Qt WebEngine on Linux. Packaged with PyInstaller.
- **Build from source** and project layout: see [DEVELOPMENT.md](https://github.com/daxpatel235/Wolf-Code/blob/main/DEVELOPMENT.md).
- **Tests** cover every pipeline step: the agent, sandboxed test runs, model profiles for many machines, the hardware panel, window controls, the UI (headless browser smoke test) and packaging. They run on Windows, macOS and Linux for every push.
- **CI** builds all seven installers on every push, installs or mounts each one on a runner, and runs the app's `--self-test` there. Releases are built by the same workflow and publish only if every check passes.
- **Linux packaging:** the `.deb` names the 64-bit-time (`…t64`) packages first so Ubuntu 24.04 gets the real ALSA library, not the salsa-lib stand-in that breaks Qt WebEngine. The build uses the system's copies of graphics, Kerberos and other libraries the packages depend on, not copies from the build machine.
- `scripts/make_icons.py` draws the logo and all installer artwork from one geometry, with no dependencies.
