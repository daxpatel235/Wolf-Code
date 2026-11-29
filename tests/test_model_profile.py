"""The pipeline adapts to any model and machine: model profiles and hardware summaries."""
from backend import hardware, model_profile as mp

# /api/show for qwen2.5-coder:7b, as Ollama reports it
QWEN_7B_SHOW = {
    "details": {"parameter_size": "7.6B", "quantization_level": "Q4_K_M", "family": "qwen2"},
    "model_info": {"general.architecture": "qwen2", "qwen2.context_length": 32768, "qwen2.block_count": 28,
                   "qwen2.attention.head_count": 28, "qwen2.attention.head_count_kv": 4,
                   "qwen2.embedding_length": 3584},
}
# A 70B dense model and a 1M-context MoE model, shaped like Ollama's replies
LLAMA_70B_SHOW = {
    "details": {"parameter_size": "70.6B", "quantization_level": "Q4_K_M"},
    "model_info": {"llama.context_length": 131072, "llama.block_count": 80, "llama.attention.head_count": 64,
                   "llama.attention.head_count_kv": 8, "llama.embedding_length": 8192},
}
MOE_SHOW = {
    "details": {"parameter_size": "30.5B"},
    "model_info": {"qwen3moe.context_length": 262144, "qwen3moe.block_count": 48, "qwen3moe.expert_count": 128,
                   "qwen3moe.attention.head_count": 32, "qwen3moe.attention.head_count_kv": 4,
                   "qwen3moe.attention.key_length": 128, "qwen3moe.attention.value_length": 128},
}


def test_facts_come_from_the_model_itself():
    f = mp.ollama_facts(QWEN_7B_SHOW)
    assert f["context"] == 32768 and f["params_b"] == 7.6 and not f["moe"]
    assert f["kv_bytes_per_token"] == 28 * 4 * 256 * 2  # layers x kv heads x (K+V dims) x f16
    m = mp.ollama_facts(MOE_SHOW)
    assert m["moe"] and m["context"] == 262144 and m["kv_bytes_per_token"] == 48 * 4 * 256 * 2


def test_params_from_any_model_name():
    assert mp.params_from_name("qwen2.5-coder:32b") == 32
    assert mp.params_from_name("Llama-3.3-70B-Instruct-Q4_K_M") == 70
    assert mp.params_from_name("gpt-oss:120b") == 120
    assert mp.params_from_name("mixtral-8x7b") == 56
    assert mp.params_from_name("qwen3-coder-30b-a3b") == 30
    assert mp.params_from_name("my-custom-model") is None


def test_small_gpu_small_model_gets_focused_parts():
    # RTX 2050: 4 GB, the 7B model doesn't fit fully
    p = mp.build(True, mp.ollama_facts(QWEN_7B_SHOW), model_size_gb=4.4, free_vram_gb=3.6)
    assert p["tier"] == "small" and p["chunkChars"] == mp.SMALL_CHUNK_CHARS
    assert p["context"] == 16384 and p["parallel"] == 1
    assert p["replyFormat"] == "code_block"


def test_big_gpu_big_model_gets_whole_files_and_long_context():
    # 70B on 2x 48 GB: weights 40 GB, ~55 GB spare
    p = mp.build(True, mp.ollama_facts(LLAMA_70B_SHOW), model_size_gb=40, free_vram_gb=95, parallel=4)
    assert p["tier"] == "large"
    assert p["context"] == 131072  # the whole trained window fits
    assert p["chunkChars"] == mp.MAX_CHUNK_CHARS
    assert p["parallel"] > 1


def test_context_limited_to_what_fits_in_memory():
    # 70B on a 48 GB card: only ~7 GB left for the cache
    p = mp.build(True, mp.ollama_facts(LLAMA_70B_SHOW), model_size_gb=40, free_vram_gb=47.5)
    kv = mp.ollama_facts(LLAMA_70B_SHOW)["kv_bytes_per_token"]
    assert 8192 <= p["context"] < 131072
    assert p["context"] * kv <= (47.5 - 40 - mp.COMPUTE_BUFFER_GB) * 1024 ** 3
    assert any("GPU memory" in n for n in p["notes"])


def test_cloud_and_override_and_fixed_server_context():
    cloud = mp.build(False, parallel=6)
    assert cloud["tier"] == "cloud" and cloud["replyFormat"] == "json" and cloud["parallel"] == 6
    assert cloud["chunkChars"] == mp.CLOUD_CHUNK_CHARS
    forced = mp.build(True, mp.ollama_facts(QWEN_7B_SHOW), context_override=65536)
    assert forced["context"] == 65536
    lms = mp.build(True, {"context": 4096, "fixed_context": True, "params_b": 8})
    assert lms["context"] == 4096 and lms["chunkChars"] >= 2000
    unknown = mp.build(True, {})
    assert unknown["context"] == mp.UNKNOWN_LOCAL_CONTEXT and unknown["tier"] == "large"


def test_accelerator_summary_for_any_machine():
    gpu = lambda name, mb, vendor="NVIDIA", integrated=False: {  # noqa: E731
        "name": name, "shortName": hardware.short_gpu_name(name), "vendor": vendor, "vramMB": mb, "freeMB": mb,
        "integrated": integrated, "bandwidthGBs": 1008}
    two = hardware._accelerator([gpu("NVIDIA GeForce RTX 4090", 24564), gpu("NVIDIA GeForce RTX 4090", 24564)],
                                None, 128, "cpu")
    assert two["label"] == "2× RTX 4090 · 48 GB" and two["memoryGB"] == 48.0
    laptop = hardware._accelerator([gpu("NVIDIA GeForce RTX 2050", 4096),
                                    gpu("AMD Radeon(TM) Graphics", 512, "AMD", True)], None, 16, "cpu")
    assert laptop["label"] == "RTX 2050 · 4 GB" and laptop["count"] == 1
    mac = hardware._accelerator([], {"chip": "Apple M4 Pro", "unifiedGB": 48, "gpuUsableGB": 36,
                                     "bandwidthGBs": 273}, 48, "cpu")
    assert mac["kind"] == "apple" and mac["label"] == "Apple M4 Pro · 48 GB unified memory"
    cpu = hardware._accelerator([gpu("Intel(R) UHD Graphics", 128, "Intel", True)], None, 32, "x")
    assert cpu["kind"] == "cpu"


def test_gpu_names_are_short():
    assert hardware.short_gpu_name("NVIDIA GeForce RTX 4090 Laptop GPU") == "RTX 4090 Laptop"
    assert hardware.short_gpu_name("NVIDIA H100 80GB HBM3") == "H100 80GB HBM3"
    assert hardware.short_gpu_name("AMD Radeon RX 7900 XTX") == "RX 7900 XTX"


def test_recommendations_scale_with_the_machine():
    small = [r["model"] for r in hardware.recommend(4, 16)]
    big = {r["model"]: r for r in hardware.recommend(0, 128, apple_silicon=True, usable_gb=96, bandwidth_gbs=546)}
    assert "gpt-oss:120b" not in small
    assert big["gpt-oss:120b"]["fit"] == "gpu" and big["llama3.3:70b"]["maxTokS"] == round(546 / 43)
    # On a Mac there's no separate RAM to spill into
    assert hardware.fit_for(100, 96, 128, unified=True)[0] == "too-big"


def picks(recs):
    return {r["pick"]: r["model"] for r in recs if r["pick"]}


def test_best_picks_on_powerful_machines():
    # RTX 4090: both picks run fully on the GPU (a 70B split across GPU and RAM is not "best")
    assert picks(hardware.recommend(24, 64, usable_gb=23.6)) == {"fast": "qwen3-coder:30b",
                                                                 "quality": "qwen2.5-coder:32b"}
    # Big Macs: the quality pick is the biggest top model that fits in unified memory
    assert picks(hardware.recommend(0, 128, apple_silicon=True, usable_gb=96))["quality"] == "gpt-oss:120b"
    assert picks(hardware.recommend(0, 512, apple_silicon=True, usable_gb=384))["quality"] == "qwen3-coder:480b"


def test_cpu_only_machine_gets_usable_picks():
    recs = {r["model"]: r for r in hardware.recommend(0, 32, usable_gb=0.0)}
    assert all(r["fit"] in ("cpu", "too-big") for r in recs.values())  # never "GPU + RAM" without a GPU
    assert picks(recs.values()) == {"fast": "qwen3:4b", "quality": "gpt-oss:20b"}  # small / mixture-of-experts
    assert recs["qwen2.5-coder:14b"]["speed"] == "slow"
    p = mp.build(True, {"context": 131072, "params_b": 20.9, "kv_bytes_per_token": 49152}, 14.0, 0.0)
    assert p["notes"] == ["No GPU found: the model runs on the CPU (slower)"]


def test_free_memory_for_gpus_without_a_free_figure(monkeypatch):
    """AMD cards seen through Windows report total VRAM only; that must not crash the profile."""
    monkeypatch.setattr(hardware, "_nvidia_gpus", lambda: [])
    hw = {"accelerator": {"kind": "gpu", "vendor": "AMD"},
          "gpus": [{"vendor": "AMD", "index": 0, "vramMB": 24576, "integrated": False}]}
    assert hardware.free_model_memory_gb(hw, loaded=[]) == round((24576 - 400) / 1024, 2)
