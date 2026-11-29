# Changelog

## [0.1.0] - 2026-11-28

The first release of **Wolf Code**: a code editor with a debugging agent, built for local LLMs. It runs on your own GPU, Mac or CPU through Ollama, LM Studio or llama.cpp, works offline, and checks every fix against your tests before you see it.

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
- **Installers for every desktop.** Windows `x64-setup.exe` and `.msi`, macOS `.dmg` for Apple silicon and Intel, and Linux `.AppImage`, `.deb` and `.rpm`.

### License
- Wolf Code is released under the **MIT License**. The Windows installers show it on a license page that you accept before installing. It is also included with the macOS and Linux packages. Third-party components are listed in `THIRD_PARTY_NOTICES.md`.

### Developer
- Tests cover every pipeline step: the agent, sandboxed test runs, model profiles for many machines, the hardware panel, window controls and packaging.
- GitHub Actions builds every installer on each push, installs or mounts it on a CI runner, and runs the app's `--self-test` there.
- Releases can be started from the GitHub Actions page (Run workflow) or by pushing a `v*.*.*` tag.
- `scripts/make_icons.py` draws the logo and all installer artwork from one geometry, with no dependencies.
