import logging
import os
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.request

import webview

from . import ai_setup, git_tools, hardware, local_models, model_profile, providers, verify
from .model_sessions import ModelSessions
from .agent import Cancelled, DebugAgent
from .ai_service import AIService, _error_text
from .config import Settings
from .diffing import apply_hunks, clean_fix, compute_hunks, match_newlines
from .file_manager import FileManager
from .storage import AnalysisCache, BackupStore, sha256_text
from .version import __version__
from .window_chrome import FRAMELESS, WindowChrome

# Bump when the prompt changes so cached results from the old prompt aren't reused.
PROMPT_VERSION = 3

log = logging.getLogger("wolfcode")

# Folders never shown in the workspace explorer.
HIDDEN_DIRS = {"node_modules", "__pycache__", ".git", "venv", ".venv", "env", "dist", "build",
               ".idea", ".vscode", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".next", "target"}
MAX_EDITOR_BYTES = 2_000_000


def _key(path):
    return os.path.normcase(os.path.abspath(path))


def _same_text(a, b):
    norm = lambda t: t.lstrip("﻿").replace("\r\n", "\n")
    return norm(a) == norm(b)


class ApiBridge:
    def __init__(self):
        self._file_manager = FileManager()
        self._ai = AIService()
        self._client_factory = providers.make_client  # replaced by a fake in tests
        self._hardware = None
        self._chrome = WindowChrome()
        self._settings = Settings()
        self._backups = BackupStore()
        self._cache = AnalysisCache()
        self._window = None
        self._lock = threading.Lock()
        self._analyses = {}   # path key -> last analysis of the file this session (for review + chat)
        self._applied = {}    # path key -> {"path", "pre_text"}: files changed this session (for git commit)
        self._runs = {}       # debug agent runs: id -> {"agent", "done", "result", "error", "cancel"}
        self._profiles = {}   # (provider, model, context override, concurrency) -> (time, model profile)
        self._sessions = ModelSessions()  # local models this app loaded: unloaded on exit / when idle
        self._setup = ai_setup.Job()      # installing Ollama / downloading a model, from the setup screen

    def get_version(self):
        return __version__

    def files_from_paths(self, paths):
        """Queue entries for dropped paths: folders are scanned, other files filtered by extension."""
        found = []
        for path in paths or []:
            if os.path.isdir(path):
                found.extend(self._file_manager.scan_folder(path))
            elif os.path.isfile(path) and self._file_manager._is_valid_file(path):
                details = self._file_manager.get_file_details(path)
                if details:
                    found.append(details)
        return found

    def set_window(self, window):
        """Allows the bridge to access window features like file dialogs."""
        self._window = window

    # ==========================
    # Connection & app
    # ==========================

    def check_connection(self):
        """True if the active provider can be reached: always for local models, else needs internet."""
        if providers.is_local(self._settings.provider()):
            return True
        try:
            socket.create_connection(("8.8.8.8", 53), timeout=3).close()
            return True
        except OSError:
            return False

    def check_api_key(self):
        return self._settings.is_configured(self._settings.provider())

    def _local_server_up(self, pid):
        """True if the local model server answers (any HTTP reply counts). A running server answers
        in milliseconds; Windows takes ~1-2 s to report a refused connection, hence the short timeout."""
        root = re.sub(r"/v1/?$", "", (self._settings.base_url_for(pid) or "").rstrip("/"))
        root = root.replace("//localhost", "//127.0.0.1")
        try:
            urllib.request.urlopen(root + ("/api/version" if pid == "ollama" else "/v1/models"), timeout=0.8).close()
            return True
        except urllib.error.HTTPError:
            return True
        except Exception:
            return False

    def get_status(self):
        """One summary for the status bar: which provider/model and whether it's usable."""
        pid = self._settings.provider()
        online = self.check_connection()
        configured = self.check_api_key()
        server_up = self._local_server_up(pid) if providers.is_local(pid) else True
        name = providers.PROVIDERS[pid]["name"].replace(" (local)", "")
        message = ("Ready" if online and configured and server_up
                   else "No internet connection" if not online
                   else "Add an API key in Settings" if not configured
                   else f"{name} isn't running. Start it in Settings → Local AI & GPU")
        online = online and server_up
        return {"provider": pid, "providerName": providers.PROVIDERS[pid]["name"],
                "model": self._settings.model(), "local": providers.is_local(pid),
                "online": online, "configured": configured, "ready": online and configured, "message": message}

    def _client(self, provider_id=None):
        """A chat client for the given (default: active) provider, or None if it has no key.
        The active provider's client is tuned to the active model's profile (context window,
        part size, parallel requests), so any model on any machine gets settings that suit it."""
        pid = provider_id or self._settings.provider()
        key, _ = self._settings.key_for(pid)
        if not key and not providers.is_local(pid):
            return None
        client = self._client_factory(pid, key, self._settings.base_url_for(pid))
        if provider_id is None and client is not None:
            profile = self._profile(pid, self._settings.model())
            client.chunk_chars = profile["chunkChars"]
            client.parallel = profile["parallel"]
            if hasattr(client, "ctx_limit"):
                client.ctx_limit = profile["context"]
        if client is not None and hasattr(client, "loads"):
            client.loads = self._sessions.loads
        return client

    def _profile(self, pid, model):
        """The model's profile, cached briefly: free GPU memory changes as models load."""
        local = providers.is_local(pid)
        override = int(self._settings.get("context_tokens") or 0)
        concurrency = int(self._settings.get("concurrency") or 1)
        key = (pid, model, override, concurrency)
        cached = self._profiles.get(key)
        if cached and time.time() - cached[0] < 30:
            return cached[1]
        facts = size_gb = free_gb = None
        if local:
            facts, size_gb = model_profile.probe(pid, self._settings.base_url_for(pid), model)
            try:
                free_gb = hardware.free_model_memory_gb(self.hardware_info())
            except Exception:
                free_gb = None
        profile = model_profile.build(local, facts, size_gb, free_gb, override, concurrency)
        profile.update({"provider": pid, "model": model})
        self._profiles[key] = (time.time(), profile)
        return profile

    def model_profile(self):
        """How the active model will be used: context window, part size, parallel requests."""
        try:
            return self._profile(self._settings.provider(), self._settings.model())
        except Exception as e:
            log.exception("model profile")
            return {"error": _error_text(e)}

    def quit_app(self):
        try:
            if self._window:
                self._window.destroy()
        finally:
            sys.exit(0)

    # ==========================
    # Local models this app loaded
    # ==========================

    def _model_use(self):
        """Wraps work sent to the active model, so the app knows which local models it loaded."""
        pid = self._settings.provider()
        return self._sessions.use(pid, self._settings.base_url_for(pid), self._settings.model())

    def model_load_status(self):
        """Local models loading now (with progress where it can be measured) and the last load that
        finished (polled by the UI)."""
        try:
            return self._sessions.loads.status()
        except Exception:
            log.exception("model load status")
            return {"loading": [], "last": None}

    def idle_models(self):
        """Local models this app loaded that sit unused in memory (polled by the UI)."""
        minutes = int(self._settings.get("idle_minutes") or 0)
        return self._sessions.idle(minutes) if minutes else []

    def unload_models(self, ids):
        unloaded = self._sessions.unload(ids)
        return {"success": bool(unloaded), "unloaded": unloaded,
                "error": "" if unloaded else "The model server didn't unload it"}

    def keep_models(self, ids):
        self._sessions.keep(ids)
        return True

    def shutdown(self):
        """Called by main.py when the window has closed."""
        if not self._settings.get("unload_on_exit"):
            return {"unloaded": [], "stopped": []}
        done = self._sessions.shutdown()
        if done["unloaded"] or done["stopped"]:
            log.info("On exit: unloaded %s, stopped %s", done["unloaded"] or "nothing", done["stopped"] or "nothing")
        return done

    # ==========================
    # Window (custom title bar)
    # ==========================

    def attach_window(self, title=None):
        """Called by main.py once the window is shown, and again by any window call that comes
        first (the UI can ask before main.py gets there). Attaching twice is a no-op."""
        if self._window:
            self._chrome.attach(self._window, title or getattr(self._window, "title", "Wolf Code"))

    def window_info(self):
        # Always report frameless on Windows: the window has no native buttons, so the UI must
        # draw its own even if the native handle isn't found yet.
        self.attach_window()
        return {"frameless": FRAMELESS, "maximized": self._chrome.maximized, "platform": sys.platform}

    def window_minimize(self):
        if self._window:
            self._window.minimize()

    def window_toggle_maximize(self):
        if FRAMELESS:
            self.attach_window()
            return self._chrome.toggle_maximize()
        return False

    def window_set_bounds(self, x, y, width, height):
        self.attach_window()
        return self._chrome.set_bounds(x, y, width, height)

    def window_close(self):
        self.quit_app()

    # ==========================
    # Settings
    # ==========================

    def get_settings(self):
        return self._settings.public()

    def save_settings(self, changes):
        try:
            self._settings.update(changes or {})
            return {"success": True, "settings": self._settings.public()}
        except (ValueError, TypeError, OSError) as e:
            return {"success": False, "error": str(e)}

    def list_providers(self):
        return self._settings.providers_public()

    def list_models(self, provider_id=None):
        """Live model list for a provider (falls back to the suggested models)."""
        pid = provider_id or self._settings.provider()
        fallback = providers.PROVIDERS.get(pid, {}).get("models", [])
        try:
            client = self._client(pid)
            if client is None:
                return {"success": False, "models": fallback, "error": "No API key"}
            ids = providers.chat_models(client.list_models())
            return {"success": True, "models": ids or fallback}
        except Exception as e:
            return {"success": False, "models": fallback, "error": _error_text(e)}

    def test_provider(self, provider_id):
        """Checks a provider's key (or local server) by listing its models."""
        result = self.list_models(provider_id)
        if result["success"]:
            return {"success": True, "message": f"Connected · {len(result['models'])} models available",
                    "models": result["models"]}
        return {"success": False, "error": result.get("error", "Connection failed")}

    def hardware_info(self, refresh=False):
        """GPU/RAM/CPU and the local models that fit. Detected once per session unless refreshed."""
        if self._hardware is None or refresh:
            self._hardware = hardware.detect()
        else:
            self._hardware["ollama"] = hardware.ollama_status()
        return self._hardware

    def hardware_live(self):
        """Current GPU/CPU/RAM usage and the models loaded in Ollama (polled while the
        hardware panel is open)."""
        try:
            return hardware.live()
        except Exception as e:
            log.exception("hardware live")
            return {"error": _error_text(e), "gpus": [], "ollama": []}

    # ---- first-launch setup: install Ollama, download a model ----

    def _ai_ready(self, ollama):
        """Whether the active provider can be used now, without any setup."""
        pid = self._settings.provider()
        if not providers.is_local(pid):
            return self._settings.is_configured(pid)
        if pid == "ollama":
            return ollama["running"] and bool(ollama["models"])
        return self._local_server_up(pid)

    def _amd_gpu(self, hw):
        return any(g.get("vendor") == "AMD" and not g.get("integrated") for g in (hw or {}).get("gpus", []))

    def setup_info(self):
        """What the setup screen needs: is setup needed, what's installed, what fits this PC."""
        try:
            hw = self.hardware_info()
        except Exception:
            log.exception("setup: hardware")
            hw = {"ollama": hardware.ollama_status(), "recommendations": []}
        ollama = hw["ollama"]
        return {
            "needed": not self._settings.get("setup_done") and not self._ai_ready(ollama),
            "platform": sys.platform,
            "canInstall": bool(ai_setup.ollama_files(self._amd_gpu(hw))),
            "installLocation": ai_setup.install_location(),
            "ollama": ollama,
            "lmstudio": bool(local_models.lms_cli()) or local_models._port_open(1234),
            "accelerator": (hw.get("accelerator") or {}).get("label", ""),
            "recommendations": hw.get("recommendations", []),
            "job": self._setup.state(),
        }

    def setup_download_size(self):
        """Bytes Ollama's download takes here (asks GitHub; None when offline)."""
        return ai_setup.download_size(self._amd_gpu(self._hardware))

    def setup_install_ollama(self):
        if hardware.ollama_exe():
            return {"success": False, "error": "Ollama is already installed."}
        amd = self._amd_gpu(self._hardware)
        if not self._setup.start("install", lambda job: ai_setup.install_ollama(job, amd)):
            return {"success": False, "error": "Wait for the current download to finish."}
        return {"success": True, "job": self._setup.state()}

    def setup_pull_model(self, model, use=True):
        """Downloads a model with Ollama; with use=True it becomes the active model when done."""
        model = str(model or "").strip()
        if not re.fullmatch(r"[\w.\-/:]+", model):
            return {"success": False, "error": "Not a model name"}

        def work(job):
            ai_setup.pull_model(job, model, self._ollama_root())
            if use:
                self._settings.update({"provider": "ollama", "model": model})

        if not self._setup.start("pull", work, model=model):
            return {"success": False, "error": "Wait for the current download to finish."}
        return {"success": True, "job": self._setup.state()}

    def _ollama_root(self):
        url = self._settings.base_url_for("ollama") or hardware.OLLAMA
        return re.sub(r"/v1/?$", "", url.rstrip("/")).replace("//localhost", "//127.0.0.1")

    def setup_job(self):
        """The install or download in progress (or the last one), polled by the UI."""
        return self._setup.state()

    def setup_cancel(self):
        self._setup.cancel()
        return True

    def setup_complete(self):
        """The user finished or skipped the setup screen: don't show it on its own again."""
        self._settings.update({"setup_done": True})
        return self._settings.public()

    # ---- local models already on this PC ----

    def scan_local_models(self, deep=False):
        """Finds local models from any app (Ollama, LM Studio, Jan, GPT4All, HF cache, loose .gguf
        files) and running local servers. deep=True searches every fixed drive."""
        try:
            hw = self.hardware_info()
        except Exception:
            hw = None
        return local_models.scan(self._settings.get("model_dirs"), deep=bool(deep), hw=hw)

    def start_local_runtime(self, name):
        return local_models.start_runtime(name)

    def import_local_model(self, path):
        """Makes a found .gguf / Hugging Face model usable by registering it with Ollama."""
        return local_models.import_to_ollama(path)

    def add_model_folder(self):
        """Asks for a folder to search for models, saves it, and rescans."""
        if not self._window:
            return None
        picked = self._window.create_file_dialog(webview.FOLDER_DIALOG)
        if not picked:
            return None
        dirs = self._settings.get("model_dirs")
        self._settings.update({"model_dirs": dirs + [picked[0]]})
        return self.scan_local_models()

    def remove_model_folder(self, path):
        self._settings.update({"model_dirs": [d for d in self._settings.get("model_dirs") if d != path]})
        return self.scan_local_models()

    def clear_cache(self):
        self._cache.clear()
        return True

    # ==========================
    # Workspace (explorer + editor)
    # ==========================

    def open_workspace(self):
        """Asks for a folder and returns its top-level entries for the explorer."""
        if not self._window:
            return None
        picked = self._window.create_file_dialog(webview.FOLDER_DIALOG)
        if not picked:
            return None
        root = os.path.abspath(picked[0])
        return {"root": root, "name": os.path.basename(root) or root, "entries": self.list_dir(root)}

    def list_dir(self, path):
        """One folder level for the explorer tree: folders first, then files, alphabetically."""
        try:
            names = os.listdir(path)
        except OSError:
            return []
        entries = []
        for name in names:
            full = os.path.join(path, name)
            is_dir = os.path.isdir(full)
            if is_dir and (name in HIDDEN_DIRS or name.startswith(".")):
                continue
            entry = {"name": name, "path": full, "isDir": is_dir}
            if not is_dir:
                entry["supported"] = self._file_manager._is_valid_file(name)
                entry["language"] = self._file_manager._detect_language(name)
            entries.append(entry)
        entries.sort(key=lambda e: (not e["isDir"], e["name"].lower()))
        return entries

    def read_file(self, path):
        """File text for the editor."""
        try:
            if os.path.getsize(path) > MAX_EDITOR_BYTES:
                return {"success": False, "error": "File is too large to open (over 2 MB)."}
            content = self._file_manager.read_file_content(path)
        except (OSError, ValueError) as e:
            return {"success": False, "error": str(e)}
        return {"success": True, "content": content, "language": self._file_manager._detect_language(path)}

    # ==========================
    # File selection
    # ==========================

    def select_folder(self):
        if not self._window:
            return []
        folder_path = self._window.create_file_dialog(webview.FOLDER_DIALOG)
        if folder_path:
            return self._file_manager.scan_folder(folder_path[0])
        return []

    def select_files(self):
        if not self._window:
            return []
        file_paths = self._window.create_file_dialog(
            webview.OPEN_DIALOG,
            allow_multiple=True,
            file_types=self._file_manager.dialog_filter(),
        )
        valid_files = []
        for path in file_paths or []:
            details = self._file_manager.get_file_details(path)
            if details:
                valid_files.append(details)
        return valid_files

    # ==========================
    # Analysis
    # ==========================

    def _fingerprint(self, language):
        s = self._settings.snapshot()
        checks = ",".join(k for k, v in sorted(s["checks"].items()) if v)
        return f"v{PROMPT_VERSION}|{s['provider']}|{self._settings.model()}|{checks}|{language}"

    def start_analysis(self, file_path, language="auto"):
        """
        Analyzes one file. Nothing is written to disk: the fix comes back as
        hunks for the user to review, then apply_fix() writes the accepted ones.
        """
        name = os.path.basename(file_path)
        try:
            code = self._file_manager.read_file_content(file_path)
        except (OSError, ValueError) as e:
            return {"success": False, "error": str(e)}

        if not language or language == "auto":
            language = self._file_manager._detect_language(name)

        content_hash = sha256_text(code)
        fingerprint = self._fingerprint(language)
        s = self._settings.snapshot()

        result = self._cache.get(file_path, content_hash, fingerprint) if s["skip_unchanged"] else None
        cached = result is not None
        if not cached:
            try:
                client = self._client()
            except Exception as e:
                return {"success": False, "error": f"Could not start the AI client: {_error_text(e)}"}
            with self._model_use():
                result = self._ai.analyze_code(
                    client, self._settings.model(), code, name, language,
                    temperature=s["temperature"], checks=s["checks"],
                )
            if not result["success"]:
                return result
            if not result.get("warnings"):  # don't cache partial results
                self._cache.put(file_path, content_hash, fingerprint, result)

        # Blank-line/whitespace reshuffles, dropped comments and unexplained deletions aren't fixes.
        issue_lines = [e["line"] for e in result.get("errors", []) if e.get("line")]
        fixed = clean_fix(code, match_newlines(result.get("fixedCode") or code, code), issue_lines)
        hunks = compute_hunks(code, fixed)

        with self._lock:
            self._analyses[_key(file_path)] = {
                "path": file_path, "name": name, "language": language,
                "code": code, "fixed": fixed, "hash": content_hash, "result": result,
            }

        return {
            "success": True,
            "errors": result.get("errors", []),
            "summary": result.get("summary", ""),
            "warnings": result.get("warnings", []),
            "chunks": result.get("chunks", 1),
            "cached": cached,
            "language": language,
            "code": code,
            "fixed": fixed,
            "hunks": hunks,
            "analyzeOnly": s["analyze_only"],
        }

    # ==========================
    # Debug agent (review -> check -> test -> repair)
    # ==========================

    @staticmethod
    def _project_root(paths, root):
        """The folder whose tests check the fixes: the open workspace if every file is in it, else the
        files' shared folder. None for scattered files (their common folder could be a whole drive)."""
        def inside(path, folder):
            try:
                return os.path.commonpath([_key(path), _key(folder)]) == _key(folder)
            except ValueError:
                return False

        if root and os.path.isdir(root) and all(inside(p, root) for p in paths):
            return root
        folders = {os.path.dirname(os.path.abspath(p)) for p in paths}
        return folders.pop() if len(folders) == 1 else None

    def test_permission(self, paths, root=None):
        """The folder whose tests Debug would run for these files, whether it has tests, and the
        user's answer for it ('run', 'check' or '' = ask). Only looks at file names: runs nothing."""
        paths = [p for p in paths or [] if os.path.isfile(p)]
        project = self._project_root(paths, root) if paths else None
        return {"folder": project or "", "hasTests": verify.has_python_tests(project),
                "choice": self._settings.test_choice(project)}

    def set_test_permission(self, folder, choice):
        """Remembers whether Debug may run this folder's tests ('run' / 'check'; '' asks again)."""
        try:
            self._settings.set_test_choice(folder, choice)
            return {"success": True, "settings": self._settings.public()}
        except (ValueError, OSError) as e:
            return {"success": False, "error": str(e)}

    def start_debug_run(self, paths, root=None):
        """Starts the debug agent on these files in the background. Poll debug_run_status()."""
        paths = [p for p in paths or [] if os.path.isfile(p)]
        if not paths:
            return {"success": False, "error": "No files to debug."}
        try:
            client = self._client()
        except Exception as e:
            return {"success": False, "error": f"Could not start the AI client: {_error_text(e)}"}
        if client is None:
            return {"success": False, "error": "No AI provider is set up. Add an API key in Settings."}
        s = self._settings.snapshot()
        run_id = os.urandom(6).hex()
        run = {"agent": None, "done": False, "result": None, "error": "", "cancel": threading.Event()}
        project = self._project_root(paths, root)
        agent = DebugAgent(self._ai, client, self._settings.model(), self._file_manager._detect_language,
                           temperature=s["temperature"], checks=s["checks"], cancel_event=run["cancel"],
                           test_choice=self._settings.test_choice(project))
        run["agent"] = agent
        self._runs[run_id] = run

        def work():
            try:
                with self._model_use():
                    result = agent.run(project, paths, read=self._file_manager.read_file_content)
                with self._lock:
                    for path, f in result["files"].items():
                        if f.get("success"):
                            self._analyses[_key(path)] = {
                                "path": path, "name": os.path.basename(path), "language": f["language"],
                                "code": f["code"], "fixed": f["fixed"], "hash": sha256_text(f["code"]), "result": f,
                            }
                for f in result["files"].values():
                    if f.get("success"):
                        f["analyzeOnly"] = s["analyze_only"]
                run["result"] = result
            except Cancelled:
                run["error"] = "Stopped."
            except Exception as e:  # never leave the UI waiting forever
                log.exception("Debug run failed")
                run["error"] = f"The debug run failed: {e}"
            finally:
                run["done"] = True

        threading.Thread(target=work, name=f"debug-{run_id}", daemon=True).start()
        return {"success": True, "runId": run_id, "root": project or ""}

    def debug_run_status(self, run_id):
        run = self._runs.get(run_id)
        if not run:
            return {"success": False, "error": "Unknown run."}
        steps = [dict(s) for s in run["agent"].steps]
        status = {"success": True, "steps": steps, "done": run["done"], "error": run["error"]}
        if run["done"]:
            status["result"] = run["result"]
            self._runs.pop(run_id, None)  # delivered; don't keep finished runs around
        return status

    def cancel_debug_run(self, run_id):
        run = self._runs.get(run_id)
        if run:
            run["cancel"].set()
        return bool(run)

    # ==========================
    # Review, apply, revert
    # ==========================

    def apply_fix(self, file_path, hunk_ids=None):
        """Writes the accepted hunks (all of them if hunk_ids is None), after a backup."""
        if self._settings.get("analyze_only"):
            return {"success": False, "error": "Analyze-only mode is on, so files are never written."}

        with self._lock:
            analysis = self._analyses.get(_key(file_path))
        if not analysis:
            return {"success": False, "error": "No pending fix for this file. Run the analysis again."}

        try:
            current = self._file_manager.read_file_content(file_path)
        except (OSError, ValueError) as e:
            return {"success": False, "error": str(e)}
        if sha256_text(current) != analysis["hash"]:
            return {"success": False, "error": "The file changed after it was analyzed. Run the analysis again."}

        ids = [h["id"] for h in compute_hunks(analysis["code"], analysis["fixed"])] if hunk_ids is None else hunk_ids
        new_text = apply_hunks(analysis["code"], analysis["fixed"], ids)
        if new_text == current:
            return {"success": False, "error": "No changes selected."}

        try:
            bom = self._file_manager.has_bom(file_path)
            backup_id = self._backups.backup(file_path, new_text)
            self._file_manager.save_file_content(file_path, new_text, bom=bom)
        except OSError as e:
            return {"success": False, "error": f"Could not write file: {e}"}

        with self._lock:
            self._analyses.pop(_key(file_path), None)
            self._applied.setdefault(_key(file_path), {"path": file_path, "pre_text": current})
        return {"success": True, "backupId": backup_id, "applied": len(ids),
                "undoCount": self._backups.available_count()}

    def reject_fix(self, file_path):
        with self._lock:
            analysis = self._analyses.get(_key(file_path))
            if analysis:
                analysis["fixed"] = analysis["code"]  # keep it for chat, drop the fix
        return True

    def undo_status(self):
        latest = self._backups.latest()
        return {"count": self._backups.available_count(),
                "latest": os.path.basename(latest["path"]) if latest else ""}

    def revert_last(self, force=False):
        result = self._backups.revert_last(force=bool(force))
        if result.get("success"):
            with self._lock:
                entry = self._applied.get(_key(result["path"]))
                if entry:
                    try:
                        if _same_text(self._file_manager.read_file_content(result["path"]), entry["pre_text"]):
                            self._applied.pop(_key(result["path"]), None)
                    except (OSError, ValueError):
                        pass
        result["undoCount"] = self._backups.available_count()
        return result

    # ==========================
    # Git
    # ==========================

    def git_info(self, path):
        try:
            return git_tools.repo_info(path)
        except (OSError, RuntimeError) as e:
            return {"isRepo": False, "error": str(e)}

    def git_changed_files(self, path):
        root = git_tools.repo_root(path)
        if not root:
            return {"success": False, "error": "Not a git repository."}
        try:
            paths = git_tools.changed_files(root)
        except (OSError, RuntimeError) as e:
            return {"success": False, "error": str(e)}
        files = [self._file_manager.get_file_details(p) for p in paths if self._file_manager._is_valid_file(p)]
        return {"success": True, "root": root, "files": [f for f in files if f]}

    def git_commit_status(self):
        with self._lock:
            applied = list(self._applied.values())
        repos = {}
        for entry in applied:
            root = git_tools.repo_root(entry["path"])
            if root:
                repos.setdefault(root, []).append(entry["path"])
        return {"count": sum(len(v) for v in repos.values()), "repos": len(repos)}

    def commit_fixes(self):
        """
        Commits the files fixed this session to a new branch per repo, then switches
        back so the user's branch is unchanged. Files that weren't clean at HEAD
        before the fix are skipped, so none of the user's own edits move branches.
        """
        with self._lock:
            applied = list(self._applied.items())

        by_repo, skipped = {}, []
        for key, entry in applied:
            path = entry["path"]
            root = git_tools.repo_root(path)
            if not root:
                continue
            name = os.path.basename(path)
            head = git_tools.head_text(root, path)
            if head is None:
                skipped.append(f"{name} (not committed in git yet)")
            elif not _same_text(head, entry["pre_text"]):
                skipped.append(f"{name} (had your own uncommitted changes)")
            else:
                by_repo.setdefault(root, []).append((key, path))

        if not by_repo:
            return {"success": False, "skipped": skipped,
                    "error": "No fixed files can be committed." + (" Skipped: " + ", ".join(skipped) if skipped else "")}

        results = []
        for root, items in by_repo.items():
            paths = [p for _, p in items]
            message = "Wolf Code fixes\n\n" + "\n".join(f"- {git_tools.rel_path(p, root)}" for p in paths)
            try:
                info = git_tools.commit_to_new_branch(root, paths, message)
            except (OSError, RuntimeError) as e:
                results.append({"repo": os.path.basename(root), "success": False, "error": str(e)})
                continue
            with self._lock:
                for key, _ in items:
                    self._applied.pop(key, None)
            results.append({"repo": os.path.basename(root), "success": True, "files": len(paths), **info})

        return {"success": any(r["success"] for r in results), "results": results, "skipped": skipped}

    # ==========================
    # Follow-up questions
    # ==========================

    def ask_question(self, file_path, question, history=None):
        with self._lock:
            analysis = self._analyses.get(_key(file_path))
        if analysis:
            code, result, language = analysis["code"], analysis["result"], analysis["language"]
        else:
            # The fix was applied; answer about the file as it is now.
            try:
                code = self._file_manager.read_file_content(file_path)
            except (OSError, ValueError) as e:
                return {"success": False, "error": str(e)}
            result = {"summary": "(fix applied since)", "errors": []}
            language = self._file_manager._detect_language(file_path)

        try:
            client = self._client()
        except Exception as e:
            return {"success": False, "error": f"Could not start the AI client: {_error_text(e)}"}
        with self._model_use():
            return self._ai.ask(client, self._settings.model(), question, os.path.basename(file_path),
                                language, code, result, history=history)

    # ==========================
    # Report
    # ==========================

    def save_report(self, filename, content):
        if not self._window:
            return False
        save_path = self._window.create_file_dialog(
            webview.SAVE_DIALOG, save_filename=filename, file_types=('HTML Files (*.html)',)
        )
        if save_path:
            try:
                final_path = save_path if isinstance(save_path, str) else save_path[0]
                with open(final_path, 'w', encoding='utf-8') as f:
                    f.write(content)
                return True
            except OSError:
                return False
        return False
