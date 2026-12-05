"""
Checks a proposed fix before the user sees it, the way a careful developer would.

  static_problems(original, fixed, filename)  what the fix breaks without running anything:
                                               syntax errors, names that are no longer defined...
  find_test_runner(root)                      how to run the project's tests (pytest), if any
  run_tests(runner, folder)                   which tests pass and fail, with failure details
  Sandbox(root)                               a temporary copy of the project to try fixes in,
                                               so the user's files are never touched
"""
import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
SKIP_DIRS = {".git", "node_modules", "__pycache__", "venv", ".venv", "env", ".env", ".tox", ".mypy_cache",
             ".pytest_cache", ".ruff_cache", "dist", "build", ".idea", ".vscode", ".next", "target"}
MAX_COPY_BYTES = 20 * 1024 ** 2  # bigger files (datasets, binaries) aren't copied into the sandbox

# pyflakes messages that mean the fixed code will fail when it runs.
_BREAKING = {"UndefinedName", "UndefinedLocal", "UndefinedExport", "DuplicateArgument",
             "ReturnOutsideFunction", "YieldOutsideFunction", "ContinueOutsideLoop", "BreakOutsideLoop",
             "TooManyExpressionsInStarredAssignment", "TwoStarredExpressions"}


# ------------------------------------------------------------------ static checks

def _pyflakes(code, filename):
    """(kind, text) pairs for the breaking problems pyflakes finds. Line numbers are left out so a
    problem that only moved isn't counted as new."""
    try:
        from pyflakes import checker
    except ImportError:
        return set()
    try:
        tree = ast.parse(code, filename=filename)
    except SyntaxError:
        return set()
    found = set()
    for msg in checker.Checker(tree, filename=filename).messages:
        kind = type(msg).__name__
        if kind in _BREAKING:
            found.add((kind, msg.message % msg.message_args))
    return found


def static_problems(original, fixed, filename):
    """Problems the fix introduces (empty list = fine). Only Python is checked for now."""
    if not filename.lower().endswith((".py", ".pyw")):
        return []
    try:
        compile(fixed, filename, "exec", dont_inherit=True)
    except SyntaxError as e:
        try:
            compile(original, filename, "exec", dont_inherit=True)
        except SyntaxError:
            return []  # it was already broken; don't blame the fix
        return [f"Syntax error on line {e.lineno}: {e.msg}"]
    except ValueError as e:  # e.g. null bytes
        return [str(e)]
    new = _pyflakes(fixed, filename) - _pyflakes(original, filename)
    return sorted(text for _kind, text in new)


# ------------------------------------------------------------------ tests

def _project_python(root):
    """The project's own Python if it has a virtualenv, else one on PATH (never the frozen app)."""
    exe = "python.exe" if sys.platform == "win32" else "python"
    sub = "Scripts" if sys.platform == "win32" else "bin"
    for venv in (".venv", "venv", "env"):
        candidate = os.path.join(root, venv, sub, exe)
        if os.path.isfile(candidate):
            return candidate
    for name in ("python", "python3"):
        found = shutil.which(name)
        if found and "WindowsApps" not in found:  # the Microsoft Store stub isn't a real Python
            return found
    return "" if getattr(sys, "frozen", False) else sys.executable


def _has_python_tests(root, depth=3):
    stack = [(root, 0)]
    while stack:
        path, level = stack.pop()
        try:
            entries = list(os.scandir(path))
        except OSError:
            continue
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                if entry.name not in SKIP_DIRS and level < depth:
                    stack.append((entry.path, level + 1))
            elif re.match(r"(test_.*|.*_test)\.py$", entry.name):
                return True
    return False


def has_python_tests(root):
    """Whether the folder has test files. Only looks at file names: runs nothing."""
    return bool(root) and os.path.isdir(root) and _has_python_tests(root)


def find_test_runner(root):
    """{"kind": "pytest", "python": path} if the project has pytest tests we can run, else None."""
    if not root or not os.path.isdir(root) or not _has_python_tests(root):
        return None
    python = _project_python(root)
    if not python:
        return None
    try:
        ok = subprocess.run([python, "-c", "import pytest"], capture_output=True, timeout=30,
                            creationflags=_NO_WINDOW).returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    return {"kind": "pytest", "python": python} if ok else {"kind": "pytest", "python": python,
                                                           "missing": "pytest is not installed"}


_RESULT_LINE = re.compile(r"^(PASSED|FAILED|ERROR|XPASS|XFAIL|SKIPPED)\s+(\S+)(?:\s+-\s+(.*))?$")


def parse_pytest(output):
    """Per-test outcomes from pytest -rA output, plus the traceback section of each failure."""
    passed, failed, details = set(), {}, {}
    for line in output.splitlines():
        m = _RESULT_LINE.match(line.strip())
        if not m:
            continue
        outcome, test_id, message = m.groups()
        if outcome in ("PASSED", "XFAIL"):
            passed.add(test_id)
        elif outcome in ("FAILED", "ERROR", "XPASS"):
            failed[test_id] = (message or outcome.lower()).strip()
    # Failure sections look like "____ test_name ____" followed by the short traceback.
    sections = re.split(r"\n_{3,} (.+?) _{3,}\n", "\n" + output)
    for i in range(1, len(sections) - 1, 2):
        name = sections[i].strip()
        body = sections[i + 1].split("\n=====", 1)[0].strip()
        for test_id in failed:
            if test_id.endswith("::" + name) or test_id.endswith("::" + name.split(".")[-1]):
                details[test_id] = body[-2500:]
    return passed, failed, details


def run_tests(runner, folder, timeout=180):
    """Runs the test suite in folder. Returns passed ids, failed {id: message}, details, summary."""
    started = time.monotonic()
    if not runner or runner.get("missing"):
        return {"ran": False, "error": (runner or {}).get("missing", "No tests found"), "passed": set(),
                "failed": {}, "details": {}, "summary": "", "seconds": 0.0}
    cmd = [runner["python"], "-m", "pytest", "-q", "-rA", "--tb=short", "--color=no", "-p", "no:cacheprovider"]
    # The sandbox copy goes first on the import path. Without this, a project installed in its own
    # venv with `pip install -e .` (src layout) would import the ORIGINAL files, and every fix would
    # be "tested" against the unchanged code.
    first = [folder] + ([os.path.join(folder, "src")] if os.path.isdir(os.path.join(folder, "src")) else [])
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8",
               PYTHONPATH=os.pathsep.join(first + [p for p in [os.environ.get("PYTHONPATH", "")] if p]))
    try:
        proc = subprocess.run(cmd, cwd=folder, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, env=env, creationflags=_NO_WINDOW)
    except subprocess.TimeoutExpired:
        return {"ran": False, "error": f"The tests took longer than {timeout}s", "passed": set(), "failed": {},
                "details": {}, "summary": "", "seconds": round(time.monotonic() - started, 1)}
    except OSError as e:
        return {"ran": False, "error": str(e), "passed": set(), "failed": {}, "details": {}, "summary": "",
                "seconds": 0.0}
    output = proc.stdout + proc.stderr
    passed, failed, details = parse_pytest(output)
    summary = next((ln.strip(" =") for ln in reversed(output.splitlines())
                    if re.search(r"\d+ (passed|failed|error)", ln)), "")
    ran = bool(passed or failed) or proc.returncode in (0, 1)
    return {"ran": ran, "error": "" if ran else output.strip()[-800:], "passed": passed, "failed": failed,
            "details": details, "summary": summary, "seconds": round(time.monotonic() - started, 1)}


# ------------------------------------------------------------------ sandbox

class ProjectTooLarge(Exception):
    pass


def project_size(root, max_files=5000, max_bytes=300 * 1024 ** 2):
    """(files, bytes) that a sandbox copy would take. Raises ProjectTooLarge past the limits, so a
    wrong root (a home folder, a drive) is never copied."""
    files = size = 0
    for folder, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]  # os.walk's dirs are folders only
        for name in names:
            try:
                bytes_ = os.path.getsize(os.path.join(folder, name))
            except OSError:
                continue
            if bytes_ > MAX_COPY_BYTES:
                continue
            files += 1
            size += bytes_
            if files > max_files or size > max_bytes:
                raise ProjectTooLarge(f"The project is too large to copy for testing (over {max_files} files "
                                      f"or {max_bytes // 1024 ** 2} MB).")
    return files, size


class Sandbox:
    """A temporary copy of the project. Fixes are tried here; the user's files are never written."""

    def __init__(self, root):
        self.root = os.path.abspath(root)
        project_size(self.root)
        self.dir = tempfile.mkdtemp(prefix="wolf-verify-")
        self.copy = os.path.join(self.dir, os.path.basename(self.root) or "project")

        def ignore(folder, names):
            skipped = set()
            for n in names:
                p = os.path.join(folder, n)
                try:
                    if os.path.isdir(p):
                        if n in SKIP_DIRS:  # folders only: a .env FILE holds config the tests may need
                            skipped.add(n)
                    elif os.path.getsize(p) > MAX_COPY_BYTES:
                        skipped.add(n)
                except OSError:
                    skipped.add(n)
            return skipped

        shutil.copytree(self.root, self.copy, ignore=ignore, symlinks=True)

    def path_for(self, real_path):
        return os.path.join(self.copy, os.path.relpath(os.path.abspath(real_path), self.root))

    def read(self, real_path):
        with open(self.path_for(real_path), encoding="utf-8", newline="") as f:
            return f.read()

    def write(self, real_path, text):
        with open(self._own_path(self.path_for(real_path)), "w", encoding="utf-8", newline="") as f:
            f.write(text)

    def _own_path(self, target):
        """target as a real file inside the copy. The copy keeps symlinks as links, and writing
        through one would change what it points to: possibly the user's own file, before they
        accepted anything. Linked folders on the way are copied in, a linked file is dropped
        (write() then creates a plain file in its place)."""
        rel = os.path.relpath(target, self.copy)
        if rel == os.pardir or rel.startswith(os.pardir + os.sep) or os.path.isabs(rel):
            raise ValueError(f"{target} is outside the project copy")
        current = self.copy
        parts = rel.split(os.sep)
        for i, part in enumerate(parts):
            current = os.path.join(current, part)
            if os.path.islink(current):
                source = os.path.realpath(current)
                os.unlink(current)
                if i < len(parts) - 1 and os.path.isdir(source):
                    shutil.copytree(source, current, symlinks=True)
        if not os.path.realpath(current).startswith(os.path.realpath(self.copy) + os.sep):
            raise ValueError(f"{target} resolves outside the project copy")
        return current

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
