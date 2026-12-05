# Wolf Code – To-Do

## Release 0.1.0
- [x] Workbench (React + TypeScript + Monaco) with an agent panel and side-by-side diffs
- [x] Debug agent: review → check → run tests in a sandbox → repair failing tests
- [x] Local models: Ollama (default), LM Studio, llama.cpp and other local servers; finds models from any app
- [x] Model profile: context, part size and parallel requests sized to the model and the machine
- [x] Hardware panel: live GPU / Apple silicon / CPU details for local LLMs
- [x] Model recommendations for the PC (1.5B to 671B)
- [x] Cloud providers as an option (bring your own key)
- [x] Backups, undo, git branch for fixes
- [x] Logo ("wild W") and installer artwork
- [x] MIT license, shown and accepted in the installers
- [x] Installers for Windows, macOS and Linux, checked in CI

## Later
- [x] Download models from inside the app (with progress), not only the `ollama pull` command
- [x] First-launch setup: install Ollama for people who don't have it
- [ ] Benchmark a model on this PC (tokens per second) from the hardware panel
- [ ] Code signing (Windows Authenticode, macOS notarization) so no "unknown publisher" warnings
- [ ] Results dashboard (severity totals, top files, issue-type chart)
- [ ] Run history
- [ ] Markdown / JSON / SARIF export
- [ ] Command-line mode for CI
