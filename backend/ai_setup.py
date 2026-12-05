"""
First-launch setup for people with no local AI engine yet: installs Ollama, then downloads a model
that fits the PC. Each runs as a background job (one at a time) that the UI polls for progress.

Ollama comes from its official GitHub release. The version is pinned once (the tag of the "latest"
release) and every file is checked against that release's sha256sum.txt before anything runs:

  Windows  OllamaSetup.exe, Ollama's own installer, run silently: installs for the user, no admin
  macOS    Ollama.app (Ollama-darwin.zip), checked with codesign/Gatekeeper, into /Applications
           (or ~/Applications when /Applications isn't writable)
  Linux    ollama-linux-<arch>.tar.zst unpacked into ~/.local (bin/ollama, lib/ollama), plus the
           ROCm add-on for AMD GPUs. No root needed, and ~/.local/bin is on most users' PATH.
"""
import hashlib
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

from . import hardware, local_models

log = logging.getLogger("wolfcode")

RELEASES = "https://github.com/ollama/ollama/releases"
_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
_AGENT = {"User-Agent": "WolfCode-setup"}


def _system():
    return sys.platform  # tests replace this to check every OS's install path


class Cancelled(Exception):
    pass


class SetupError(Exception):
    """A problem to show the user as is."""


# ---------------------------------------------------------------- what to install, and where

def ollama_files(amd_gpu=False, system=None, machine=None):
    """Release files to install, in order. [] where Wolf Code can't install Ollama itself."""
    system = system or _system()
    machine = (machine or platform.machine()).lower()
    if system == "win32":
        return ["OllamaSetup.exe"]
    if system == "darwin":
        return ["Ollama-darwin.zip"]
    if system.startswith("linux"):
        arch = "arm64" if machine in ("aarch64", "arm64") else "amd64"
        files = [f"ollama-linux-{arch}.tar.zst"]
        if amd_gpu and arch == "amd64":
            files.append("ollama-linux-amd64-rocm.tar.zst")  # Ollama's AMD GPU libraries
        return files
    return []


def _mac_apps_dir():
    return "/Applications" if os.access("/Applications", os.W_OK) else os.path.expanduser("~/Applications")


def install_location(system=None):
    """Where Ollama will be installed, for the UI."""
    system = system or _system()
    if system == "win32":
        return os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama")
    if system == "darwin":
        return os.path.join(_mac_apps_dir(), "Ollama.app")
    return os.path.expanduser("~/.local")


# ---------------------------------------------------------------- the official release

def _open(url, timeout=30, method=None, data=None, headers=None):
    req = urllib.request.Request(url, data=data, method=method, headers={**_AGENT, **(headers or {})})
    return urllib.request.urlopen(req, timeout=timeout)


def _network_error(e, what):
    reason = getattr(e, "reason", None) or e
    return SetupError(f"Couldn't {what}: {reason}. Check the internet connection and try again.")


def latest_tag():
    """The tag of Ollama's latest release, e.g. "v0.40.21" (from where /latest redirects)."""
    try:
        with _open(f"{RELEASES}/latest", method="HEAD") as r:
            final = r.geturl()
    except (urllib.error.URLError, OSError) as e:
        raise _network_error(e, "reach Ollama's releases on GitHub")
    m = re.search(r"/tag/([^/?#]+)", final)
    if not m:
        raise SetupError("Couldn't find Ollama's latest release on GitHub.")
    return m.group(1)


def checksums(tag):
    """{file name: sha256} published with the release."""
    try:
        with _open(f"{RELEASES}/download/{tag}/sha256sum.txt") as r:
            text = r.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError) as e:
        raise _network_error(e, "download Ollama's checksums")
    sums = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 2 and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            sums[parts[1].lstrip("*").removeprefix("./")] = parts[0].lower()
    return sums


def remote_size(url):
    try:
        with _open(url, method="HEAD") as r:
            return int(r.headers.get("Content-Length") or 0)
    except (urllib.error.URLError, OSError, ValueError):
        return 0


_size_cache = {}


def download_size(amd_gpu=False):
    """Bytes to download to install Ollama here (None if offline). Cached for the session."""
    files = tuple(ollama_files(amd_gpu))
    if files and files not in _size_cache:
        try:
            tag = latest_tag()
        except SetupError:
            return None
        _size_cache[files] = sum(remote_size(f"{RELEASES}/download/{tag}/{name}") for name in files) or None
    return _size_cache.get(files)


# ---------------------------------------------------------------- one job at a time, with progress

class Job:
    """A background setup job. state() is what the UI shows."""

    def __init__(self):
        self._lock = threading.Lock()
        self._state = None
        self._cancel = threading.Event()
        self._speed_mark = None

    def state(self):
        with self._lock:
            return dict(self._state) if self._state else None

    def busy(self):
        state = self.state()
        return bool(state) and not state["finished"]

    def update(self, **changes):
        with self._lock:
            self._state.update(changes)

    def check(self):
        if self._cancel.is_set():
            raise Cancelled()

    def cancel(self):
        self._cancel.set()

    def progress(self, phase, done, total, detail=None):
        """Bytes done of total, with a smoothed speed (bytes/s)."""
        now = time.monotonic()
        with self._lock:
            mark = self._speed_mark
            speed = self._state.get("speed", 0)
            if mark is None or mark[2] != phase or done < mark[1]:
                self._speed_mark = (now, done, phase)
            elif now - mark[0] >= 0.5:
                rate = (done - mark[1]) / (now - mark[0])
                speed = rate if not speed else 0.7 * speed + 0.3 * rate
                self._speed_mark = (now, done, phase)
            self._state.update(phase=phase, done=done, total=total, speed=int(speed))
            if detail is not None:
                self._state["detail"] = detail

    def start(self, kind, work, **info):
        """Runs work(job) in the background. False if another job is still running."""
        with self._lock:
            if self._state and not self._state["finished"]:
                return False
            self._state = {"kind": kind, "phase": "starting", "detail": "", "done": 0, "total": 0, "speed": 0,
                           "finished": False, "ok": False, "cancelled": False, "error": "",
                           "startedAt": time.time(), **info}
            self._cancel.clear()
            self._speed_mark = None
        threading.Thread(target=self._run, args=(work,), daemon=True, name=f"setup-{kind}").start()
        return True

    def _run(self, work):
        try:
            work(self)
            self.update(finished=True, ok=True, phase="done")
        except Cancelled:
            self.update(finished=True, cancelled=True, phase="cancelled", error="Cancelled")
        except SetupError as e:
            self.update(finished=True, phase="error", error=str(e))
        except Exception as e:
            log.exception("setup job")
            self.update(finished=True, phase="error", error=f"Something went wrong: {e}")


# ---------------------------------------------------------------- installing Ollama

def _download(job, url, path, sha256, base, total):
    digest = hashlib.sha256()
    part = path + ".part"
    try:
        with _open(url, timeout=60) as r, open(part, "wb") as f:
            done = 0
            while True:
                job.check()
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                job.progress("downloading", base + done, total)
    except (urllib.error.URLError, OSError) as e:
        raise _network_error(e, "download Ollama")
    if digest.hexdigest() != sha256:
        os.remove(part)
        raise SetupError("The download didn't match the checksum Ollama published, so nothing was installed. "
                         "Try again.")
    os.replace(part, path)


def _need_space(folder, needed, what):
    os.makedirs(folder, exist_ok=True)
    free = shutil.disk_usage(folder).free
    if free < needed:
        raise SetupError(f"Not enough free disk space for {what}: about {needed / 1e9:.1f} GB is needed in "
                         f"{folder}, {free / 1e9:.1f} GB is free.")


def install_ollama(job, amd_gpu=False):
    files = ollama_files(amd_gpu)
    if not files:
        raise SetupError("Wolf Code can't install Ollama on this system. Get it from https://ollama.com/download.")
    job.update(phase="checking", detail="Finding the latest Ollama release…")
    tag = latest_tag()
    sums = checksums(tag)
    missing = [name for name in files if name not in sums]
    if missing:
        raise SetupError(f"Ollama {tag} has no checksum for {', '.join(missing)}, so it wasn't installed.")
    urls = [f"{RELEASES}/download/{tag}/{name}" for name in files]
    sizes = [remote_size(url) for url in urls]
    total = sum(sizes)
    job.update(version=tag, total=total)
    work = tempfile.mkdtemp(prefix="wolfcode-ollama-")
    try:
        _need_space(work, total * 1.05, "the Ollama download")
        if _system().startswith("linux"):
            _need_space(install_location(), total * 3, "Ollama")  # unpacked, it's about 3x the download
        paths, base = [], 0
        for name, url, size in zip(files, urls, sizes):
            path = os.path.join(work, name)
            _download(job, url, path, sums[name], base, total)
            paths.append(path)
            base += size
        job.check()
        _install(job, paths, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    _start(job)


def _install(job, paths, work):
    job.update(phase="installing", detail="Installing Ollama…", done=0, total=0)
    if _system() == "win32":
        try:
            result = subprocess.run([paths[0], "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-"],
                                    capture_output=True, timeout=1800, creationflags=_NO_WINDOW)
        except (OSError, subprocess.SubprocessError) as e:
            raise SetupError(f"Ollama's installer couldn't run: {e}")
        if result.returncode != 0:
            raise SetupError(f"Ollama's installer stopped with code {result.returncode}.")
    elif _system() == "darwin":
        _install_mac(paths[0], work)
    else:
        dest = install_location()
        for path in paths:
            extract_tar_zst(job, path, dest)
        exe = os.path.join(dest, "bin", "ollama")
        if not os.path.isfile(exe):
            raise SetupError("The Ollama download didn't contain the ollama program.")
        os.chmod(exe, 0o755)


def _run_checked(cmd, error):
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.SubprocessError) as e:
        raise SetupError(f"{error} ({e})")
    if result.returncode != 0:
        raise SetupError(f"{error} ({(result.stderr or result.stdout).strip()[:300]})")


def _install_mac(zip_path, work):
    staging = os.path.join(work, "app")
    # ditto keeps the symlinks, permissions and code signature that zipfile would break.
    _run_checked(["ditto", "-x", "-k", zip_path, staging], "Couldn't unpack Ollama")
    app = os.path.join(staging, "Ollama.app")
    _run_checked(["codesign", "--verify", "--deep", "--strict", app], "Ollama.app's signature isn't valid, so it wasn't installed")
    _run_checked(["spctl", "--assess", "--type", "execute", app], "macOS Gatekeeper rejected Ollama.app, so it wasn't installed")
    dest = install_location()
    if os.path.exists(dest):
        raise SetupError(f"{dest} already exists. Open it once, then choose Re-check.")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    shutil.move(app, dest)


class _Counting:
    """A file wrapper that reports how far it has been read."""

    def __init__(self, f, on_read):
        self._f, self._on_read, self.pos = f, on_read, 0

    def read(self, n=-1):
        data = self._f.read(n)
        self.pos += len(data)
        self._on_read(self.pos)
        return data


def extract_tar_zst(job, path, dest):
    """Unpacks a .tar.zst into dest, refusing anything that would land outside it."""
    import tarfile

    import zstandard
    size = os.path.getsize(path) or 1
    name = os.path.basename(path)
    copies = []  # symlinks the file system refused: copied once their targets are unpacked
    with open(path, "rb") as raw:
        counting = _Counting(raw, lambda pos: job.progress("installing", pos, size, f"Unpacking {name}…"))
        with zstandard.ZstdDecompressor().stream_reader(counting) as reader:
            with tarfile.open(fileobj=reader, mode="r|") as tar:
                for member in tar:
                    job.check()
                    if member.issym():
                        # tarfile's own fallback for a refused link seeks backwards: impossible in a stream.
                        member = tarfile.data_filter(member, dest)  # refuses links that point outside dest
                        target = os.path.join(dest, member.name)
                        os.makedirs(os.path.dirname(target), exist_ok=True)
                        if os.path.lexists(target):
                            os.remove(target)
                        try:
                            os.symlink(member.linkname, target)
                        except OSError:
                            copies.append((os.path.join(os.path.dirname(target), member.linkname), target))
                        continue
                    tar.extract(member, dest, filter="data")
    for source, target in copies:
        if os.path.isfile(source):
            shutil.copy2(source, target)


def _start(job):
    """Waits for Ollama's server, starting it if the installer didn't."""
    job.update(phase="starting", detail="Starting Ollama…", done=0, total=0)
    if not hardware.ollama_exe():
        raise SetupError("Ollama was installed, but Wolf Code can't find it. Restart Wolf Code.")
    end = time.monotonic() + 15  # the Windows installer starts Ollama's own app, which starts the server
    while time.monotonic() < end and not hardware.ollama_status()["running"]:
        job.check()
        time.sleep(0.5)
    if not hardware.ollama_status()["running"]:
        started = local_models.start_runtime("ollama", wait=60)
        if not started.get("success"):
            raise SetupError(f"Ollama was installed but didn't start: {started.get('error', '')}")


# ---------------------------------------------------------------- downloading a model

def pull_model(job, model, base=hardware.OLLAMA):
    """Downloads a model with Ollama (/api/pull), reporting bytes across all its layers.
    Cancelling closes the connection, which stops the download (Ollama keeps the part it has)."""
    body = json.dumps({"model": model, "stream": True}).encode()
    totals, done = {}, {}
    job.update(phase="preparing", detail="Starting the download…")
    try:
        with _open(base + "/api/pull", timeout=600, data=body, headers={"Content-Type": "application/json"}) as r:
            for line in r:
                job.check()
                if not line.strip():
                    continue
                msg = json.loads(line)
                if msg.get("error"):
                    raise SetupError(f"Ollama couldn't download {model}: {msg['error']}")
                status = msg.get("status", "")
                if msg.get("digest") and msg.get("total"):
                    totals[msg["digest"]] = msg["total"]
                    done[msg["digest"]] = msg.get("completed", 0)
                    job.progress("downloading", sum(done.values()), sum(totals.values()), status)
                elif status == "success":
                    return
                elif status:
                    finishing = status.startswith(("verifying", "writing", "removing"))
                    job.update(phase="finishing" if finishing else "preparing", detail=status)
    except urllib.error.HTTPError as e:
        try:
            message = json.loads(e.read()).get("error") or str(e)
        except (ValueError, OSError):
            message = str(e)
        raise SetupError(f"Ollama couldn't download {model}: {message}")
    except (urllib.error.URLError, OSError) as e:
        raise SetupError(f"Couldn't download {model}: {getattr(e, 'reason', None) or e}. Is Ollama running?")
    raise SetupError(f"The download of {model} stopped before it finished. Try again: it continues where it stopped.")
