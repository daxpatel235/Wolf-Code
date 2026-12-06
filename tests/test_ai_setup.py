"""First-launch setup: installing Ollama from its official release (checked against the published
checksums before anything runs) and downloading a model, with progress, cancelling and clear errors."""
import hashlib
import io
import json
import os
import shutil
import tarfile
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from backend import ai_setup

zstandard = pytest.importorskip("zstandard")
TAG = "v9.9.9"


def tar_zst(files, links=()):
    """A .tar.zst like Ollama's Linux download: {path: bytes}, plus (link, target) symlinks."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o755 if name.startswith("bin/") else 0o644
            tar.addfile(info, io.BytesIO(data))
        for link, target in links:
            info = tarfile.TarInfo(link)
            info.type, info.linkname = tarfile.SYMTYPE, target
            tar.addfile(info)
    return zstandard.ZstdCompressor().compress(raw.getvalue())


class FakeGitHub:
    """/latest redirects to the release's tag page; /download/<tag>/<file> serves its files."""

    def __init__(self, assets, sums=None, delay=0.0):
        self.assets, self.delay, self.requests = assets, delay, []
        sums = sums or {name: hashlib.sha256(data).hexdigest() for name, data in assets.items()}
        self.assets["sha256sum.txt"] = "".join(f"{h}  ./{n}\n" for n, h in sums.items()).encode()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _serve(self, body):
                if self.path == "/latest":
                    self.send_response(302)
                    self.send_header("Location", f"/tag/{TAG}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if self.path == f"/tag/{TAG}":
                    data = b"release page"
                else:
                    name = self.path.removeprefix(f"/download/{TAG}/")
                    data = fake.assets.get(name)
                    if data is None:
                        self.send_error(404)
                        return
                fake.requests.append((self.command, self.path))
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if body:
                    for i in range(0, len(data), 4096):
                        self.wfile.write(data[i:i + 4096])
                        if fake.delay:
                            time.sleep(fake.delay)

            def do_HEAD(self):
                self._serve(False)

            def do_GET(self):
                try:
                    self._serve(True)
                except (ConnectionError, OSError):
                    pass  # the client cancelled

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


@pytest.fixture
def linux(monkeypatch):
    """The Linux install path, into a temp folder instead of ~/.local, with the server start skipped."""
    dest = tempfile.mkdtemp()
    started = []
    monkeypatch.setattr(ai_setup, "_system", lambda: "linux")
    # The archive the tests serve is the x86 one; CI's Macs (and some PCs) are ARM.
    monkeypatch.setattr(ai_setup.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(ai_setup, "install_location", lambda system=None: dest)
    monkeypatch.setattr(ai_setup, "_start", lambda job: started.append(True))
    yield dest, started
    shutil.rmtree(dest, ignore_errors=True)


def serve(monkeypatch, assets, **kw):
    fake = FakeGitHub(assets, **kw)
    monkeypatch.setattr(ai_setup, "RELEASES", fake.url)
    return fake


def run(job, work, kind="install"):
    seen = []
    assert job.start(kind, work)
    end = time.monotonic() + 120
    while job.busy():
        assert time.monotonic() < end, f"the job didn't finish: {job.state()}"
        seen.append(job.state())
        time.sleep(0.01)
    return job.state(), seen


ARCHIVE = {"bin/ollama": b"#!/bin/sh\necho ollama\n", "lib/ollama/libggml-base.so.1": b"\0" * 300_000}


def test_files_for_each_system():
    assert ai_setup.ollama_files(system="win32") == ["OllamaSetup.exe"]
    assert ai_setup.ollama_files(system="darwin") == ["Ollama-darwin.zip"]
    assert ai_setup.ollama_files(system="linux", machine="x86_64") == ["ollama-linux-amd64.tar.zst"]
    assert ai_setup.ollama_files(system="linux", machine="aarch64") == ["ollama-linux-arm64.tar.zst"]
    # AMD GPUs need Ollama's ROCm libraries, a separate download
    assert ai_setup.ollama_files(True, system="linux", machine="x86_64")[-1] == "ollama-linux-amd64-rocm.tar.zst"
    assert ai_setup.ollama_files(system="freebsd14") == []


def test_ollama_is_downloaded_checked_and_unpacked(monkeypatch, linux):
    dest, started = linux
    fake = serve(monkeypatch, {"ollama-linux-amd64.tar.zst": tar_zst(ARCHIVE, [("lib/ollama/libggml-base.so", "libggml-base.so.1")])})
    progress = []

    class Recording(ai_setup.Job):
        def progress(self, phase, done, total, detail=None):
            progress.append((phase, done, total))
            super().progress(phase, done, total, detail)

    try:
        state, _ = run(Recording(), ai_setup.install_ollama)
    finally:
        fake.close()
    assert state["ok"], state["error"]
    assert state["version"] == TAG and started == [True]
    with open(os.path.join(dest, "bin", "ollama"), "rb") as f:
        assert f.read() == ARCHIVE["bin/ollama"]
    assert os.path.getsize(os.path.join(dest, "lib", "ollama", "libggml-base.so.1")) == 300_000
    link = os.path.join(dest, "lib", "ollama", "libggml-base.so")
    if os.name == "posix":
        assert os.access(os.path.join(dest, "bin", "ollama"), os.X_OK)
        assert os.readlink(link) == "libggml-base.so.1"
    else:  # no symlink rights: a copy of the target instead
        assert os.path.getsize(link) == 300_000
    assert ("GET", f"/download/{TAG}/sha256sum.txt") in fake.requests  # pinned to the release it checked
    size = len(fake.assets["ollama-linux-amd64.tar.zst"])
    assert ("downloading", size, size) in progress  # bytes of the whole download
    assert any(p[0] == "installing" for p in progress)  # then unpacking, with its own progress


def test_a_download_that_does_not_match_the_checksum_installs_nothing(monkeypatch, linux):
    dest, started = linux
    archive = tar_zst(ARCHIVE)
    fake = serve(monkeypatch, {"ollama-linux-amd64.tar.zst": archive},
                 sums={"ollama-linux-amd64.tar.zst": hashlib.sha256(b"something else").hexdigest()})
    try:
        state, _ = run(ai_setup.Job(), ai_setup.install_ollama)
    finally:
        fake.close()
    assert not state["ok"] and "checksum" in state["error"]
    assert os.listdir(dest) == [] and started == []


def test_an_archive_that_writes_outside_its_folder_is_refused(monkeypatch, linux):
    dest, _ = linux
    outside = os.path.join(os.path.dirname(dest), "wolfcode-evil.txt")
    fake = serve(monkeypatch, {"ollama-linux-amd64.tar.zst": tar_zst({"../wolfcode-evil.txt": b"x"})})
    try:
        state, _ = run(ai_setup.Job(), ai_setup.install_ollama)
    finally:
        fake.close()
    assert not state["ok"] and not os.path.exists(outside)


def test_a_link_that_points_outside_its_folder_is_refused(monkeypatch, linux):
    dest, _ = linux
    fake = serve(monkeypatch, {"ollama-linux-amd64.tar.zst": tar_zst(ARCHIVE, [("lib/ollama/evil", "../../../../etc/passwd")])})
    try:
        state, _ = run(ai_setup.Job(), ai_setup.install_ollama)
    finally:
        fake.close()
    assert not state["ok"] and not os.path.lexists(os.path.join(dest, "lib", "ollama", "evil"))


def test_cancelling_stops_the_download(monkeypatch, linux):
    dest, started = linux
    fake = serve(monkeypatch, {"ollama-linux-amd64.tar.zst": os.urandom(2_000_000)}, delay=0.01)
    try:
        job = ai_setup.Job()
        assert job.start("install", ai_setup.install_ollama)
        end = time.monotonic() + 60
        while job.state()["done"] == 0:  # wait until the download has begun
            state = job.state()
            assert not state["finished"], f"the job ended before downloading: {state['error']}"
            assert time.monotonic() < end, f"the download didn't start: {state}"
            time.sleep(0.01)
        job.cancel()
        while job.busy():
            assert time.monotonic() < end, f"cancelling didn't stop the job: {job.state()}"
            time.sleep(0.01)
    finally:
        fake.close()
    state = job.state()
    assert state["cancelled"] and not state["ok"] and started == [] and os.listdir(dest) == []


def test_without_internet_the_message_says_so(monkeypatch, linux):
    monkeypatch.setattr(ai_setup, "RELEASES", "http://127.0.0.1:9")
    state, _ = run(ai_setup.Job(), ai_setup.install_ollama)
    assert not state["ok"] and "internet" in state["error"]


def test_windows_runs_ollamas_installer_silently_without_a_window(monkeypatch):
    calls = []

    class Done:
        returncode = 0

    monkeypatch.setattr(ai_setup, "_system", lambda: "win32")
    monkeypatch.setattr(ai_setup.subprocess, "run", lambda cmd, **kw: calls.append((cmd, kw)) or Done())
    job = ai_setup.Job()
    job.start("install", lambda j: ai_setup._install(j, [r"C:\t\OllamaSetup.exe"], r"C:\t"))
    while job.busy():
        time.sleep(0.01)
    assert job.state()["ok"]
    (cmd, kw), = calls
    assert cmd == [r"C:\t\OllamaSetup.exe", "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-"]
    assert kw["creationflags"] == ai_setup._NO_WINDOW


def test_one_job_at_a_time():
    job, release = ai_setup.Job(), threading.Event()
    assert job.start("pull", lambda j: release.wait(5))
    assert not job.start("install", lambda j: None)  # "wait for the current download"
    release.set()
    while job.busy():
        time.sleep(0.01)
    assert job.start("install", lambda j: None)


# ---- downloading a model ----

class FakePull:
    def __init__(self, lines):
        self.lines, self.bodies = lines, []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                fake.bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.end_headers()
                for line in fake.lines:
                    self.wfile.write((json.dumps(line) + "\n").encode())
                    self.wfile.flush()
                    time.sleep(0.02)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


def test_a_model_download_reports_bytes_across_its_layers():
    fake = FakePull([{"status": "pulling manifest"}]
                    + [{"status": "pulling aaa", "digest": "sha256:aaa", "total": 4_000, "completed": c} for c in (0, 2_000, 4_000)]
                    + [{"status": "pulling bbb", "digest": "sha256:bbb", "total": 1_000, "completed": c} for c in (500, 1_000)]
                    + [{"status": "verifying sha256 digest"}, {"status": "writing manifest"}, {"status": "success"}])
    try:
        state, seen = run(ai_setup.Job(), lambda job: ai_setup.pull_model(job, "qwen3:4b", fake.url), kind="pull")
    finally:
        fake.server.shutdown()
    assert state["ok"] and fake.bodies == [{"model": "qwen3:4b", "stream": True}]
    totals = {s["total"] for s in seen if s["phase"] == "downloading"}
    assert 5_000 in totals  # both layers counted
    assert any(s["phase"] == "finishing" for s in seen)


def test_a_model_that_does_not_exist_says_why():
    fake = FakePull([{"status": "pulling manifest"}, {"error": "pull model manifest: file does not exist"}])
    try:
        state, _ = run(ai_setup.Job(), lambda job: ai_setup.pull_model(job, "nope:1b", fake.url), kind="pull")
    finally:
        fake.server.shutdown()
    assert not state["ok"] and "file does not exist" in state["error"] and "nope:1b" in state["error"]


# ---- the setup screen's decisions (bridge) ----

@pytest.fixture
def bridge(monkeypatch):
    path = tempfile.mkdtemp()
    monkeypatch.setenv("APPDATA", path)
    for name in ("GROQ_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    from backend.bridge import ApiBridge
    b = ApiBridge()
    b._hardware = {"gpus": [], "recommendations": [], "ollama": {"installed": False, "running": False, "models": []}}
    monkeypatch.setattr(b, "hardware_info", lambda refresh=False: b._hardware)
    yield b
    shutil.rmtree(path, ignore_errors=True)


def test_setup_opens_once_for_a_new_user_without_ai(bridge):
    assert bridge.setup_info()["needed"]  # fresh install, Ollama (the default) not installed
    bridge.setup_complete()                # finished or skipped
    assert not bridge.setup_info()["needed"]


def test_setup_is_not_shown_to_someone_who_already_has_a_model(bridge):
    bridge._hardware["ollama"] = {"installed": True, "running": True, "models": ["qwen2.5-coder:7b"]}
    assert not bridge.setup_info()["needed"]


def test_setup_refuses_odd_model_names(bridge):
    assert not bridge.setup_pull_model("qwen3:4b; rm -rf /")["success"]
