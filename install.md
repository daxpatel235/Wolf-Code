# Wolf Code: setup from source

Most people should download an installer from the
[Releases page](https://github.com/daxpatel235/Wolf-Code/releases/latest) instead. This guide is for
running and building Wolf Code from its source code.

## 1. Requirements

- Python 3.12 (`python --version`), from https://www.python.org/downloads/
- Node.js 22 or later (for the user interface), from https://nodejs.org/
- Windows, macOS or Linux

## 2. Virtual environment and dependencies

Windows:

```
py -3.12 -m venv venv
venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
```

macOS / Linux:

```
python3.12 -m venv venv
source venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
pip install -r requirements-linux.txt   # Linux only: the Qt window backend
```

## 3. Build the user interface and run

```
cd frontend
npm ci
npm run build
cd ..
python main.py
```

## 4. Choose a model

- **Cloud:** Settings → Models, pick a provider, paste your API key. The key is stored in your user
  profile, never in the project folder or in a build.
- **Local / offline:** install Ollama (https://ollama.com/download), then Settings → Local AI & GPU
  shows the models that fit your computer.

## 5. Build the installers

Each platform is built on its own OS. See "Building installers" in README.md for the tools each one needs.

| OS | Command | Output in `dist/` |
|---|---|---|
| Windows | `.\scripts\build.ps1` | `x64-setup.exe` and `.msi`, both with the MIT license page |
| macOS | `bash scripts/build_macos.sh` | `.dmg` for the Mac's architecture |
| Linux | `bash scripts/build_linux.sh` | `.AppImage`, `.deb`, `.rpm` |

Check a build without opening a window: `dist/WolfCode/WolfCode --self-test`

Never put an API key in the project folder or a build: anyone with the installer could extract it.
GitHub Actions builds and checks all of these automatically on every push.
