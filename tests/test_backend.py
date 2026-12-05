import json
import os
import shutil
import subprocess
import tempfile

import pytest

from backend.ai_service import (AIService, _strip_line_numbers, parse_reply_with_code, split_into_chunks,
                                with_retry)
from backend.diffing import apply_hunks, clean_fix, compute_hunks, match_newlines
from backend.providers import parse_json_loose


@pytest.fixture
def appdata(monkeypatch):
    """Points the app-data folder (settings, backups, cache) at a temp dir."""
    path = tempfile.mkdtemp()
    monkeypatch.setenv("APPDATA", path)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    yield path
    shutil.rmtree(path, ignore_errors=True)


BIG_CODE = "".join(f"def f{i}():\n" + "    x = 1\n" * 40 + "\n" for i in range(60))


class FakeClient:
    """Stands in for a provider's ChatClient. The 2nd call returns a fix that drops code."""

    def __init__(self):
        self.calls = 0

    def complete(self, model, system, messages, max_tokens=16000, temperature=None, json_mode=False):
        self.calls += 1
        prompt = messages[-1]["content"]
        numbered = prompt.split("\nCODE:\n", 1)[1].split("\n\nReply with one JSON object", 1)[0].split("\n")
        first = int(numbered[0].split(" | ", 1)[0])
        lines = [ln.split(" | ", 1)[1] if " | " in ln else "" for ln in numbered]
        body = "\n".join(lines) + "\n"
        fixed = body[:50] if self.calls == 2 else body.replace("x = 1", "x = 2", 1)
        return json.dumps({
            # the second line of the part, by its file line number (as the prompt shows it)
            "errors": [{"line": first + 1, "type": "T", "severity": "HIGH", "description": "d", "fix": "f"}],
            "fixedCode": fixed,
            "summary": "s",
        })

    def list_models(self):
        return ["model-a", "whisper-large", "model-b"]


# ---------- chunking ----------

def test_chunks_round_trip_and_split_at_definitions():
    chunks = split_into_chunks(BIG_CODE, 2000)
    assert len(chunks) > 1
    assert "".join(text for _, text in chunks) == BIG_CODE
    assert all(text.startswith("def ") for _, text in chunks)
    assert all(len(text) <= 2000 for _, text in chunks)
    lines = BIG_CODE.splitlines(keepends=True)
    for start, text in chunks:
        assert lines[start - 1] == text.splitlines(keepends=True)[0]


def test_small_file_is_one_chunk():
    assert split_into_chunks("x = 1\n", 2000) == [(1, "x = 1\n")]


# ---------- analysis ----------

def test_large_file_analyzed_in_parts_and_never_truncated():
    service = AIService()
    service.CHUNK_CHARS = 2000
    client = FakeClient()
    result = service.analyze_code(client, "m", BIG_CODE, "big.py", "Python")
    chunks = split_into_chunks(BIG_CODE, 2000)

    assert result["success"]
    assert result["chunks"] == len(chunks) == client.calls
    # the chunk whose fix dropped code is kept as-is, with a warning
    assert len(result["warnings"]) == 1 and "incomplete" in result["warnings"][0]
    assert result["fixedCode"].count("\n") == BIG_CODE.count("\n")
    # issue line numbers are mapped back to whole-file lines
    assert [e["line"] for e in result["errors"]] == [start + 1 for start, _ in chunks]
    assert result["errors"][0]["severity"] == "high"


def test_prompt_numbers_lines_with_file_line_numbers():
    prompt = AIService()._build_prompt("a = 1\nb = 2\n", "f.py", "Python", {"bugs": True}, 41, 90, "z = 0\n")
    assert "  40 | z = 0" in prompt          # earlier context, read-only
    assert "  41 | a = 1\n  42 | b = 2" in prompt
    assert "lines 41-42 of 90" in prompt


def test_local_reply_with_code_block_is_parsed():
    reply = ('Here you go.\n```json\n{"errors": [{"line": 3, "type": "T", "severity": "high", '
             '"description": "d", "fix": "f"}], "summary": "s"}\n```\n\n```python\n'
             'q = "it\'s \\"quoted\\""\nx = 2\n```\n')
    data = parse_reply_with_code(reply)
    assert data["errors"][0]["line"] == 3 and data["summary"] == "s"
    assert data["fixedCode"] == 'q = "it\'s \\"quoted\\""\nx = 2\n'   # no JSON escaping needed
    assert "fixedCode" not in parse_reply_with_code('{"errors": [], "summary": "ok"}')


def test_local_clients_get_the_code_block_prompt():
    prompt = AIService()._build_prompt("x = 1\n", "f.py", "Python", {"bugs": True}, 1, 0, "", code_block=True)
    assert "```python block" in prompt and '"fixedCode"' not in prompt
    prompt = AIService()._build_prompt("x = 1\n", "f.py", "Python", {"bugs": True}, 1, 0, "")
    assert '"fixedCode"' in prompt


def test_copied_line_number_prefixes_are_removed_from_the_fix():
    assert _strip_line_numbers("   1 | def f():\n   2 |     return 1\n   3 | \n") == "def f():\n    return 1\n\n"
    plain = "x = 1\nprint('a | b')\n"
    assert _strip_line_numbers(plain) == plain


def test_local_models_analyze_in_smaller_parts():
    from backend import providers
    assert providers.make_client("ollama", "", None).chunk_chars == providers.LOCAL_CHUNK_CHARS
    assert isinstance(providers.make_client("ollama", "", None), providers.OllamaClient)
    assert getattr(providers.make_client("groq", "k", None), "chunk_chars", None) is None


def test_ollama_context_window_fits_prompt_and_reply():
    from backend.providers import OllamaClient
    client = OllamaClient("http://localhost:11434/v1")
    assert client.root == "http://127.0.0.1:11434"  # no IPv6-first lookup delay on Windows
    client._trained_ctx["m"] = 32768
    assert client.context_for("m", 1500, 16000)[0] == 4096        # small prompt: the minimum
    ctx, prompt_tokens = client.context_for("m", 18000, 16000)       # ~6k tokens in, as much out
    assert ctx >= 2 * prompt_tokens and ctx & (ctx - 1) == 0       # power of two: fewer model reloads
    client._trained_ctx["small"] = 8192
    assert client.context_for("small", 60000, 16000)[0] == 8192   # never past what the model supports
    # A model with a 1M window on a big GPU gets a big window; the profile's limit caps it.
    client._trained_ctx["long"] = 1_048_576
    assert client.context_for("long", 600_000, 200_000)[0] == 524_288
    client.ctx_limit = 65536
    assert client.context_for("long", 600_000, 200_000)[0] == 65536


def test_ollama_not_running_yet_does_not_pin_the_context(monkeypatch):
    from backend.providers import OllamaClient, ProviderError
    client = OllamaClient("http://localhost:11434/v1")
    replies = [ProviderError("Could not reach Ollama"), {"model_info": {"qwen2.context_length": 32768}}]

    def post(path, body, timeout):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(client, "_post", post)
    assert client.trained_context("m") == OllamaClient.UNKNOWN_CTX  # Ollama still starting
    assert client.trained_context("m") == 32768                     # asked again, not stuck at 8K


def test_prompt_only_asks_for_selected_checks():
    prompt = AIService()._build_prompt(
        "x", "f.py", "Python",
        {"bugs": False, "security": True, "performance": False, "style": False}, 1, 0, "",
    )
    assert "- Security vulnerabilities" in prompt
    assert "Logic bugs" not in prompt and "Performance" not in prompt


def test_missing_key_is_reported():
    result = AIService().analyze_code(None, "m", "x = 1", "a.py", "Python")
    assert not result["success"] and "API key" in result["error"]


def test_json_parsed_from_fenced_or_wrapped_replies():
    assert parse_json_loose('<think>hm</think>```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json_loose('Here you go: {"a": {"b": 2}} done') == {"a": {"b": 2}}
    with pytest.raises(ValueError):
        parse_json_loose("no json here")


def test_retry_backs_off_on_rate_limit():
    calls = {"n": 0}

    class RateLimited(Exception):
        status_code = 429

    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise RateLimited()
        return "ok"

    assert with_retry(flaky, sleep=lambda s: None) == "ok"
    assert calls["n"] == 3


def test_retry_does_not_retry_other_errors():
    calls = {"n": 0}

    def broken():
        calls["n"] += 1
        raise ValueError("bad request")

    with pytest.raises(ValueError):
        with_retry(broken, sleep=lambda s: None)
    assert calls["n"] == 1


# ---------- diff / review ----------

def test_noise_changes_are_removed_from_fixes():
    original = '"""Module docs."""\nimport os\n\n\ndef f(x):\n    # helper\n    return 1 / x\n\n\ndef g():\n    pass\n'
    # what a small model sent back: docstring dropped, blank lines reshuffled, a trailing space,
    # the comment removed, and one real fix
    fixed = 'import os\n\ndef f(x):\n    if x == 0:\n        return 0\n    return 1 / x\n \ndef g():\n    pass\n'
    cleaned = clean_fix(original, fixed)
    assert cleaned == ('"""Module docs."""\nimport os\n\n\ndef f(x):\n    # helper\n'
                       '    if x == 0:\n        return 0\n    return 1 / x\n\n\ndef g():\n    pass\n')
    assert len(compute_hunks(original, cleaned)) == 1


def test_unexplained_deletions_are_not_accepted():
    # Seen with qwen2.5-coder:7b: fixing line 7 while silently dropping the imports at the top.
    original = '"""Users."""\nimport sqlite3\n\n\ndef find(conn, e):\n    q = "x"\n    return run(q + e)\n'
    fixed = 'def find(conn, e):\n    q = "x"\n    return run(q, (e,))\n'
    cleaned = clean_fix(original, fixed, issue_lines=[7])
    assert cleaned.startswith('"""Users."""\nimport sqlite3\n')
    assert cleaned.endswith("    return run(q, (e,))\n")
    # a deletion next to a reported issue is a real fix
    assert clean_fix("a = 1\nprint(a)\nprint(a)\n", "a = 1\nprint(a)\n", issue_lines=[3]) == "a = 1\nprint(a)\n"


def test_indentation_changes_are_kept():
    original = "if a:\nb()\n"
    fixed = "if a:\n    b()\n"
    assert clean_fix(original, fixed) == fixed


def test_hunks_can_be_applied_individually():
    a = "a\nb\nc\nd\ne\n"
    b = "a\nB\nc\nd\ne\nf\n"
    assert len(compute_hunks(a, b)) == 2
    assert apply_hunks(a, b, [0]) == "a\nB\nc\nd\ne\n"
    assert apply_hunks(a, b, [1]) == "a\nb\nc\nd\ne\nf\n"
    assert apply_hunks(a, b, [0, 1]) == b
    assert apply_hunks(a, b, []) == a


def test_line_endings_follow_the_original_file():
    assert match_newlines("x\ny\n", "a\r\nb\r\n") == "x\r\ny\r\n"
    assert match_newlines("x\r\ny\n", "a\nb\n") == "x\ny\n"


# ---------- bridge end to end ----------

def _git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def _make_bridge():
    from backend.bridge import ApiBridge
    bridge = ApiBridge()
    # A cloud provider with a key (the default is local Ollama, which needs none).
    bridge.save_settings({"provider": "groq", "for_provider": "groq", "api_key": "gsk_test_key_0123456789"})
    bridge._client_factory = lambda provider, key, base_url: FakeClient()
    return bridge


def test_status_says_when_the_local_server_is_not_running(appdata):
    """First launch on a new PC: picking Ollama before starting it must not show 'Ready'."""
    import socket

    from backend.bridge import ApiBridge
    with socket.socket() as s:  # a free port with nothing listening
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    bridge = ApiBridge()
    bridge.save_settings({"provider": "ollama", "base_url": f"http://127.0.0.1:{port}/v1"})
    status = bridge.get_status()
    assert not status["ready"] and "Ollama isn't running" in status["message"]


def test_debug_run_in_background_then_accept(appdata):
    import time
    folder = os.path.join(appdata, "proj")
    os.makedirs(folder)
    path = os.path.join(folder, "a.py")
    with open(path, "w", newline="") as f:
        f.write("x = 1\nprint(x)\n")
    bridge = _make_bridge()
    started = bridge.start_debug_run([path], folder)
    assert started["success"] and started["root"] == folder
    for _ in range(200):
        status = bridge.debug_run_status(started["runId"])
        if status["done"]:
            break
        time.sleep(0.05)
    assert status["done"] and not status["error"]
    assert any(s["title"].startswith("a.py:") for s in status["steps"])
    result = status["result"]["files"][path]
    assert "x = 2" in result["fixed"] and result["hunks"]
    assert bridge.debug_run_status(started["runId"])["success"] is False  # delivered once, then forgotten
    # the run's result is what "Accept" writes
    assert bridge.apply_fix(path)["success"]
    with open(path) as f:
        assert f.read() == "x = 2\nprint(x)\n"


def test_project_tests_run_only_where_the_user_allowed_it(appdata):
    import time
    from backend.config import Settings
    folder = os.path.join(appdata, "proj")
    os.makedirs(folder)
    path = os.path.join(folder, "a.py")
    with open(path, "w", newline="") as f:
        f.write("x = 1\nprint(x)\n")
    with open(os.path.join(folder, "test_a.py"), "w") as f:
        f.write("import a\n")
    bridge = _make_bridge()

    # Not asked yet: the UI must ask, and the backend runs nothing meanwhile.
    assert bridge.test_permission([path], folder) == {"folder": folder, "hasTests": True, "choice": ""}
    started = bridge.start_debug_run([path], folder)
    for _ in range(200):
        status = bridge.debug_run_status(started["runId"])
        if status["done"]:
            break
        time.sleep(0.05)
    assert any(s["title"] == "Tests not run: running this folder's code hasn't been allowed." for s in status["steps"])

    # The answer is kept per folder, in the settings file, and can be forgotten.
    saved = bridge.set_test_permission(folder, "check")
    assert saved["success"] and list(saved["settings"]["test_folders"].values()) == ["check"]
    assert bridge.test_permission([path], folder)["choice"] == "check"
    assert Settings(os.path.join(appdata, "WolfCode", "settings.json")).test_choice(folder) == "check"
    assert bridge.set_test_permission(folder, "run")["success"]
    assert bridge.test_permission([path], folder)["choice"] == "run"
    assert bridge.set_test_permission(folder, "")["success"]
    assert bridge.test_permission([path], folder)["choice"] == ""
    assert not bridge.set_test_permission(folder, "always")["success"]

    # A folder without tests needs no answer.
    plain = os.path.join(appdata, "plain")
    os.makedirs(plain)
    other = os.path.join(plain, "b.py")
    with open(other, "w") as f:
        f.write("y = 1\n")
    assert bridge.test_permission([other], plain) == {"folder": plain, "hasTests": False, "choice": ""}


def test_model_memory_settings(appdata):
    bridge = _make_bridge()
    s = bridge.get_settings()
    assert s["unload_on_exit"] is True and s["idle_minutes"] == 10  # on by default
    assert not bridge.save_settings({"idle_minutes": 7})["success"]  # only the offered choices
    assert bridge.save_settings({"idle_minutes": 0, "unload_on_exit": False})["success"]

    calls = []
    bridge._sessions.idle = lambda minutes: calls.append(("idle", minutes)) or []
    bridge._sessions.shutdown = lambda: calls.append(("shutdown",)) or {"unloaded": [], "stopped": []}
    assert bridge.idle_models() == [] and bridge.shutdown() == {"unloaded": [], "stopped": []}
    assert calls == []  # "Never" asks nothing; unloading on exit switched off
    bridge.save_settings({"idle_minutes": 30, "unload_on_exit": True})
    bridge.idle_models()
    bridge.shutdown()
    assert calls == [("idle", 30), ("shutdown",)]


def test_debug_run_root_is_never_a_scattered_parent(tmp_path):
    from backend.bridge import ApiBridge
    a, b = tmp_path / "one" / "a.py", tmp_path / "two" / "b.py"
    assert ApiBridge._project_root([str(a), str(b)], None) is None
    assert ApiBridge._project_root([str(a), str(b)], str(tmp_path)) == str(tmp_path)
    assert ApiBridge._project_root([str(a)], str(tmp_path / "two")) == str(tmp_path / "one")


def test_review_apply_revert_and_commit_flow(appdata):
    repo = os.path.join(appdata, "repo")
    os.makedirs(repo)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "core.autocrlf", "false")
    path = os.path.join(repo, "app.py")
    original = "import os\r\nx = 1\r\nprint(x)\r\n"
    with open(path, "w", newline="") as f:
        f.write(original)
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")

    bridge = _make_bridge()

    # analysis never writes; "auto" becomes the detected language
    result = bridge.start_analysis(path, "auto")
    assert result["success"] and result["language"] == "Python" and result["hunks"]
    assert open(path, newline="").read() == original

    # unchanged file -> cached result
    assert bridge.start_analysis(path, "auto")["cached"] is True

    # apply keeps CRLF and creates a backup
    applied = bridge.apply_fix(path, None)
    assert applied["success"], applied
    assert open(path, newline="").read() == "import os\r\nx = 2\r\nprint(x)\r\n"
    assert bridge.undo_status()["count"] == 1

    # git awareness
    assert bridge.git_info(path)["branch"] == "main"
    changed = bridge.git_changed_files(path)["files"]
    assert [os.path.basename(f["path"]) for f in changed] == ["app.py"]

    commit = bridge.commit_fixes()
    assert commit["success"], commit
    info = commit["results"][0]
    assert info["switchedBack"] and info["branch"].startswith("wolf-code/fixes-")
    # the user's branch is unchanged; the fix lives on the new branch
    assert "x = 1" in open(path).read()
    on_branch = subprocess.run(["git", "show", f"{info['branch']}:app.py"], cwd=repo,
                               capture_output=True, text=True).stdout
    assert "x = 2" in on_branch

    # the file changed after the fix (branch switch), so revert asks first
    assert bridge.revert_last()["needsConfirm"]

    # apply again, then revert cleanly
    bridge.start_analysis(path, "auto")
    bridge.apply_fix(path, None)
    reverted = bridge.revert_last()
    assert reverted["success"], reverted
    assert "x = 1" in open(path).read()


def test_git_paths_through_a_symlink(appdata):
    # macOS temp dirs live under /var -> /private/var; git reports the resolved root.
    real = os.path.join(appdata, "real-repo")
    os.makedirs(real)
    _git(real, "init", "-b", "main")
    _git(real, "config", "user.email", "test@example.com")
    _git(real, "config", "user.name", "Test")
    with open(os.path.join(real, "app.py"), "w") as f:
        f.write("x = 1\n")
    _git(real, "add", ".")
    _git(real, "commit", "-m", "init")

    link = os.path.join(appdata, "linked-repo")
    try:
        os.symlink(real, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("creating symlinks is not permitted here")

    from backend import git_tools
    path = os.path.join(link, "app.py")
    root = git_tools.repo_root(path)
    assert git_tools.rel_path(path, root) == "app.py"
    assert git_tools.head_text(root, path) == "x = 1\n"

    bridge = _make_bridge()
    bridge.start_analysis(path, "auto")
    assert bridge.apply_fix(path, None)["success"]
    commit = bridge.commit_fixes()
    assert commit["success"], commit


@pytest.mark.skipif(os.name != "nt", reason="8.3 short paths are Windows-only")
def test_git_paths_through_a_windows_short_path(appdata):
    import ctypes
    from backend import git_tools

    real = os.path.join(appdata, "a very long repository folder name")
    os.makedirs(real)
    _git(real, "init", "-b", "main")
    _git(real, "config", "user.email", "test@example.com")
    _git(real, "config", "user.name", "Test")
    with open(os.path.join(real, "app.py"), "w") as f:
        f.write("x = 1\n")
    _git(real, "add", ".")
    _git(real, "commit", "-m", "init")

    buf = ctypes.create_unicode_buffer(1024)
    ctypes.windll.kernel32.GetShortPathNameW(real, buf, len(buf))
    if "~" not in buf.value:
        pytest.skip("8.3 short names are disabled on this volume")
    path = os.path.join(buf.value, "app.py")
    root = git_tools.repo_root(path)
    assert git_tools.rel_path(path, root) == "app.py"
    assert git_tools.head_text(root, path) == "x = 1\n"


def test_apply_refused_if_file_changed_since_analysis(appdata):
    path = os.path.join(appdata, "a.py")
    with open(path, "w") as f:
        f.write("x = 1\n")
    bridge = _make_bridge()
    bridge.start_analysis(path)
    with open(path, "w") as f:
        f.write("x = 1\ny = 0\n")
    result = bridge.apply_fix(path, None)
    assert not result["success"] and "changed" in result["error"]


def test_analyze_only_mode_never_writes(appdata):
    path = os.path.join(appdata, "a.py")
    with open(path, "w") as f:
        f.write("x = 1\n")
    bridge = _make_bridge()
    bridge.save_settings({"analyze_only": True})
    assert bridge.start_analysis(path)["analyzeOnly"] is True
    assert not bridge.apply_fix(path, None)["success"]
    assert open(path).read() == "x = 1\n"


def test_non_utf8_file_is_refused(appdata):
    path = os.path.join(appdata, "bad.py")
    with open(path, "wb") as f:
        f.write(b"x = '\xff'\n")
    result = _make_bridge().start_analysis(path)
    assert not result["success"] and "UTF-8" in result["error"]


def test_settings_never_return_the_key(appdata):
    bridge = _make_bridge()
    public = bridge.get_settings()
    assert public["api_key"] == "" and public["has_key"] and public["key_hint"].startswith("gsk_")
    assert "keys" not in public
    for p in bridge.list_providers():
        assert "gsk_test_key_0123456789" not in json.dumps(p)


def test_keys_are_stored_per_provider(appdata):
    bridge = _make_bridge()
    bridge.save_settings({"for_provider": "anthropic", "api_key": "sk-ant-test-1234567890"})
    bridge.save_settings({"provider": "anthropic", "for_provider": "anthropic", "model": "claude-opus-5-5"})
    status = bridge.get_status()
    assert status["provider"] == "anthropic" and status["model"] == "claude-opus-5-5" and status["configured"]
    by_id = {p["id"]: p for p in bridge.list_providers()}
    assert by_id["groq"]["hasKey"] and by_id["anthropic"]["hasKey"] and not by_id["openai"]["hasKey"]
    bridge.save_settings({"for_provider": "anthropic", "clear_api_key": True})
    assert not bridge.check_api_key()


def test_local_provider_needs_no_key_or_internet(appdata):
    bridge = _make_bridge()
    bridge.save_settings({"provider": "ollama"})
    assert bridge.check_api_key() and bridge.check_connection()
    assert bridge.list_models()["models"] == ["model-a", "model-b"]  # non-chat models hidden


def test_local_first_by_default(appdata):
    from backend.config import Settings
    s = Settings(os.path.join(appdata, "fresh.json"))
    assert s.provider() == "ollama" and s.is_configured("ollama")  # works offline, no key needed


@pytest.mark.skipif(os.name != "posix", reason="Windows limits %APPDATA% to its user already")
def test_keys_and_backups_are_private_to_the_user(appdata):
    from backend.config import app_data_dir
    folder = app_data_dir()
    os.chmod(folder, 0o755)  # as older versions left it
    _make_bridge()  # saves settings with an API key
    assert os.stat(app_data_dir()).st_mode & 0o777 == 0o700
    settings = os.path.join(folder, "settings.json")
    assert os.stat(settings).st_mode & 0o777 == 0o600
    assert "gsk_test_key_0123456789" in open(settings, encoding="utf-8").read()


def test_settings_file_is_plain_json(appdata):
    _make_bridge()
    from backend.config import app_data_dir
    raw = open(os.path.join(app_data_dir(), "settings.json"), "rb").read()
    assert b"\r\r\n" not in raw and json.loads(raw)["provider"]


def test_workspace_listing_hides_build_folders(appdata):
    folder = os.path.join(appdata, "ws")
    for d in ("src", "node_modules", ".git"):
        os.makedirs(os.path.join(folder, d))
    with open(os.path.join(folder, "app.py"), "w", newline="") as f:
        f.write("x = 1\n")
    bridge = _make_bridge()
    entries = bridge.list_dir(folder)
    assert [e["name"] for e in entries] == ["src", "app.py"]
    assert entries[1]["supported"] and bridge.read_file(entries[1]["path"])["content"] == "x = 1\n"


def test_hardware_recommendations_fit_vram():
    from backend.hardware import recommend
    recs = {r["model"]: r for r in recommend(vram_gb=3.7, ram_gb=16)}
    assert recs["qwen2.5-coder:3b"]["fit"] == "gpu"
    assert recs["qwen2.5-coder:7b"]["fit"] == "split"
    assert recs["gpt-oss:20b"]["fit"] == "too-big"
    assert "qwen2.5-coder:32b" not in recs  # only the next two sizes up are listed
    assert any(r["pick"] == "fast" for r in recs.values())


def test_dialog_filter_matches_supported_extensions(appdata):
    from backend.file_manager import LANGUAGE_MAP
    patterns = _make_bridge()._file_manager.dialog_filter()[0]
    for ext in LANGUAGE_MAP:
        assert f"*{ext}" in patterns
    assert ".html" not in patterns and ".css" not in patterns


def test_dropped_paths_are_filtered_and_folders_scanned(appdata):
    folder = os.path.join(appdata, "proj")
    os.makedirs(os.path.join(folder, "node_modules"))
    for name in ("a.py", "b.txt", os.path.join("node_modules", "c.js")):
        with open(os.path.join(folder, name), "w") as f:
            f.write("x")
    names = [f["name"] for f in _make_bridge().files_from_paths([folder, os.path.join(folder, "b.txt")])]
    assert names == ["a.py"]


def test_version_matches_the_ui_package():
    from backend.version import __version__
    package = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend", "package.json")
    with open(package, encoding="utf-8") as f:
        ui = json.load(f)
    assert __version__ == ui["version"]  # one version everywhere: app, UI, installers, release tag
