"""Local models Wolf Code loads are let go: unloaded on exit, offered for unloading when idle.
Models another app loaded, and servers Wolf Code didn't start, are never touched."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from backend import local_models, model_sessions
from backend.model_sessions import ModelSessions


class FakeOllama:
    """/api/ps lists what's loaded; /api/generate with keep_alive 0 unloads (like `ollama stop`)."""

    def __init__(self):
        self.loaded, self.unload_requests = set(), []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _reply(self, data):
                body = json.dumps(data).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/api/ps":
                    self._reply({"models": [{"name": n, "model": n} for n in sorted(fake.loaded)]})
                else:
                    self.send_error(404)

            def do_POST(self):
                req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/api/generate" and req.get("keep_alive") == 0:
                    fake.unload_requests.append(req["model"])
                    name = req["model"] if ":" in req["model"] else req["model"] + ":latest"
                    fake.loaded.discard(name)
                    self._reply({"done": True})
                else:
                    self.send_error(400)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


@pytest.fixture
def ollama(monkeypatch):
    fake = FakeOllama()
    monkeypatch.setitem(model_sessions.DEFAULT_URLS, "ollama", fake.url[:-3])
    monkeypatch.setattr(local_models, "_started", {})
    yield fake
    fake.close()


def use(sessions, fake, model):
    """One piece of work: the model is loaded by the request, like a real chat call."""
    with sessions.use("ollama", fake.url, model):
        fake.loaded.add(model if ":" in model else model + ":latest")


def test_a_model_wolf_code_loaded_is_offered_when_idle_and_unloaded(ollama):
    sessions = ModelSessions()
    use(sessions, ollama, "qwen2.5-coder:3b")
    idle = sessions.idle(0)
    assert [(m["provider"], m["model"]) for m in idle] == [("ollama", "qwen2.5-coder:3b")]
    assert sessions.idle(10) == []  # not idle long enough yet
    assert sessions.unload([idle[0]["id"]]) == ["qwen2.5-coder:3b"]
    assert ollama.unload_requests == ["qwen2.5-coder:3b"] and not ollama.loaded
    assert sessions.idle(0) == []  # no longer in memory


def test_a_model_another_app_loaded_is_never_touched(ollama):
    ollama.loaded.add("llama3.3:70b")  # e.g. `ollama run` in a terminal
    sessions = ModelSessions()
    use(sessions, ollama, "llama3.3:70b")
    assert sessions.idle(0) == []
    assert sessions.shutdown() == {"unloaded": [], "stopped": []}
    assert ollama.unload_requests == [] and ollama.loaded == {"llama3.3:70b"}


def test_a_model_in_use_is_not_idle_and_keep_waits_for_the_next_use(ollama):
    sessions = ModelSessions()
    with sessions.use("ollama", ollama.url, "qwen3:8b"):
        ollama.loaded.add("qwen3:8b")
        assert sessions.idle(0) == []  # a debug run is using it
    ids = [m["id"] for m in sessions.idle(0)]
    assert ids
    sessions.keep(ids)
    assert sessions.idle(0) == []  # "Keep loaded": not asked again...
    use(sessions, ollama, "qwen3:8b")
    assert [m["model"] for m in sessions.idle(0)] == ["qwen3:8b"]  # ...until it is used again


def test_closing_unloads_our_models_and_stops_a_server_we_started(ollama, monkeypatch):
    stopped = []
    monkeypatch.setattr(local_models, "_started", {"ollama": object()})
    monkeypatch.setattr(local_models, "stop_runtime", lambda name: stopped.append(name) or True)
    sessions = ModelSessions()
    use(sessions, ollama, "qwen2.5-coder")  # Ollama reads this as qwen2.5-coder:latest
    assert sessions.shutdown() == {"unloaded": ["qwen2.5-coder"], "stopped": ["ollama"]}
    assert stopped == ["ollama"] and not ollama.loaded


def test_a_server_we_started_keeps_running_while_other_models_use_it(ollama, monkeypatch):
    monkeypatch.setattr(local_models, "_started", {"ollama": object()})
    monkeypatch.setattr(local_models, "stop_runtime", lambda name: pytest.fail("must not stop"))
    ollama.loaded.add("someone-elses:7b")
    sessions = ModelSessions()
    use(sessions, ollama, "qwen3:4b")
    done = sessions.shutdown()
    assert done == {"unloaded": ["qwen3:4b"], "stopped": []} and ollama.loaded == {"someone-elses:7b"}


def test_cloud_models_and_unreachable_servers_are_ignored(monkeypatch):
    sessions = ModelSessions()
    with sessions.use("anthropic", None, "claude-opus-5-5"):
        pass
    monkeypatch.setitem(model_sessions.DEFAULT_URLS, "ollama", "http://127.0.0.1:9")
    with sessions.use("ollama", "http://127.0.0.1:9/v1", "qwen3:4b"):  # can't tell: not ours
        pass
    assert sessions.idle(0) == [] and sessions.shutdown() == {"unloaded": [], "stopped": []}
