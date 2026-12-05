"""
Shows a local model loading, so the user sees what the wait is for.

Ollama loads a model on the first request that needs it, and again when a request needs a bigger
context window. OllamaClient asks for that load on its own first (an empty /api/generate: Ollama
loads the model with the same settings and returns), so the load has a clear start and end. While it
runs, the progress is how much of the model file Ollama's runner process has read, out of the file's
size (Windows and Linux; elsewhere the UI shows the elapsed time only). LM Studio also loads on the
first request: there ModelSessions watches its model list until the model shows as loaded.
"""
import json
import os
import sys
import threading
import time
import urllib.request
from contextlib import contextmanager

SHOW_AFTER = 0.3  # seconds: a "load" shorter than this was a model already in memory: nothing to show
REAL_LOAD = 0.8   # seconds: starting a runner takes longer than this, so a shorter call loaded nothing
SHOW_DONE = 6     # seconds the result stays available for the UI
# Ollama's runner processes across versions (and the server, which reads only a little of the file).
RUNNER_NAMES = {"llama-server", "ollama_llama_server", "ollama"}


def _canonical(pid, model):
    return model if pid != "ollama" or ":" in model else f"{model}:latest"


# ---- how much of the model file the runner has read ----

def runner_reads():
    """{pid: bytes read so far} for Ollama's processes; {} where this can't be measured."""
    try:
        if sys.platform == "win32":
            return _windows_reads()
        if sys.platform.startswith("linux"):
            return _linux_reads()
    except Exception:
        return {}
    return {}


def _windows_reads():
    import ctypes
    import ctypes.wintypes as wt

    class Entry(ctypes.Structure):
        _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wt.DWORD), ("cntThreads", wt.DWORD),
                    ("th32ParentProcessID", wt.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]

    class IoCounters(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in
                    ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                     "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
    k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
    k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(Entry)]
    k32.OpenProcess.restype = wt.HANDLE
    k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    k32.GetProcessIoCounters.argtypes = [wt.HANDLE, ctypes.POINTER(IoCounters)]
    k32.CloseHandle.argtypes = [wt.HANDLE]

    snap = k32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if not snap or snap == ctypes.c_void_p(-1).value:
        return {}
    pids = []
    try:
        entry = Entry()
        entry.dwSize = ctypes.sizeof(Entry)
        ok = k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            if os.path.splitext(entry.szExeFile)[0].lower() in RUNNER_NAMES:
                pids.append(entry.th32ProcessID)
            ok = k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        k32.CloseHandle(snap)
    reads = {}
    for pid in pids:
        handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            continue
        try:
            io = IoCounters()
            if k32.GetProcessIoCounters(handle, ctypes.byref(io)):
                reads[pid] = io.ReadTransferCount
        finally:
            k32.CloseHandle(handle)
    return reads


def _linux_reads():
    names = {n[:15] for n in RUNNER_NAMES}  # /proc/<pid>/comm is cut to 15 characters
    reads = {}
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/comm") as f:
                if f.read().strip() not in names:
                    continue
            with open(f"/proc/{entry}/io") as f:  # not readable if Ollama runs as another user
                for line in f:
                    if line.startswith("rchar:"):
                        reads[int(entry)] = int(line.split()[1])
        except (OSError, ValueError):
            continue
    return reads


def read_progress(base, size):
    """Fraction of the model file read since the load started (0..0.99), or None if not measurable."""
    if not size:
        return None
    now = runner_reads()
    if not now:
        return None
    read = max(n - base.get(pid, 0) for pid, n in now.items())
    return round(min(max(read / size, 0.0), 0.99), 3)


# ---- what the UI shows ----

def _get(url, timeout=1.5):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.load(r)


def model_size(pid, root, model):
    """Size in bytes of the model on disk, or None."""
    try:
        if pid == "ollama":
            want = _canonical(pid, model)
            return next((m.get("size") for m in _get(root + "/api/tags").get("models", [])
                         if _canonical(pid, m.get("name", "")) == want), None)
    except Exception:
        return None
    return None


def memory_split(pid, root, model):
    """(size, size in GPU memory) of the loaded model, from Ollama's /api/ps; (None, None) otherwise."""
    try:
        if pid == "ollama":
            want = _canonical(pid, model)
            for m in _get(root + "/api/ps").get("models", []):
                if _canonical(pid, m.get("name") or m.get("model", "")) == want:
                    return m.get("size"), m.get("size_vram")
    except Exception:
        pass
    return None, None


class LoadTracker:
    """Model loads in progress and the last one that finished, polled by the UI."""

    def __init__(self):
        self._lock = threading.Lock()
        self._active = {}
        self._sizes = {}
        self._last = None

    @contextmanager
    def track(self, pid, root, model):
        load = {"provider": pid, "root": root, "model": model, "start": time.monotonic(),
                "base": runner_reads() if pid == "ollama" else {}}
        token = object()
        with self._lock:
            self._active[token] = load
        error = None
        try:
            yield
        except BaseException as e:
            error = e
            raise
        finally:
            with self._lock:
                self._active.pop(token, None)
            seconds = time.monotonic() - load["start"]
            if seconds >= REAL_LOAD or (error is not None and not isinstance(error, GeneratorExit)):
                self._finish(load, seconds, error)

    def _size(self, load):
        key = (load["provider"], load["root"], load["model"])
        if key not in self._sizes:
            self._sizes[key] = model_size(*key)
        return self._sizes[key]

    def _finish(self, load, seconds, error):
        done = {"provider": load["provider"], "model": load["model"], "seconds": round(seconds, 1),
                "ok": error is None, "error": str(error)[:300] if error is not None else "",
                "sizeBytes": None, "gpuPercent": None, "at": time.monotonic()}
        if error is None:
            size, vram = memory_split(load["provider"], load["root"], load["model"])
            if size:
                done["sizeBytes"] = size
                done["gpuPercent"] = round(100 * (vram or 0) / size)
        with self._lock:
            self._last = done

    def status(self):
        """{"loading": [...], "last": {...} or None} for the UI."""
        now = time.monotonic()
        with self._lock:
            active = sorted((dict(load) for load in self._active.values() if now - load["start"] >= SHOW_AFTER),
                            key=lambda load: load["start"])
            last = dict(self._last) if self._last and now - self._last["at"] < SHOW_DONE else None
        loading, seen = [], set()
        for load in active:  # parallel requests wait for the same load: show it once
            key = (load["provider"], _canonical(load["provider"], load["model"]))
            if key in seen:
                continue
            seen.add(key)
            size = self._size(load)
            progress = read_progress(load["base"], size) if load["provider"] == "ollama" else None
            loading.append({"provider": load["provider"], "model": load["model"],
                            "seconds": round(now - load["start"], 1), "sizeBytes": size, "progress": progress})
        if last:
            last["ago"] = round(now - last.pop("at"), 1)
        return {"loading": loading, "last": last}
