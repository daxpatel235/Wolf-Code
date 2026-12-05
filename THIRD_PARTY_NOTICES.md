# Third-party software

Wolf Code is MIT-licensed (see `LICENSE`). The installers also contain these components, each under
its own license:

| Component | Used for | License |
|---|---|---|
| Python | runtime | PSF License |
| pywebview | desktop window | BSD-3-Clause |
| pythonnet (Windows) | Windows window integration | MIT |
| Anthropic Python SDK | Claude models | MIT |
| OpenAI Python SDK | OpenAI-compatible providers, local servers | Apache-2.0 |
| requests | HTTP | Apache-2.0 |
| pyflakes | checking proposed fixes | MIT |
| python-zstandard | unpacking Ollama's Linux download during setup | BSD-3-Clause |
| PyQt6, PyQt6-WebEngine (Linux packages only) | Linux window | GPL-3.0 |
| Qt 6 (Linux packages only, via PyQt6) | Linux window | LGPL-3.0 |
| QtPy (Linux packages only) | Qt binding layer | MIT |
| Monaco Editor | code editor and diff view | MIT |
| React, Zustand, marked | user interface | MIT |
| Tailwind CSS | user interface styles | MIT |
| Lucide | icons | ISC |
| DOMPurify | sanitising rendered text | MPL-2.0 or Apache-2.0 |

PyQt6 is licensed under the GNU GPL v3. Its source code is available from Riverbank Computing
(https://www.riverbankcomputing.com/software/pyqt/) and from PyPI. Because the Linux packages
include PyQt6, those packages as a whole are distributed under the terms of the GPL v3; Wolf Code's
own code remains available under the MIT License.
