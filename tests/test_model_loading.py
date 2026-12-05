"""Loading a local model is shown in the app (what, how far, how long, where it ended up) instead of a
silent wait; and the model servers Wolf Code starts never open console windows."""
import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from backend import local_models, model_loading
from backend.model_loading import LoadTracker
from backend.model_sessions import ModelSessions
from backend.providers import OllamaClient, ProviderError

SIZE = 2_318_758_051  # qwen2.5-coder:3b


class FakeOllama:
    """Loads take `load_seconds`, during which the fake runner "reads" the model file."""

    def __init__(self, load_seconds=1.2, vram=SIZE, fail=""):
        self.loaded, self.requests, self.read = {}, [], 0
        self.load_seconds, self.vram, self.fail = load_seconds, vram, fail
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _reply(self, data, status=200):
                body = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/api/tags":
                    self._reply({"models": [{"name": "qwen2.5-coder:3b", "size": SIZE}]})
                elif self.path == "/api/ps":
                    self._reply({"models": [{"name": m, "size": SIZE, "size_vram": fake.vram, "context_length": c}
                                            for m, c in fake.loaded.items()]})
                else:
                    self.send_error(404)

            def do_POST(self):
                req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                ctx = (req.get("options") or {}).get("num_ctx")
                fake.requests.append((self.path, ctx, fake.loaded.get(req["model"]) == ctx))
                if self.path == "/api/show":
                    return self._reply({"model_info": {"qwen2.context_length": 32768}})
                if self.path == "/api/generate":
                    if fake.loaded.get(req["model"]) != ctx:
                        steps = 10
                        for i in range(steps):
                            time.sleep(fake.load_seconds / steps)
                            fake.read = SIZE * (i + 1) // steps
                        if fake.fail:
                            return self._reply({"error": fake.fail}, 500)
                        fake.loaded[req["model"]] = ctx
                    return self._reply({"model": req["model"], "done": True, "done_reason": "load"})
                if self.path == "/api/chat":
                    return self._reply({"message": {"content": "ok"}, "done": True, "done_reason": "stop"})
                self.send_error(400)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


@pytest.fixture
def ollama(monkeypatch):
    fake = FakeOllama()
    monkeypatch.setattr(model_loading, "runner_reads", lambda: {4242: fake.read})
    yield fake
    fake.close()


def client_for(fake):
    client = OllamaClient(fake.url)
    client.loads = LoadTracker()
    return client


def complete_in_background(client):
    result = {}

    def run():
        try:
            result["text"] = client.complete("qwen2.5-coder:3b", "system", [{"role": "user", "content": "hi"}])
        except Exception as e:
            result["error"] = e
    thread = threading.Thread(target=run)
    thread.start()
    return thread, result


def test_a_model_load_is_shown_with_its_progress_then_where_it_landed(ollama):
    client = client_for(ollama)
    thread, result = complete_in_background(client)
    seen = []
    while thread.is_alive():
        seen += client.loads.status()["loading"]
        time.sleep(0.05)
    assert result == {"text": "ok"}
    assert seen, "the load was never shown"
    assert {(s["provider"], s["model"], s["sizeBytes"]) for s in seen} == {("ollama", "qwen2.5-coder:3b", SIZE)}
    progress = [s["progress"] for s in seen]
    assert progress == sorted(progress) and 0 < progress[-1] <= 0.99  # moves forward, never claims done early
    last = client.loads.status()["last"]
    assert last["ok"] and last["model"] == "qwen2.5-coder:3b" and last["seconds"] >= 1.0
    assert last["sizeBytes"] == SIZE and last["gpuPercent"] == 100
    # The chat request found the model already loaded with its context window: no second load.
    chat = [r for r in ollama.requests if r[0] == "/api/chat"]
    assert chat and all(already for _, _, already in chat)


def test_a_model_already_in_memory_shows_nothing(ollama):
    client = client_for(ollama)
    client.complete("qwen2.5-coder:3b", "system", [{"role": "user", "content": "hi"}])  # loads it
    client.loads = LoadTracker()
    thread, result = complete_in_background(client)
    while thread.is_alive():
        assert client.loads.status()["loading"] == []
        time.sleep(0.02)
    assert result == {"text": "ok"} and client.loads.status() == {"loading": [], "last": None}


def test_a_load_that_fails_is_reported(monkeypatch):
    fake = FakeOllama(load_seconds=0.2, fail="model requires more system memory (9.1 GiB) than is available")
    monkeypatch.setattr(model_loading, "runner_reads", lambda: {})
    try:
        client = client_for(fake)
        with pytest.raises(ProviderError, match="more system memory"):
            client.complete("qwen2.5-coder:3b", "system", [{"role": "user", "content": "hi"}])
        last = client.loads.status()["last"]
        assert last["ok"] is False and "more system memory" in last["error"]
    finally:
        fake.close()


def test_a_model_split_between_gpu_and_ram_says_so(monkeypatch):
    fake = FakeOllama(load_seconds=0.9, vram=SIZE * 6 // 10)
    monkeypatch.setattr(model_loading, "runner_reads", lambda: {})  # e.g. macOS: no progress, elapsed time only
    try:
        client = client_for(fake)
        thread, _ = complete_in_background(client)
        seen = []
        while thread.is_alive():
            seen += client.loads.status()["loading"]
            time.sleep(0.05)
        assert seen and all(s["progress"] is None for s in seen)
        assert client.loads.status()["last"]["gpuPercent"] == 60
    finally:
        fake.close()


def test_lm_studio_loads_are_watched_until_the_model_is_loaded(monkeypatch):
    state = {"loaded": False}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            body = json.dumps({"data": [{"id": "qwen3-8b", "state": "loaded" if state["loaded"] else "not-loaded"}]})
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body.encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/v1"
    try:
        sessions = ModelSessions()
        with sessions.use("lmstudio", url, "qwen3-8b"):  # the first request makes LM Studio load it
            time.sleep(0.7)
            loading = sessions.loads.status()["loading"]
            assert [(m["provider"], m["model"], m["progress"]) for m in loading] == [("lmstudio", "qwen3-8b", None)]
            state["loaded"] = True
            time.sleep(1.2)
            assert sessions.loads.status()["loading"] == []  # loaded: the answer is still being written
            assert sessions.loads.status()["last"]["ok"]
    finally:
        server.shutdown()


def test_runner_reads_work_on_this_os():
    reads = model_loading.runner_reads()
    assert isinstance(reads, dict) and all(isinstance(v, int) for v in reads.values())


# ---- the model servers Wolf Code starts ----

@pytest.mark.skipif(sys.platform != "win32", reason="console windows are a Windows thing")
def test_a_started_server_gets_a_hidden_console_its_runners_inherit():
    detached, no_window = 0x00000008, 0x08000000
    assert local_models.SERVER_FLAGS & no_window
    # A detached server has no console, so each runner it starts would open a visible one.
    assert not local_models.SERVER_FLAGS & detached


def _alive(pid):
    if sys.platform == "win32":
        import ctypes
        k32 = ctypes.WinDLL("kernel32")
        k32.OpenProcess.restype = ctypes.c_void_p
        handle = k32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        code = ctypes.c_ulong()
        k32.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))
        k32.CloseHandle(ctypes.c_void_p(handle))
        return code.value == 259  # STILL_ACTIVE
    import os
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:  # a zombie (exited, not yet reaped) counts as gone
        with open(f"/proc/{pid}/stat") as f:
            return f.read().split(")")[-1].split()[0] != "Z"
    except OSError:
        return True


def test_stopping_a_server_also_stops_the_runners_it_started():
    """A runner left behind would keep its model in memory after Wolf Code closes."""
    server_code = ("import subprocess, sys, time\n"
                   "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                   "print(child.pid, flush=True)\n"
                   "time.sleep(60)\n")
    server = subprocess.Popen([sys.executable, "-c", server_code], stdout=subprocess.PIPE, text=True,
                              creationflags=local_models.SERVER_FLAGS, start_new_session=sys.platform != "win32")
    runner = int(server.stdout.readline())
    assert _alive(runner)
    local_models._end_process_tree(server)
    end = time.monotonic() + 10
    while _alive(runner) and time.monotonic() < end:
        time.sleep(0.1)
    assert server.poll() is not None and not _alive(runner)
