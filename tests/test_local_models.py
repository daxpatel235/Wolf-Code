"""Tests for the local model scanner (backend/local_models.py), using small fake model files."""
import json
import os
import struct

import pytest

from backend import local_models as lm


def write_gguf(path, arch="qwen2", name="Test Model", size_label="7B", file_type=15, pad=2048):
    """A minimal GGUF v3 header with the keys the scanner reads, then a tokenizer array."""
    def s(text):
        raw = text.encode()
        return struct.pack("<Q", len(raw)) + raw

    kvs = [
        s("general.architecture") + struct.pack("<I", 8) + s(arch),
        s("general.name") + struct.pack("<I", 8) + s(name),
        s("general.size_label") + struct.pack("<I", 8) + s(size_label),
        s("general.file_type") + struct.pack("<I", 4) + struct.pack("<I", file_type),
        s(f"{arch}.context_length") + struct.pack("<I", 4) + struct.pack("<I", 32768),
        s("tokenizer.ggml.tokens") + struct.pack("<I", 9) + struct.pack("<IQ", 8, 2) + s("a") + s("b"),
    ]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"GGUF" + struct.pack("<I", 3) + struct.pack("<QQ", 0, len(kvs)) + b"".join(kvs))
        f.write(b"\0" * pad)


@pytest.fixture
def isolated(monkeypatch):
    """Scan only the folders a test passes in; no real servers, stores or installed apps."""
    monkeypatch.setattr(lm, "MIN_MODEL_BYTES", 1)
    monkeypatch.setattr(lm, "known_locations", lambda extra: [("folder", d, 8) for d in extra])
    monkeypatch.setattr(lm, "ollama_stores", lambda: [])
    monkeypatch.setattr(lm, "probe_servers", lambda timeout=0.8: [])
    monkeypatch.setattr(lm, "runtimes", lambda: {"ollama": {"installed": True},
                                                 "lmstudio": {"installed": False, "cli": False}})
    return monkeypatch


def test_read_gguf_header(tmp_path):
    path = tmp_path / "m.gguf"
    write_gguf(str(path), arch="llama", name="Llama Coder", size_label="8B", file_type=15)
    meta = lm.read_gguf(str(path))
    assert meta["general.architecture"] == "llama"
    assert meta["general.name"] == "Llama Coder"
    assert meta["llama.context_length"] == 32768
    assert lm.FILE_TYPES[meta["general.file_type"]] == "Q4_K_M"

    other = tmp_path / "not-a-model.gguf"
    other.write_bytes(b"hello world")
    assert lm.read_gguf(str(other)) is None


def test_scan_finds_chat_models_and_skips_others(tmp_path, isolated):
    root = tmp_path / "Downloads"
    write_gguf(str(root / "Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf"))
    write_gguf(str(root / "deep" / "phi" / "phi-4-mini.gguf"), arch="phi3", size_label="3.8B", file_type=7)
    write_gguf(str(root / "mmproj-model-f16.gguf"), arch="clip")          # vision projector
    write_gguf(str(root / "nomic-text.gguf"), arch="nomic-bert")          # embedding model
    (root / "readme.txt").write_text("not a model")
    write_gguf(str(root / "big-00001-of-00002.gguf"), size_label="70B", pad=4096)
    write_gguf(str(root / "big-00002-of-00002.gguf"), pad=4096)

    result = lm.scan([str(root)], hw={"vramGB": 4, "ramGB": 16, "bestGpu": "RTX"})
    by_name = {m["name"]: m for m in result["models"]}
    assert set(by_name) == {"Qwen2.5-Coder-7B-Instruct-Q4_K_M", "phi-4-mini", "big"}
    qwen = by_name["Qwen2.5-Coder-7B-Instruct-Q4_K_M"]
    assert (qwen["arch"], qwen["params"], qwen["quant"], qwen["contextLength"]) == ("qwen2", "7B", "Q4_K_M", 32768)
    assert by_name["phi-4-mini"]["quant"] == "Q8_0"  # from the header when the name has none
    assert qwen["status"] == "import" and qwen["provider"] == "ollama"
    # split model: both parts counted, listed once
    one_part = os.path.getsize(root / "big-00002-of-00002.gguf")
    assert by_name["big"]["sizeGB"] == round((os.path.getsize(root / "big-00001-of-00002.gguf") + one_part) / 1024 ** 3, 2)
    assert result["partial"] is False


def test_without_ollama_loose_files_need_a_runtime(tmp_path, isolated):
    isolated.setattr(lm, "runtimes", lambda: {"ollama": {"installed": False},
                                              "lmstudio": {"installed": False, "cli": False}})
    write_gguf(str(tmp_path / "m" / "model-Q4_K_M.gguf"))
    [model] = lm.scan([str(tmp_path / "m")])["models"]
    assert model["status"] == "needs-runtime"


def make_ollama_store(root, name="qwen2.5-coder", tag="7b", arch="qwen2"):
    blob_digest = "sha256:" + "ab" * 32
    blob = root / "blobs" / blob_digest.replace(":", "-")
    write_gguf(str(blob), arch=arch)
    manifest = root / "manifests" / "registry.ollama.ai" / "library" / name / tag
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({"layers": [
        {"mediaType": "application/vnd.ollama.image.model", "digest": blob_digest, "size": 4_700_000_000},
        {"mediaType": "application/vnd.ollama.image.template", "digest": "sha256:00", "size": 10},
    ]}))


def test_ollama_store_read_while_ollama_is_stopped(tmp_path, isolated):
    store = tmp_path / "ollama-models"
    make_ollama_store(store)
    isolated.setattr(lm, "ollama_stores", lambda: [str(store)])
    [model] = lm.scan([])["models"]
    assert model["name"] == "qwen2.5-coder:7b" and model["format"] == "ollama"
    assert model["arch"] == "qwen2" and model["sizeGB"] == 4.38
    assert model["status"] == "start" and model["model"] == "qwen2.5-coder:7b"


def test_ollama_store_model_is_ready_when_served(tmp_path, isolated):
    store = tmp_path / "ollama-models"
    make_ollama_store(store)
    isolated.setattr(lm, "ollama_stores", lambda: [str(store)])
    server = {"id": "ollama", "name": "Ollama", "port": 11434, "provider": "ollama",
              "baseUrl": "http://localhost:11434/v1", "models": [{"id": "qwen2.5-coder:7b", "sizeGB": 4.4}]}
    isolated.setattr(lm, "probe_servers", lambda timeout=0.8: [server])
    result = lm.scan([])
    [model] = result["models"]  # the served model is matched to the file, not listed twice
    assert (model["status"], model["provider"], model["model"]) == ("ready", "ollama", "qwen2.5-coder:7b")
    assert result["servers"][0]["count"] == 1


def test_ollama_store_found_elsewhere_by_deep_walk(tmp_path, isolated):
    store = tmp_path / "D" / "ai" / "ollama"
    make_ollama_store(store, name="llama3.1", tag="8b", arch="llama")
    result = lm.scan([str(tmp_path / "D")])
    [model] = result["models"]
    assert model["name"] == "llama3.1:8b"
    assert model["status"] == "import"  # not the store Ollama uses, so it's registered on use
    assert str(store) in result["ollamaStores"]


def test_server_models_without_files_are_listed(tmp_path, isolated):
    server = {"id": "jan", "name": "Jan", "port": 1337, "provider": "local_server",
              "baseUrl": "http://127.0.0.1:1337/v1", "models": [{"id": "llama3.2-3b-instruct", "sizeGB": 0.0}]}
    isolated.setattr(lm, "probe_servers", lambda timeout=0.8: [server])
    [model] = lm.scan([])["models"]
    assert (model["status"], model["provider"], model["baseUrl"]) == ("ready", "local_server", "http://127.0.0.1:1337/v1")
    assert model["params"] == "3B"


def test_lmstudio_file_matched_to_served_model(tmp_path, isolated):
    root = tmp_path / ".lmstudio" / "models"
    write_gguf(str(root / "lmstudio-community" / "Qwen2.5-Coder-7B-Instruct-GGUF" / "Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf"))
    isolated.setattr(lm, "known_locations", lambda extra: [("lmstudio", str(root), 6)])
    server = {"id": "lmstudio", "name": "LM Studio", "port": 1234, "provider": "lmstudio",
              "baseUrl": "http://localhost:1234/v1", "models": [{"id": "qwen2.5-coder-7b-instruct", "sizeGB": 0.0}]}
    isolated.setattr(lm, "probe_servers", lambda timeout=0.8: [server])
    [model] = lm.scan([])["models"]
    assert (model["status"], model["provider"], model["model"]) == ("ready", "lmstudio", "qwen2.5-coder-7b-instruct")


def test_ollama_names_for_imports():
    assert lm.ollama_name_for(r"C:\m\Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf") == "qwen2.5-coder-7b-instruct:q4_k_m"
    assert lm.ollama_name_for("/m/big-model-00001-of-00003.gguf") == "big-model:latest"
    assert lm.ollama_name_for("/hub/models--org--Some Model/snapshots/abc123") == "some-model:latest"


def test_bridge_saves_model_folders(tmp_path, monkeypatch):
    from backend.config import Settings
    s = Settings(str(tmp_path / "settings.json"))
    s.update({"model_dirs": ["D:/models", "D:/models", " ", 5]})
    assert Settings(str(tmp_path / "settings.json")).get("model_dirs") == ["D:/models"]
