"""
User settings and app-data storage.

Everything Wolf Code writes for itself (settings, backups, analysis cache) lives in
a per-user folder, never next to the source code or inside the .exe:
  Windows: %APPDATA%\\WolfCode
  macOS/Linux: ~/.config/WolfCode

API keys are stored per provider (bring your own key) and are never sent to the UI.
"""
import copy
import json
import os
import threading

from .providers import PROVIDERS, env_key, is_local

DEFAULT_PROVIDER = "ollama"  # local-first: works offline, no API key
CHECK_CATEGORIES = ("bugs", "security", "performance", "style")
THEMES = ("system", "dark", "light")

DEFAULTS = {
    "provider": DEFAULT_PROVIDER,
    "keys": {},        # provider id -> API key
    "models": {},      # provider id -> chosen model
    "base_urls": {},   # provider id -> custom base URL (local servers)
    "temperature": 0.2,
    "analyze_only": False,
    "concurrency": 3,
    "skip_unchanged": True,
    "checks": {"bugs": True, "security": True, "performance": True, "style": False},
    "theme": "system",
    "model_dirs": [],  # extra folders searched for local models
    "context_tokens": 0,  # 0 = automatic (from the model and the GPU memory); else a fixed window
    # Folder -> "run" | "check": the user's answer to "run this project's tests?". Debug runs the
    # project's code (pytest, its .venv Python, model-written fixes) only where the answer is "run".
    "test_folders": {},
    "unload_on_exit": True,  # closing Wolf Code unloads the local models it loaded
    "idle_minutes": 10,      # ask about a model Wolf Code loaded that sat unused this long (0 = never)
    "setup_done": False,     # the first-launch setup (install Ollama, download a model) was finished or skipped
}
TEST_CHOICES = ("run", "check")
IDLE_CHOICES = (0, 5, 10, 30, 60)
MAX_CONCURRENCY = 16


def app_data_dir():
    """The folder holds API keys and backups of the user's code: on macOS and Linux only the
    user may open it (Windows already limits %APPDATA% to its user)."""
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    path = os.path.join(base, "WolfCode")
    os.makedirs(path, mode=0o700, exist_ok=True)
    if os.name == "posix":
        try:
            os.chmod(path, 0o700)  # also folders created by older versions with the default mode
        except OSError:
            pass
    return path


def atomic_write_json(path, data):
    """Writes data readable and writable by the user only (settings hold API keys)."""
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
    with open(fd, "w", encoding="utf-8") as f:
        if os.name == "posix":
            os.fchmod(f.fileno(), 0o600)  # a leftover .tmp keeps its old mode otherwise
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def _hint(key):
    return f"{key[:4]}…{key[-4:]}" if len(key) > 8 else ""


class Settings:
    def __init__(self, path=None):
        self.path = path or os.path.join(app_data_dir(), "settings.json")
        self._lock = threading.Lock()
        self._data = self._load()

    def _load(self):
        data = copy.deepcopy(DEFAULTS)
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                stored = json.load(f)
        except (OSError, ValueError):
            return data
        for key, value in stored.items():
            if key == "checks" and isinstance(value, dict):
                data["checks"].update({k: bool(v) for k, v in value.items() if k in CHECK_CATEGORIES})
            elif key in ("keys", "models", "base_urls") and isinstance(value, dict):
                data[key].update({k: str(v) for k, v in value.items() if k in PROVIDERS and v})
            elif key == "test_folders":
                data[key] = ({str(k): v for k, v in value.items() if v in TEST_CHOICES}
                             if isinstance(value, dict) else {})
            elif key == "model_dirs":
                data[key] = [str(d) for d in value if isinstance(d, str) and d] if isinstance(value, list) else []
            elif key in DEFAULTS:
                data[key] = value
        if data["provider"] not in PROVIDERS:
            data["provider"] = DEFAULT_PROVIDER
        return data

    def get(self, key):
        with self._lock:
            return copy.deepcopy(self._data[key])

    def snapshot(self):
        with self._lock:
            return copy.deepcopy(self._data)

    # ---- per provider ----

    def key_for(self, provider_id):
        """Returns (key, source). Local providers need no key."""
        stored = self.get("keys").get(provider_id, "")
        if stored:
            return stored, "settings"
        env = env_key(provider_id)
        if env:
            return env, "environment"
        return "", ""

    def model_for(self, provider_id):
        return self.get("models").get(provider_id) or (PROVIDERS[provider_id]["models"] or [""])[0]

    def base_url_for(self, provider_id):
        return self.get("base_urls").get(provider_id) or PROVIDERS[provider_id].get("base_url")

    def is_configured(self, provider_id):
        return is_local(provider_id) or bool(self.key_for(provider_id)[0])

    # ---- running a project's tests ----

    @staticmethod
    def _folder_key(folder):
        return os.path.normcase(os.path.abspath(folder))

    def test_choice(self, folder):
        """'run' or 'check' as the user answered for this folder, '' if they haven't been asked."""
        if not folder:
            return ""
        return self.get("test_folders").get(self._folder_key(folder), "")

    def set_test_choice(self, folder, choice):
        """Remembers the answer for a folder; '' forgets it (the user is asked again)."""
        if not folder or choice not in TEST_CHOICES + ("",):
            raise ValueError("Choose 'run' or 'check' for a folder")
        with self._lock:
            folders = self._data["test_folders"]
            if choice:
                folders[self._folder_key(folder)] = choice
            else:
                folders.pop(self._folder_key(folder), None)
            atomic_write_json(self.path, self._data)

    # ---- active provider (what analysis and chat use) ----

    def provider(self):
        return self.get("provider")

    def api_key(self):
        return self.key_for(self.provider())[0]

    def model(self):
        return self.model_for(self.provider())

    def providers_public(self):
        """Provider list for the UI. Keys are masked."""
        out = []
        for pid, info in PROVIDERS.items():
            key, source = self.key_for(pid)
            out.append({
                "id": pid, "name": info["name"], "local": bool(info.get("local")),
                "hasKey": bool(key), "keyHint": _hint(key), "keySource": source,
                "configured": self.is_configured(pid),
                "model": self.model_for(pid), "suggestedModels": info["models"],
                "keyUrl": info.get("key_url", ""), "keyPrefix": info.get("key_prefix", ""),
                "baseUrl": self.base_url_for(pid) or "",
            })
        return out

    def public(self):
        """Settings safe to send to the UI: keys are never included."""
        data = self.snapshot()
        data.pop("keys", None)
        key, source = self.key_for(data["provider"])
        data["api_key"] = ""
        data["has_key"] = bool(key)
        data["key_hint"] = _hint(key)
        data["key_source"] = source
        data["model"] = self.model_for(data["provider"])
        data["provider_name"] = PROVIDERS[data["provider"]]["name"]
        data["local"] = is_local(data["provider"])
        return data

    def update(self, changes):
        """Validates and saves the given changes. An empty key keeps the stored one."""
        with self._lock:
            data = self._data
            if "provider" in changes:
                if changes["provider"] not in PROVIDERS:
                    raise ValueError(f"Unknown provider: {changes['provider']}")
                data["provider"] = changes["provider"]
            target = changes.get("for_provider") or data["provider"]
            if target not in PROVIDERS:
                raise ValueError(f"Unknown provider: {target}")
            if "api_key" in changes:
                key = str(changes["api_key"] or "").strip()
                if key:
                    data["keys"][target] = key
            if changes.get("clear_api_key"):
                data["keys"].pop(target, None)
            if "model" in changes and str(changes["model"]).strip():
                data["models"][target] = str(changes["model"]).strip()
            if "base_url" in changes:
                url = str(changes["base_url"] or "").strip()
                if url:
                    data["base_urls"][target] = url
                else:
                    data["base_urls"].pop(target, None)
            if "temperature" in changes:
                data["temperature"] = min(1.0, max(0.0, float(changes["temperature"])))
            if "concurrency" in changes:
                data["concurrency"] = min(MAX_CONCURRENCY, max(1, int(changes["concurrency"])))
            if "context_tokens" in changes:
                tokens = int(changes["context_tokens"] or 0)
                data["context_tokens"] = 0 if tokens <= 0 else min(2_097_152, max(2048, tokens))
            for flag in ("analyze_only", "skip_unchanged", "unload_on_exit", "setup_done"):
                if flag in changes:
                    data[flag] = bool(changes[flag])
            if "idle_minutes" in changes:
                minutes = int(changes["idle_minutes"] or 0)
                if minutes not in IDLE_CHOICES:
                    raise ValueError(f"idle_minutes must be one of {IDLE_CHOICES}")
                data["idle_minutes"] = minutes
            if isinstance(changes.get("model_dirs"), list):
                dirs = []
                for d in changes["model_dirs"]:
                    if isinstance(d, str) and d.strip() and d.strip() not in dirs:
                        dirs.append(d.strip())
                data["model_dirs"] = dirs
            if changes.get("theme") in THEMES:
                data["theme"] = changes["theme"]
            if isinstance(changes.get("checks"), dict):
                for k, v in changes["checks"].items():
                    if k in CHECK_CATEGORIES:
                        data["checks"][k] = bool(v)
            atomic_write_json(self.path, data)
