"""
What the selected model can handle, so the pipeline adapts to ANY model and machine instead of
assuming one: a 3B model on a 4 GB laptop GPU, a 70B model on a 48 GB workstation, a 120B
model on a Mac with 128 GB of unified memory, or a cloud model with a 200K-token window.

Nothing here is tied to a model name. Everything comes from what the model reports about itself
(Ollama /api/show, LM Studio /api/v0, llama.cpp /props) and from the hardware:

  context      tokens per request (prompt + reply). Local: the model's trained window, limited to
               what fits in free GPU memory next to the weights (from the model's own layer and
               attention-head counts), or the window the server was started with, or the user's
               override in Settings.
  chunkChars   how much code goes into one request. A fix repeats the code, so the reply needs
               as much room as the code. Small models (< 14B parameters) get small, focused parts:
               measured faster and more accurate on 3-8B models. Large and cloud models get
               whole files up to what their window allows.
  parallel     requests at once: the concurrency setting for cloud models; for local models,
               only as many as the free GPU memory has room for (each needs its own cache).
  tier         "small" | "large" | "cloud": how much to expect from the model.
"""
import json
import re
import urllib.request

CLOUD_CONTEXT = 128_000
CLOUD_MAX_OUTPUT = 16_000
UNKNOWN_LOCAL_CONTEXT = 8_192   # servers that don't say: a safe default (the user can raise it in Settings)
SMALL_MODEL_B = 14              # below this many billion parameters, review in small parts
SMALL_CHUNK_CHARS = 6_000       # measured best for 3-8B models
MAX_CHUNK_CHARS = 40_000        # past this, one bad reply costs too much; files split into parts
CLOUD_CHUNK_CHARS = 16_000
CHARS_PER_TOKEN = 3             # code averages ~3-4 characters per token; 3 is the safe side
PROMPT_OVERHEAD_TOKENS = 1_500  # instructions, example, context lines
COMPUTE_BUFFER_GB = 0.6         # GPU memory the runtime needs besides weights and cache


def _get(url, timeout=2.0):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.load(r)


def _post(url, body, timeout=3.0):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def params_from_name(name):
    """'qwen2.5-coder:32b' -> 32.0, 'Llama-3.3-70B-Instruct' -> 70.0, 'gpt-oss:120b' -> 120.0.
    Mixture-of-experts names like '30b-a3b' / '8x7b' give the total size."""
    n = (name or "").lower()
    m = re.search(r"(\d+)x(\d+(?:\.\d+)?)b", n)
    if m:
        return float(m.group(1)) * float(m.group(2))
    sizes = [float(x) for x in re.findall(r"(?<![\w.])(\d+(?:\.\d+)?)b(?![a-z])", re.sub(r"[-_:/]", " ", n))]
    return max(sizes) if sizes else None


def ollama_facts(show):
    """Facts from Ollama's /api/show reply: trained context, parameters (billions), KV-cache
    bytes per token (from the architecture), and whether it's a mixture-of-experts model."""
    info = show.get("model_info") or {}
    details = show.get("details") or {}

    def get(suffix):
        return next((v for k, v in info.items() if k.endswith(suffix) and isinstance(v, (int, float))), None)

    params = None
    size = str(details.get("parameter_size") or "").strip().upper()
    try:
        if size.endswith("B"):
            params = float(size[:-1])
        elif size.endswith("M"):
            params = float(size[:-1]) / 1000
    except ValueError:
        params = None
    if params is None and info.get("general.parameter_count"):
        params = info["general.parameter_count"] / 1e9

    layers, heads, kv_heads = get(".block_count"), get(".attention.head_count"), get(".attention.head_count_kv")
    embedding = get(".embedding_length")
    key_len, value_len = get(".attention.key_length"), get(".attention.value_length")
    kv_bytes = None
    if layers and (kv_heads or heads):
        kv_heads = kv_heads or heads
        if key_len and value_len:
            per_head = key_len + value_len
        elif embedding and heads:
            per_head = 2 * embedding / heads
        else:
            per_head = None
        if per_head:
            kv_bytes = int(layers * kv_heads * per_head * 2)  # f16 cache: 2 bytes per value
    return {"context": int(get(".context_length") or 0) or None, "params_b": params,
            "kv_bytes_per_token": kv_bytes, "moe": bool(get(".expert_count")),
            "quant": details.get("quantization_level", ""), "family": details.get("family", "")}


def probe(provider_id, base_url, model):
    """Asks the local server about the model. Returns (facts, size_gb). Never raises: an
    unknown model just gets safe defaults."""
    facts, size_gb = {}, None
    root = re.sub(r"/v1/?$", "", (base_url or "").rstrip("/"))
    try:
        if provider_id == "ollama":
            root = root.replace("//localhost", "//127.0.0.1")
            facts = ollama_facts(_post(f"{root}/api/show", {"model": model}))
            for m in _get(f"{root}/api/tags").get("models", []):
                if m.get("name") == model or m.get("model") == model:
                    size_gb = (m.get("size") or 0) / 1024 ** 3 or None
        elif provider_id == "lmstudio":
            # LM Studio's own API reports the window the model is loaded with (the OpenAI API
            # can't change it, so that's the one to respect).
            m = _get(f"{root}/api/v0/models/{model}")
            ctx = m.get("loaded_context_length") or m.get("max_context_length")
            facts = {"context": ctx, "fixed_context": bool(m.get("loaded_context_length")),
                     "quant": m.get("quantization", ""), "family": m.get("arch", "")}
        else:
            # llama.cpp's server (and forks) report the context it was started with.
            props = _get(f"{root}/props")
            ctx = (props.get("default_generation_settings") or {}).get("n_ctx") or props.get("n_ctx")
            if ctx:
                facts = {"context": int(ctx), "fixed_context": True}
    except Exception:
        pass
    if not facts.get("params_b"):
        facts["params_b"] = params_from_name(model)
    return facts, size_gb


def _round_down(tokens, step=2048):
    return max(step, tokens // step * step)


def build(local, facts=None, model_size_gb=None, free_vram_gb=None, context_override=0, parallel=1):
    """The profile for one model. facts: from probe()/ollama_facts() (or None if unknown)."""
    facts = facts or {}
    notes = []
    trained = facts.get("context")
    kv = facts.get("kv_bytes_per_token")
    spare_gb = None
    if local and model_size_gb is not None and free_vram_gb is not None:
        spare_gb = free_vram_gb - model_size_gb - COMPUTE_BUFFER_GB

    if context_override:
        context = int(context_override)
        notes.append(f"Context set in Settings: {context:,} tokens")
    elif not local:
        context = CLOUD_CONTEXT
    elif facts.get("fixed_context") and trained:
        context = int(trained)
        notes.append(f"The server runs this model with a {context:,}-token context")
    else:
        context = int(trained or UNKNOWN_LOCAL_CONTEXT)
        if not trained:
            notes.append(f"The server doesn't report the model's context: using {context:,} tokens")
        if kv and spare_gb is not None:
            if spare_gb > 0:
                fits = _round_down(int(spare_gb * 1024 ** 3 / kv))
                if fits < context:
                    notes.append(f"Context limited to {max(8192, fits):,} tokens so the cache stays in GPU memory")
                context = max(8192, min(context, fits))
            else:
                # The weights alone don't fit: it already runs partly on the CPU, where a long
                # context gets slow. Keep it moderate.
                context = min(context, 16384)
                notes.append("No GPU found: the model runs on the CPU (slower)" if free_vram_gb <= 0.05
                             else "Model is larger than free GPU memory, so part of it runs on the CPU")

    max_output = CLOUD_MAX_OUTPUT if not local else context // 2
    params = facts.get("params_b")
    tier = "cloud" if not local else ("small" if params is not None and params < SMALL_MODEL_B else "large")
    # A request holds the code, the reply repeats it, plus the instructions.
    chunk_tokens = min(int(max_output * 0.8), (context - PROMPT_OVERHEAD_TOKENS) // 2)
    # Cloud: providers' output limits vary (some stop at 8K tokens), so parts stay ~5K tokens.
    cap = SMALL_CHUNK_CHARS if tier == "small" else CLOUD_CHUNK_CHARS if tier == "cloud" else MAX_CHUNK_CHARS
    chunk_chars = max(2000, min(cap, chunk_tokens * CHARS_PER_TOKEN))

    want = max(1, int(parallel or 1))
    if local:
        # Each parallel request needs its own cache. Only run more than one when the GPU has room.
        need_ctx = min(context, (chunk_chars // CHARS_PER_TOKEN) * 2 + PROMPT_OVERHEAD_TOKENS)
        if kv and spare_gb and spare_gb > 0:
            want = max(1, min(want, int(spare_gb * 1024 ** 3 // (kv * need_ctx))))
        else:
            want = 1
    return {
        "local": local,
        "tier": tier,
        "context": context,
        "trainedContext": trained,
        "maxOutput": max_output,
        "chunkChars": chunk_chars,
        "replyFormat": "code_block" if local else "json",
        "parallel": want,
        "paramsB": params,
        "moe": bool(facts.get("moe")),
        "quant": facts.get("quant", ""),
        "sizeGB": round(model_size_gb, 2) if model_size_gb else None,
        "freeGB": round(free_vram_gb, 2) if free_vram_gb is not None else None,
        "notes": notes,
    }
