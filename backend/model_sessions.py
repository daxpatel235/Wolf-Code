"""
Local models Wolf Code loads, so it can let go of them again:

  - when the app closes, the models it loaded are unloaded, and an Ollama / LM Studio server that
    Wolf Code itself started is stopped (if nothing else is loaded in it);
  - while the app is open, a model it loaded that sits idle is offered for unloading.

A model that was already in memory when Wolf Code first used it belongs to another app (a terminal
`ollama run`, Open WebUI, LM Studio's chat...) and is never unloaded. The same goes for servers
Wolf Code didn't start.
"""
import json
import re
import subprocess
import sys
import threading
import time
import urllib.request
from contextlib import contextmanager

from . import local_models
from .model_loading import LoadTracker

MANAGED = ("ollama", "lmstudio")
DEFAULT_URLS = {"ollama": "http://127.0.0.1:11434", "lmstudio": "http://127.0.0.1:1234"}
_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def _root(pid, base_url):
    root = re.sub(r"/v1/?$", "", (base_url or DEFAULT_URLS.get(pid, "")).rstrip("/"))
    return root.replace("//localhost", "//127.0.0.1")


def _same(pid, a, b):
    """Ollama reads "qwen2.5-coder" as "qwen2.5-coder:latest"."""
    if pid == "ollama":
        a, b = (n if ":" in n else f"{n}:latest" for n in (a, b))
    return a == b


def loaded_models(pid, base_url):
    """Names of the models the server has in memory now; None if it can't tell (or isn't running)."""
    root = _root(pid, base_url)
    try:
        if pid == "ollama":
            with urllib.request.urlopen(root + "/api/ps", timeout=1.5) as r:
                return {m.get("name") or m.get("model", "") for m in json.load(r).get("models", [])}
        if pid == "lmstudio":
            with urllib.request.urlopen(root + "/api/v0/models", timeout=1.5) as r:
                return {m.get("id", "") for m in json.load(r).get("data", []) if m.get("state") == "loaded"}
    except Exception:
        return None
    return None


def is_loaded(pid, base_url, model):
    loaded = loaded_models(pid, base_url)
    return None if loaded is None else any(_same(pid, model, n) for n in loaded)


def unload(pid, base_url, model):
    """Frees the model's memory. True if the server accepted."""
    try:
        if pid == "ollama":  # what `ollama stop` does
            body = json.dumps({"model": model, "keep_alive": 0}).encode()
            req = urllib.request.Request(_root(pid, base_url) + "/api/generate", data=body,
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=15).close()
            return True
        if pid == "lmstudio":  # LM Studio's web API has no unload: its CLI does
            exe = local_models.lms_cli()
            if not exe:
                return False
            return subprocess.run([exe, "unload", model], capture_output=True, timeout=30,
                                  creationflags=_NO_WINDOW).returncode == 0
    except (OSError, subprocess.SubprocessError, ValueError):
        return False
    return False


class ModelSessions:
    def __init__(self):
        self._lock = threading.Lock()
        # (provider, base_url, model) -> {"ours", "busy", "last", "snoozed"}
        self._models = {}
        self.loads = LoadTracker()  # loads in progress, for the UI (Ollama's are tracked by its client)

    @staticmethod
    def _id(key):
        return "|".join(key)

    @contextmanager
    def use(self, pid, base_url, model):
        """Wrap every piece of work sent to a local model (a debug run, an analysis, a question)."""
        if pid not in MANAGED or not model:
            yield
            return
        key = (pid, base_url or "", model)
        loaded = is_loaded(pid, base_url, model)
        with self._lock:
            entry = self._models.get(key)
            if entry is None:
                # Ours only if it was positively not in memory: this work is what loads it.
                entry = self._models[key] = {"ours": loaded is False, "busy": 0, "last": time.time(), "snoozed": False}
            elif loaded is False:
                entry["ours"] = True  # the server had unloaded it: this work loads it again
            entry["busy"] += 1
            entry["snoozed"] = False
        finished = threading.Event()
        if pid == "lmstudio" and loaded is False:
            threading.Thread(target=self._watch_load, args=(pid, base_url, model, finished), daemon=True).start()
        try:
            yield
        finally:
            finished.set()
            with self._lock:
                entry["busy"] -= 1
                entry["last"] = time.time()

    def _watch_load(self, pid, base_url, model, finished, limit=900):
        """LM Studio loads a model on the first request, with no load call to wait on: the load lasts
        until its model list shows the model as loaded (or the work ends)."""
        with self.loads.track(pid, _root(pid, base_url), model):
            end = time.monotonic() + limit
            while not finished.wait(0.5) and time.monotonic() < end:
                if is_loaded(pid, base_url, model):
                    return

    def idle(self, minutes):
        """Models Wolf Code loaded that are still in memory but unused for `minutes` or more."""
        now = time.time()
        with self._lock:
            candidates = [(k, e["last"]) for k, e in self._models.items()
                          if e["ours"] and not e["busy"] and not e["snoozed"] and now - e["last"] >= minutes * 60]
        idle = []
        for (pid, base_url, model), last in candidates:
            if is_loaded(pid, base_url, model):
                idle.append({"id": self._id((pid, base_url, model)), "provider": pid, "model": model,
                             "idleMinutes": int((now - last) // 60)})
        return idle

    def _keys(self, ids):
        wanted = set(ids or [])
        with self._lock:
            return [k for k in self._models if self._id(k) in wanted]

    def unload(self, ids):
        """Unloads these models (ids from idle()). Returns the names that were unloaded."""
        done = []
        for pid, base_url, model in self._keys(ids):
            with self._lock:
                if self._models[(pid, base_url, model)]["busy"]:
                    continue  # a run started since the question was asked
            if unload(pid, base_url, model):
                done.append(model)
        return done

    def keep(self, ids):
        """"Keep loaded": don't ask again until the model is used again."""
        for key in self._keys(ids):
            with self._lock:
                self._models[key]["snoozed"] = True

    def shutdown(self):
        """The app is closing: unload the models it loaded, then stop servers it started if nothing
        else is loaded in them. Returns what was done, for the log."""
        with self._lock:
            ours = [k for k, e in self._models.items() if e["ours"]]
        unloaded = [model for pid, base_url, model in ours
                    if is_loaded(pid, base_url, model) and unload(pid, base_url, model)]
        stopped = []
        for name in local_models.started_runtimes():
            end = time.monotonic() + 3  # unloading finishes a moment after the request returns
            while loaded_models(name, None) and time.monotonic() < end:
                time.sleep(0.2)
            if loaded_models(name, None) == set() and local_models.stop_runtime(name):
                stopped.append(name)
        return {"unloaded": unloaded, "stopped": stopped}
