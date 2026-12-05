"""
Finds local AI models already on this computer, whichever app downloaded them, and works out
how Wolf Code can use each one.

Where it looks
  * Running local servers (OpenAI-compatible API): Ollama, LM Studio, Jan, GPT4All, llama.cpp,
    KoboldCpp, text-generation-webui and vLLM. Models they serve can be used right away.
  * Model folders on disk: Ollama's store, LM Studio, Jan, GPT4All, the Hugging Face cache,
    common folders (Downloads, Desktop, Documents, ~/models) and folders the user added.
  * Optionally the whole PC (every fixed drive), for .gguf files and Ollama stores.

GGUF headers are read to learn each model's architecture, so speech, vision-projector and
embedding models are left out: only models that can chat and write code are listed.

How a found model becomes usable
  * served by a running server   -> "ready": use it directly
  * in Ollama's store, Ollama off -> "start": start Ollama, then use it
  * in LM Studio, server off      -> "start": start LM Studio's server (lms CLI), then use it
  * a loose .gguf / HF model      -> "import": register it with Ollama (ollama create), then use it
  * nothing to run it with        -> "needs-runtime": install Ollama
"""
import concurrent.futures
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

from . import hardware

# (id, display name, port, provider id used to talk to it)
SERVERS = [
    ("ollama", "Ollama", 11434, "ollama"),
    ("lmstudio", "LM Studio", 1234, "lmstudio"),
    ("jan", "Jan", 1337, "local_server"),
    ("gpt4all", "GPT4All", 4891, "local_server"),
    ("llamacpp", "llama.cpp server", 8080, "local_server"),
    ("koboldcpp", "KoboldCpp", 5001, "local_server"),
    ("textgen", "text-generation-webui", 5000, "local_server"),
    ("vllm", "vLLM", 8000, "local_server"),
]

SOURCE_NAMES = {
    "ollama": "Ollama", "lmstudio": "LM Studio", "jan": "Jan", "gpt4all": "GPT4All",
    "huggingface": "Hugging Face", "folder": "Folder", "server": "Running server",
}

NOT_CHAT_ARCH = {"clip", "bert", "nomic-bert", "nomic-bert-moe", "jina-bert-v2", "t5encoder", "whisper",
                 "wavtokenizer-dec", "mllama-vision"}
NOT_CHAT_NAME = re.compile(r"mmproj|embed|rerank|whisper|(^|[-_.])tts|(^|[-_.])vae([-_.]|$)|(^|[-_.])bge-|minilm",
                           re.I)
MOE_ARCH = re.compile(r"moe|mixtral|deepseek2|gpt-?oss|dbrx|arctic|jamba", re.I)
QUANT = re.compile(r"(?<![a-z0-9])(i?q\d(?:_[a-z0-9]+)*|f16|bf16|f32|fp16|mxfp4)(?![a-z0-9])", re.I)
PARAMS = re.compile(r"(?<![a-z0-9.])(\d+(?:\.\d+)?)b(?![a-z0-9])", re.I)
SPLIT = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.I)

MIN_MODEL_BYTES = 50 * 1024 ** 2   # smaller .gguf files are adapters/tests, not usable models
SKIP_DIRS = {"windows", "$recycle.bin", "system volume information", "$windows.~bt", "$windows.~ws",
             "program files", "program files (x86)", "programdata", "recovery", "msocache", "winsxs",
             "node_modules", ".git", "__pycache__", "site-packages", ".npm", ".nuget", ".gradle", ".m2",
             ".cargo", ".rustup", ".vscode", ".cursor", "proc", "sys", "dev", "snap"}
_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
_HOME = os.path.expanduser("~")


# ---------------------------------------------------------------- GGUF header

_SCALAR = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}


def read_gguf(path):
    """Header metadata of a GGUF file (general.* keys and the context length), or None if the
    file isn't GGUF. Stops before the tokenizer data, so only the first few KB are read."""
    try:
        with open(path, "rb") as f:
            if f.read(4) != b"GGUF":
                return None
            version = struct.unpack("<I", f.read(4))[0]
            if version < 2:
                return {}
            _tensors, n_kv = struct.unpack("<QQ", f.read(16))

            def read_str():
                n = struct.unpack("<Q", f.read(8))[0]
                if n > 1 << 20:
                    raise ValueError("string too long")
                return f.read(n).decode("utf-8", "replace")

            def read_value(kind):
                if kind == 8:
                    return read_str()
                if kind == 9:
                    item, count = struct.unpack("<IQ", f.read(12))
                    if item == 8:
                        for _ in range(count):
                            read_str()
                    elif item in _SCALAR:
                        f.seek(struct.calcsize(_SCALAR[item]) * count, 1)
                    else:
                        raise ValueError("nested array")
                    return None
                fmt = _SCALAR[kind]
                return struct.unpack(fmt, f.read(struct.calcsize(fmt)))[0]

            meta = {}
            for _ in range(min(n_kv, 2000)):
                key = read_str()
                kind = struct.unpack("<I", f.read(4))[0]
                if key.startswith("tokenizer."):
                    break  # everything needed comes before the (large) tokenizer data
                value = read_value(kind)
                if key.startswith("general.") or key.endswith((".context_length", ".expert_count")):
                    meta[key] = value
            return meta
    except (OSError, ValueError, KeyError, struct.error):
        return None


def _is_placeholder(stat_result):
    """True for cloud-only files (OneDrive and similar): reading them would start a download."""
    attrs = getattr(stat_result, "st_file_attributes", 0)
    return bool(attrs & 0x1000 or attrs & 0x400000)  # OFFLINE | RECALL_ON_DATA_ACCESS


# GGUF general.file_type -> quantization name
FILE_TYPES = {0: "F32", 1: "F16", 2: "Q4_0", 3: "Q4_1", 7: "Q8_0", 8: "Q5_0", 9: "Q5_1", 10: "Q2_K",
              11: "Q3_K_S", 12: "Q3_K_M", 13: "Q3_K_L", 14: "Q4_K_S", 15: "Q4_K_M", 16: "Q5_K_S",
              17: "Q5_K_M", 18: "Q6_K", 19: "IQ2_XXS", 20: "IQ2_XS", 21: "Q2_K_S", 22: "IQ3_XS",
              23: "IQ3_XXS", 24: "IQ1_S", 25: "IQ4_NL", 26: "IQ3_S", 27: "IQ3_M", 28: "IQ2_S", 29: "IQ2_M",
              30: "IQ4_XS", 31: "IQ1_M", 32: "BF16", 38: "MXFP4"}


def _quant(meta, text):
    match = QUANT.search(text)
    if match:
        return match.group(1).upper()
    return FILE_TYPES.get(meta.get("general.file_type"), "")


def _context_length(meta):
    return next((int(v) for k, v in meta.items() if k.endswith(".context_length") and isinstance(v, int)), 0)


def _params(meta, text):
    label = meta.get("general.size_label")
    if isinstance(label, str) and label:
        return label.upper()
    match = PARAMS.search(text)
    return f"{match.group(1)}B" if match else ""


# ---------------------------------------------------------------- disk locations

def _source_for(path):
    p = path.replace("\\", "/").lower()
    if "/.ollama/" in p or "/ollama/models/" in p:
        return "ollama"
    if "lm-studio" in p or "/.lmstudio/" in p or "lmstudio" in p:
        return "lmstudio"
    if "/jan/" in p:
        return "jan"
    if "gpt4all" in p:
        return "gpt4all"
    if "/huggingface/" in p:
        return "huggingface"
    return "folder"


def ollama_stores():
    """Ollama model folders that exist (OLLAMA_MODELS, the default, the Linux service one)."""
    found = []
    for path in (os.environ.get("OLLAMA_MODELS", ""), os.path.join(_HOME, ".ollama", "models"),
                 "/usr/share/ollama/.ollama/models", "/var/lib/ollama/.ollama/models"):
        if path and os.path.isdir(os.path.join(path, "manifests")) and path not in found:
            found.append(path)
    return found


def _lmstudio_dirs():
    dirs = [os.path.join(_HOME, ".lmstudio", "models"), os.path.join(_HOME, ".cache", "lm-studio", "models")]
    for settings in (os.path.join(_HOME, ".lmstudio", "settings.json"),
                     os.path.join(_HOME, ".cache", "lm-studio", "settings.json")):
        try:
            with open(settings, encoding="utf-8") as f:
                custom = json.load(f).get("downloadsFolder")
            if isinstance(custom, str) and custom:
                dirs.append(custom)
        except (OSError, ValueError, AttributeError):
            pass
    return dirs


def _hf_hub_dirs():
    dirs = [os.environ.get("HF_HUB_CACHE", "")]
    if os.environ.get("HF_HOME"):
        dirs.append(os.path.join(os.environ["HF_HOME"], "hub"))
    dirs.append(os.path.join(_HOME, ".cache", "huggingface", "hub"))
    return [d for d in dirs if d]


def known_locations(extra_dirs=()):
    """(source, folder, max depth) for every place apps keep models, plus the user's folders."""
    appdata = os.environ.get("APPDATA", "")
    local = os.environ.get("LOCALAPPDATA", "")
    support = os.path.join(_HOME, "Library", "Application Support")
    share = os.path.join(_HOME, ".local", "share")
    locs = [("lmstudio", d, 6) for d in _lmstudio_dirs()]
    locs += [("jan", d, 7) for d in (os.path.join(appdata, "Jan", "data") if appdata else "",
                                     os.path.join(_HOME, "jan"), os.path.join(support, "Jan", "data"),
                                     os.path.join(share, "Jan", "data"))]
    locs += [("gpt4all", d, 3) for d in (os.path.join(local, "nomic.ai", "GPT4All") if local else "",
                                         os.path.join(support, "nomic.ai", "GPT4All"),
                                         os.path.join(share, "nomic.ai", "GPT4All"))]
    locs += [("huggingface", d, 5) for d in _hf_hub_dirs()]
    for name in ("Downloads", "Desktop", "Documents", "models", "Models", "AI", "llm", "LLMs", "llama.cpp"):
        locs.append(("folder", os.path.join(_HOME, name), 4))
    locs += [("folder", d, 8) for d in extra_dirs or ()]
    seen, out = set(), []
    for source, path, depth in locs:
        key = os.path.normcase(os.path.abspath(path)) if path else ""
        if key and key not in seen and os.path.isdir(path):
            seen.add(key)
            out.append((source, path, depth))
    return out


def _fixed_drives():
    if sys.platform != "win32":
        return ["/"]
    import ctypes
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    drives = []
    for i in range(26):
        if mask & (1 << i):
            root = f"{chr(65 + i)}:\\"
            if ctypes.windll.kernel32.GetDriveTypeW(root) == 3:  # DRIVE_FIXED
                drives.append(root)
    return drives


def _walk(root, max_depth, deadline, on_file, on_dir):
    """Depth-limited folder walk that skips system/tool folders. False if time ran out."""
    stack = [(root, 0)]
    while stack:
        if time.monotonic() > deadline:
            return False
        path, depth = stack.pop()
        try:
            with os.scandir(path) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            name = entry.name.lower()
                            if name in SKIP_DIRS or on_dir(entry.path, name):
                                continue
                            if depth < max_depth:
                                stack.append((entry.path, depth + 1))
                        elif entry.is_file():
                            on_file(entry)
                    except OSError:
                        continue
        except OSError:
            continue
    return True


# ---------------------------------------------------------------- model records

def _record(**fields):
    base = {"key": "", "name": "", "detail": "", "source": "folder", "format": "gguf", "path": "",
            "sizeGB": 0.0, "params": "", "quant": "", "arch": "", "contextLength": 0, "moe": False,
            "placeholder": False, "status": "", "provider": "", "baseUrl": "", "model": "",
            "fit": "", "speed": ""}
    base.update(fields)
    base["sourceName"] = SOURCE_NAMES.get(base["source"], base["source"])
    return base


def _gguf_record(path, size, source, placeholder):
    stem = os.path.basename(path)
    stem = SPLIT.sub("", stem) if SPLIT.search(stem) else stem[:-5]
    if NOT_CHAT_NAME.search(stem):
        return None
    meta = {} if placeholder else read_gguf(path)
    if meta is None:
        return None  # not a GGUF file
    arch = str(meta.get("general.architecture") or "")
    if arch in NOT_CHAT_ARCH:
        return None
    return _record(key=os.path.normcase(os.path.realpath(path)), name=stem,
                   detail=str(meta.get("general.name") or ""), source=source, path=path,
                   sizeGB=round(size / 1024 ** 3, 2), params=_params(meta, stem),
                   quant=_quant(meta, stem), arch=arch,
                   contextLength=_context_length(meta),
                   moe=bool(MOE_ARCH.search(arch)) or bool(meta.get(f"{arch}.expert_count")),
                   placeholder=placeholder)


def ollama_store_models(models_dir):
    """Models in an Ollama store, read from its manifests (works while Ollama is stopped)."""
    manifests = os.path.join(models_dir, "manifests")
    out = []
    for dirpath, _dirs, files in os.walk(manifests):
        for tag in files:
            path = os.path.join(dirpath, tag)
            parts = os.path.relpath(path, manifests).replace("\\", "/").split("/")
            if len(parts) != 4:
                continue
            host, namespace, repo, tag = parts
            try:
                with open(path, encoding="utf-8") as f:
                    manifest = json.load(f)
            except (OSError, ValueError):
                continue
            layer = next((x for x in manifest.get("layers", [])
                          if x.get("mediaType") == "application/vnd.ollama.image.model"), None)
            if not layer:
                continue  # e.g. a cloud model, which has no weights on disk
            if host == "registry.ollama.ai":
                name = f"{repo}:{tag}" if namespace == "library" else f"{namespace}/{repo}:{tag}"
            else:
                name = f"{host}/{namespace}/{repo}:{tag}"
            if NOT_CHAT_NAME.search(name):
                continue
            blob = os.path.join(models_dir, "blobs", str(layer.get("digest", "")).replace(":", "-"))
            meta = read_gguf(blob) or {}
            arch = str(meta.get("general.architecture") or "")
            if arch in NOT_CHAT_ARCH:
                continue
            out.append(_record(key=f"ollama:{name}", name=name, detail=str(meta.get("general.name") or ""),
                               source="ollama", format="ollama", path=blob,
                               sizeGB=round(int(layer.get("size") or 0) / 1024 ** 3, 2),
                               params=_params(meta, tag), quant=_quant(meta, tag),
                               arch=arch, contextLength=_context_length(meta),
                               moe=bool(MOE_ARCH.search(arch)) or bool(meta.get(f"{arch}.expert_count")),
                               model=name, store=models_dir))
    return out


def hf_transformers_models(hub_dir):
    """Chat models in the Hugging Face cache stored as safetensors (not GGUF)."""
    out = []
    try:
        repos = [d for d in os.listdir(hub_dir) if d.startswith("models--")]
    except OSError:
        return out
    for repo in repos:
        snapshots = os.path.join(hub_dir, repo, "snapshots")
        try:
            revisions = sorted((os.path.join(snapshots, r) for r in os.listdir(snapshots)),
                               key=os.path.getmtime, reverse=True)
        except OSError:
            continue
        for rev in revisions[:1]:
            try:
                with open(os.path.join(rev, "config.json"), encoding="utf-8") as f:
                    config = json.load(f)
            except (OSError, ValueError):
                continue
            archs = config.get("architectures") or []
            if not any(str(a).endswith("ForCausalLM") for a in archs):
                continue
            weights = [os.path.join(rev, n) for n in os.listdir(rev) if n.endswith(".safetensors")]
            if not weights:
                continue
            size = sum(os.path.getsize(w) for w in weights if os.path.exists(w))
            name = repo[len("models--"):].replace("--", "/")
            if NOT_CHAT_NAME.search(name):
                continue
            out.append(_record(key=os.path.normcase(os.path.realpath(rev)), name=name, detail=str(archs[0]),
                               source="huggingface", format="safetensors", path=rev,
                               sizeGB=round(size / 1024 ** 3, 2), params=_params({}, name),
                               quant=str(config.get("torch_dtype") or "").upper(),
                               arch=str(config.get("model_type") or ""),
                               contextLength=int(config.get("max_position_embeddings") or 0),
                               moe=bool(config.get("num_local_experts") or config.get("num_experts"))))
    return out


# ---------------------------------------------------------------- servers

def _get_json(url, timeout):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read(4_000_000))


def probe_servers(timeout=0.8):
    """Local AI servers that are running now, with the models each one serves."""
    def probe(server):
        sid, name, port, provider = server
        base = f"http://127.0.0.1:{port}"
        try:
            if sid == "ollama":
                data = _get_json(base + "/api/tags", timeout)
                models = [{"id": m["name"], "sizeGB": round(int(m.get("size") or 0) / 1024 ** 3, 2)}
                          for m in data.get("models", []) if m.get("name")]
            else:
                data = _get_json(base + "/v1/models", timeout)
                if not isinstance(data, dict) or not isinstance(data.get("data"), list):
                    return None
                models = [{"id": str(m["id"]), "sizeGB": 0.0} for m in data["data"]
                          if isinstance(m, dict) and m.get("id")]
        except Exception:
            return None
        models = [m for m in models if not NOT_CHAT_NAME.search(m["id"])]
        host = "localhost" if provider != "local_server" else "127.0.0.1"
        return {"id": sid, "name": name, "port": port, "provider": provider,
                "baseUrl": f"http://{host}:{port}/v1", "models": models}

    with concurrent.futures.ThreadPoolExecutor(len(SERVERS)) as pool:
        return [s for s in pool.map(probe, SERVERS) if s]


def lms_cli():
    found = shutil.which("lms")
    if found:
        return found
    exe = "lms.exe" if sys.platform == "win32" else "lms"
    for path in (os.path.join(_HOME, ".lmstudio", "bin", exe), os.path.join(_HOME, ".cache", "lm-studio", "bin", exe)):
        if os.path.isfile(path):
            return path
    return ""


def runtimes():
    """Programs that can run local models."""
    local = os.environ.get("LOCALAPPDATA", "")
    lms = lms_cli()
    lm_app = any(os.path.exists(p) for p in (os.path.join(local, "Programs", "LM Studio") if local else "",
                                             "/Applications/LM Studio.app") if p)
    ollama = hardware.ollama_exe()
    return {"ollama": {"installed": bool(ollama)}, "lmstudio": {"installed": bool(lms) or lm_app, "cli": bool(lms)}}


# ---------------------------------------------------------------- scan

def _norm(text):
    return re.sub(r"[^a-z0-9]", "", text.lower().replace("gguf", ""))


def _status(model, servers, rt, default_stores):
    """Decides how the model can be used now (fills status/provider/baseUrl/model)."""
    by_id = {s["id"]: s for s in servers}
    ollama, lms = by_id.get("ollama"), by_id.get("lmstudio")

    if model["format"] == "ollama":
        if ollama and any(m["id"] == model["name"] for m in ollama["models"]):
            return dict(status="ready", provider="ollama", baseUrl=ollama["baseUrl"], model=model["name"])
        if not ollama and model.get("store") in default_stores and rt["ollama"]["installed"]:
            return dict(status="start", provider="ollama", model=model["name"])
        # A different Ollama store than the running one: register the weights with it.
        return dict(status="import" if rt["ollama"]["installed"] else "needs-runtime", provider="ollama")

    if model["source"] == "lmstudio":
        if lms:
            stem = _norm(QUANT.sub("", model["name"]))
            for served in lms["models"]:
                sid = _norm(QUANT.sub("", served["id"].split("/")[-1].split("@")[0]))
                if sid and (sid in stem or stem in sid):
                    return dict(status="ready", provider="lmstudio", baseUrl=lms["baseUrl"], model=served["id"])
        elif rt["lmstudio"]["cli"]:
            return dict(status="start", provider="lmstudio")

    if model["placeholder"]:
        return dict(status="cloud-file")
    return dict(status="import" if rt["ollama"]["installed"] else "needs-runtime", provider="ollama")


def scan(extra_dirs=(), deep=False, hw=None, time_limit=None):
    """Everything local this PC can run. deep=True also walks every fixed drive."""
    started = time.monotonic()
    deadline = started + (time_limit or (180 if deep else 25))
    servers = probe_servers()
    rt = runtimes()
    found = {}
    stores = set(ollama_stores())
    default_stores = set(stores)
    searched = []

    def add(record):
        if record and record["key"] not in found:
            found[record["key"]] = record

    def on_dir(path, name):
        if name == "manifests" and os.path.isdir(os.path.join(path, "registry.ollama.ai")):
            stores.add(os.path.dirname(path))
            return True
        # Ollama blobs are read through their manifests, not as loose files.
        return name == "blobs" and os.path.isdir(os.path.join(os.path.dirname(path), "manifests"))

    def file_handler(source):
        def on_file(entry):
            lower = entry.name.lower()
            if not lower.endswith(".gguf") or lower.endswith(".part.gguf"):
                return
            split = SPLIT.search(lower)
            if split and split.group(1) != "00001":
                return  # counted with part 1
            st = entry.stat()
            size = st.st_size
            if split:
                prefix = entry.name[:split.start()]
                folder = os.path.dirname(entry.path)
                size = sum(os.path.getsize(os.path.join(folder, n)) for n in os.listdir(folder)
                           if n.startswith(prefix) and SPLIT.search(n.lower()))
            if size < MIN_MODEL_BYTES:
                return
            add(_gguf_record(entry.path, size, source if source != "folder" else _source_for(entry.path),
                             _is_placeholder(st)))
        return on_file

    finished = True
    for source, path, depth in known_locations(extra_dirs):
        searched.append(path)
        finished = _walk(path, depth, deadline, file_handler(source), on_dir) and finished
        if source == "huggingface":
            for record in hf_transformers_models(path):
                add(record)
    if deep:
        for drive in _fixed_drives():
            searched.append(drive)
            finished = _walk(drive, 14, deadline, file_handler("folder"), on_dir) and finished

    for store in sorted(stores):
        for record in ollama_store_models(store):
            if store not in default_stores:
                record["key"] = f"ollama:{store}:{record['name']}"
            add(record)

    models = list(found.values())
    for record in models:
        record.update(_status(record, servers, rt, default_stores))

    # Models a server offers that weren't matched to a file (Jan, llama.cpp, LM Studio...).
    claimed = {(m["provider"], m["model"]) for m in models if m["status"] == "ready"}
    for server in servers:
        for served in server["models"]:
            if (server["provider"], served["id"]) in claimed:
                continue
            models.append(_record(key=f"server:{server['id']}:{served['id']}", name=served["id"],
                                  source="server", format="server", sizeGB=served["sizeGB"],
                                  params=_params({}, served["id"]), quant=_quant({}, served["id"]),
                                  detail=server["name"],
                                  status="ready", provider=server["provider"], baseUrl=server["baseUrl"],
                                  model=served["id"]))

    if hw:
        apple = "Apple" in str(hw.get("bestGpu", ""))
        usable = hardware.usable_gpu_gb(float(hw.get("vramGB") or 0), float(hw.get("ramGB") or 0), apple)
        for record in models:
            if record["sizeGB"]:
                record["fit"], record["speed"] = hardware.fit_for(record["sizeGB"], usable,
                                                                  float(hw.get("ramGB") or 0), record["moe"])

    status_order = {"ready": 0, "start": 1, "import": 2, "needs-runtime": 3, "cloud-file": 4}
    fit_order = {"gpu": 0, "split": 1, "cpu": 2, "": 3, "too-big": 4}
    models.sort(key=lambda m: (status_order.get(m["status"], 9), fit_order.get(m["fit"], 3), m["name"].lower()))
    for record in models:
        record.pop("store", None)
    return {
        "models": models,
        "servers": [{k: s[k] for k in ("id", "name", "port", "provider", "baseUrl")} | {"count": len(s["models"])}
                    for s in servers],
        "runtimes": rt,
        "searched": searched,
        "ollamaStores": sorted(stores),
        "deep": deep,
        "partial": not finished,
        "seconds": round(time.monotonic() - started, 1),
    }


# ---------------------------------------------------------------- actions

def _port_open(port, timeout=0.5):
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=timeout).close()
        return True
    except urllib.error.HTTPError:
        return True  # it answered
    except Exception:
        return False


# Servers this app started ("ollama" -> its process, "lmstudio" -> True), so closing the app can stop
# them again. A server that was already running belongs to the user and is never stopped.
_started = {}

# Windows: the server gets a console of its own with no window (CREATE_NO_WINDOW) and its own process
# group. Not DETACHED_PROCESS: a detached server has no console at all, so every console program it
# starts (Ollama starts a runner for each model load and GPU check) would open a new visible console
# window, flashing up and closing again. With a hidden console, the runners inherit it and stay hidden.
SERVER_FLAGS = (0x00000200 | _NO_WINDOW) if sys.platform == "win32" else 0  # NEW_PROCESS_GROUP | NO_WINDOW


def _end_process_tree(proc, timeout=10):
    """Stops a server and the runners it started (a runner left behind would keep its model in memory)."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=timeout,
                       creationflags=_NO_WINDOW)
    else:
        import signal
        try:
            os.killpg(proc.pid, signal.SIGTERM)  # start_new_session: the server leads its own group
        except (ProcessLookupError, PermissionError):
            proc.terminate()
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=timeout)


def started_runtimes():
    return list(_started)


def stop_runtime(name):
    """Stops a server this app started. True if it was stopped."""
    started = _started.pop(name, None)
    try:
        if name == "ollama" and started is not None:
            if started.poll() is None:
                _end_process_tree(started)
            return True
        if name == "lmstudio" and started:
            exe = lms_cli()
            return bool(exe) and subprocess.run([exe, "server", "stop"], capture_output=True, timeout=30,
                                                creationflags=_NO_WINDOW).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
    return False


def start_runtime(name, wait=20):
    """Starts Ollama or LM Studio's server in the background and waits until it answers."""
    if name == "ollama":
        exe, port = hardware.ollama_exe(), 11434
        if not exe:
            return {"success": False, "error": "Ollama is not installed."}
        if not _port_open(port):
            _started["ollama"] = subprocess.Popen(
                [exe, "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=SERVER_FLAGS, close_fds=True, start_new_session=sys.platform != "win32")
    elif name == "lmstudio":
        exe, port = lms_cli(), 1234
        if not exe:
            return {"success": False, "error": "LM Studio's command line tool (lms) wasn't found. "
                                               "Open LM Studio and start the server from the Developer tab."}
        was_running = _port_open(port)
        try:
            subprocess.run([exe, "server", "start"], capture_output=True, timeout=60, creationflags=_NO_WINDOW)
        except (OSError, subprocess.SubprocessError) as e:
            return {"success": False, "error": f"Could not start LM Studio's server: {e}"}
        if not was_running:
            _started["lmstudio"] = True
    else:
        return {"success": False, "error": f"Unknown runtime: {name}"}
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if _port_open(port):
            return {"success": True}
        time.sleep(0.5)
    return {"success": False, "error": f"{name} did not start within {wait} seconds."}


def ollama_name_for(path):
    """A valid Ollama model name for a weights file or folder, e.g. qwen2.5-coder-7b-instruct:q4_k_m."""
    # Split on both separators: os.path only knows "/" on macOS/Linux, and paths can come from
    # either system (a Windows path pasted on a Mac would otherwise keep "C:\m\" in the name).
    parts = re.split(r"[\\/]+", path.rstrip("\\/"))
    base = parts[-1]
    repo = parts[-3] if len(parts) >= 3 else ""  # HF cache: models--org--name/snapshots/<rev>
    if base.lower().endswith(".gguf"):
        base = SPLIT.sub("", base) if SPLIT.search(base) else base[:-5]
    elif repo.startswith("models--"):
        base = repo.split("--")[-1]
    quant = QUANT.search(base)
    tag = quant.group(1).lower() if quant else "latest"
    if quant:
        base = base[:quant.start()] + base[quant.end():]
    name = re.sub(r"[^a-z0-9._-]+", "-", base.lower()).strip("-._")[:64] or "local-model"
    return f"{name}:{tag}"


def import_to_ollama(path, name=None, timeout=3600):
    """Registers a .gguf file (or a Hugging Face safetensors folder) with Ollama.
    Ollama stores its own copy, so this needs about the model's size in free disk space."""
    exe = hardware.ollama_exe()
    if not exe:
        return {"success": False, "error": "Install Ollama first (ollama.com/download)."}
    if not os.path.exists(path):
        return {"success": False, "error": f"Not found: {path}"}
    started = start_runtime("ollama")
    if not started["success"]:
        return started
    name = name or ollama_name_for(path)
    with tempfile.TemporaryDirectory() as tmp:
        modelfile = os.path.join(tmp, "Modelfile")
        with open(modelfile, "w", encoding="utf-8") as f:
            f.write(f'FROM "{path}"\n')
        try:
            result = subprocess.run([exe, "create", name, "-f", modelfile], capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=timeout, creationflags=_NO_WINDOW)
        except subprocess.TimeoutExpired:
            return {"success": False, "error": "Importing took too long and was stopped."}
        except OSError as e:
            return {"success": False, "error": str(e)}
    if result.returncode != 0:
        lines = [ln for ln in (result.stderr or result.stdout).splitlines() if ln.strip()]
        return {"success": False, "error": lines[-1] if lines else "ollama create failed"}
    return {"success": True, "model": name}
