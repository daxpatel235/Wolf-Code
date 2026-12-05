"""
Detects the machine's AI hardware and recommends local models that fit.

Works on any machine: NVIDIA (any number of cards, read straight from the driver's NVML
library, with nvidia-smi as a fallback), AMD and Intel GPUs, Apple silicon (the chip and its
unified memory, not a "GPU"), and CPU-only machines.

  detect()  what the machine is (cached by the bridge): accelerator summary, every GPU's specs
            (memory, bus width, bandwidth, cores, compute capability, PCIe...), RAM, CPU,
            recommended models.
  live()    current usage, cheap enough to poll every second or two: GPU load, memory used,
            temperature, power, clocks, CPU load, RAM, and what Ollama has loaded right now.

Model sizes are for the default 4-bit (Q4_K_M) builds in Ollama. A model "fits" when its
weights plus ~1 GB for the context cache fit in the memory the GPU can use; otherwise it
can run split between GPU and system RAM, which is slower.
"""
import ctypes
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request

# (ollama tag, size GB, quality 1-10, what it's good for, mixture-of-experts)
# Ordered by size. The pipeline works with ANY model; this list only drives the
# "Recommended for this PC" suggestions, from laptop GPUs up to multi-GPU servers.
LOCAL_MODELS = [
    ("qwen2.5-coder:1.5b", 1.0, 3, "Very fast, simple fixes only", False),
    ("qwen2.5-coder:3b", 1.9, 5, "Fast single-file bug finding", False),
    ("qwen3:4b", 2.6, 6, "Good reasoning and tool use for its size", False),
    ("qwen2.5-coder:7b", 4.7, 7, "Best quality for 6-8 GB GPUs", False),
    ("qwen3:8b", 5.2, 7, "Strong reasoning, agent tasks", False),
    ("deepseek-coder-v2:16b", 8.9, 7, "Mixture-of-experts, runs well split across GPU and RAM", True),
    ("qwen2.5-coder:14b", 9.0, 8, "High quality for 12-16 GB GPUs", False),
    ("gpt-oss:20b", 14.0, 8, "OpenAI open-weight reasoning model, mixture-of-experts", True),
    ("devstral:24b", 14.0, 8, "Coding agent model for 16-24 GB GPUs", False),
    ("qwen3-coder:30b", 19.0, 9, "Mixture-of-experts coding agent, fast for its size", True),
    ("qwen2.5-coder:32b", 20.0, 9, "Top dense coder for 24 GB GPUs", False),
    ("llama3.3:70b", 43.0, 8, "Large general model for 48 GB+ or Macs with 64 GB+", False),
    ("gpt-oss:120b", 65.0, 9, "Frontier-class open model: 80 GB GPU or 96 GB+ Mac", True),
    ("qwen3:235b", 142.0, 10, "Very large mixture-of-experts: multi-GPU or 192 GB+ Mac", True),
    ("qwen3-coder:480b", 290.0, 10, "Largest open coder: multi-GPU servers or 512 GB Mac", True),
    ("deepseek-v3:671b", 404.0, 10, "Largest open general model: server class", True),
]

_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
_IS_MAC = sys.platform == "darwin"


def _run(cmd, timeout=6):
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=_NO_WINDOW)
        return out.stdout if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def short_gpu_name(name):
    """'NVIDIA GeForce RTX 4090 Laptop GPU' -> 'RTX 4090 Laptop', 'AMD Radeon RX 7900 XTX' -> 'RX 7900 XTX'."""
    name = re.sub(r"\((R|TM)\)", "", name or "", flags=re.I)
    name = re.sub(r"^(NVIDIA\s+)?(GeForce\s+)?", "", name.strip(), flags=re.I)
    name = re.sub(r"^AMD\s+(Radeon\s+(?=RX|PRO|Pro|VII))?", "", name, flags=re.I)
    name = re.sub(r"^Intel\s+", "", name, flags=re.I)
    return re.sub(r"\s+GPU$", "", re.sub(r"\s+", " ", name)).strip() or "GPU"


# ---------------------------------------------------------------- NVIDIA (NVML)

# Compute capability -> architecture.
_NV_ARCH = {"5": "Maxwell", "6": "Pascal", "7.0": "Volta", "7.2": "Volta", "7.5": "Turing", "8.0": "Ampere",
            "8.6": "Ampere", "8.7": "Ampere", "8.9": "Ada Lovelace", "9": "Hopper", "10": "Blackwell",
            "11": "Blackwell", "12": "Blackwell"}


def _nv_arch(cc):
    if not cc:
        return ""
    return _NV_ARCH.get(cc) or _NV_ARCH.get(cc.split(".")[0], "")


class _Mem(ctypes.Structure):
    _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]


class _Util(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


class _NVML:
    """NVIDIA's management library, loaded once. Every call is optional: older drivers and
    laptop GPUs don't support all of them, and those fields come back as None."""
    _lib, _tried, _lock = None, False, threading.Lock()

    @classmethod
    def lib(cls):
        with cls._lock:
            if cls._tried:
                return cls._lib
            cls._tried = True
            if sys.platform == "win32":
                names = ["nvml.dll", os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvml.dll"),
                         os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"),
                                      "NVIDIA Corporation", "NVSMI", "nvml.dll")]
            elif _IS_MAC:
                names = []
            else:
                names = ["libnvidia-ml.so.1", "libnvidia-ml.so"]
            for name in names:
                try:
                    lib = ctypes.CDLL(name)
                    if lib.nvmlInit_v2() == 0:
                        cls._lib = lib
                        break
                except (OSError, AttributeError):
                    continue
            return cls._lib

    @staticmethod
    def call(lib, fn, *args):
        f = getattr(lib, fn, None)
        try:
            return f is not None and f(*args) == 0
        except OSError:
            return False

    @classmethod
    def uint(cls, lib, fn, *args):
        v = ctypes.c_uint()
        return v.value if cls.call(lib, fn, *args, ctypes.byref(v)) else None


def _nvml_devices():
    """Every NVIDIA GPU with its specs and current usage, or [] if NVML isn't available."""
    lib = _NVML.lib()
    if not lib:
        return []
    count = ctypes.c_uint()
    if not _NVML.call(lib, "nvmlDeviceGetCount_v2", ctypes.byref(count)):
        return []
    buf = ctypes.create_string_buffer(96)
    driver = buf.value.decode() if _NVML.call(lib, "nvmlSystemGetDriverVersion", buf, 96) else ""
    cuda_v = ctypes.c_int()
    cuda = (f"{cuda_v.value // 1000}.{cuda_v.value % 1000 // 10}"
            if _NVML.call(lib, "nvmlSystemGetCudaDriverVersion_v2", ctypes.byref(cuda_v)) else "")
    gpus = []
    for i in range(count.value):
        h = ctypes.c_void_p()
        if not _NVML.call(lib, "nvmlDeviceGetHandleByIndex_v2", i, ctypes.byref(h)):
            continue
        name = buf.value.decode() if _NVML.call(lib, "nvmlDeviceGetName", h, buf, 96) else "NVIDIA GPU"
        mem, util = _Mem(), _Util()
        has_mem = _NVML.call(lib, "nvmlDeviceGetMemoryInfo", h, ctypes.byref(mem))
        has_util = _NVML.call(lib, "nvmlDeviceGetUtilizationRates", h, ctypes.byref(util))
        major, minor = ctypes.c_int(), ctypes.c_int()
        cc = (f"{major.value}.{minor.value}" if _NVML.call(lib, "nvmlDeviceGetCudaComputeCapability", h,
                                                            ctypes.byref(major), ctypes.byref(minor)) else "")
        u = lambda fn, *a: _NVML.uint(lib, fn, h, *a)  # noqa: E731
        bus, mem_max = u("nvmlDeviceGetMemoryBusWidth"), u("nvmlDeviceGetMaxClockInfo", 2)
        power, limit = u("nvmlDeviceGetPowerUsage"), u("nvmlDeviceGetEnforcedPowerLimit")
        pstate = ctypes.c_int()
        gpus.append({
            "index": i, "name": name, "shortName": short_gpu_name(name), "vendor": "NVIDIA", "accel": "CUDA",
            "integrated": False, "driver": driver, "cuda": cuda, "computeCap": cc, "arch": _nv_arch(cc),
            "vramMB": mem.total // 1048576 if has_mem else 0,
            "freeMB": mem.free // 1048576 if has_mem else 0,
            "usedMB": mem.used // 1048576 if has_mem else 0,
            "busWidth": bus,
            # Effective data rate is twice the memory clock (DDR / GDDR / HBM all transfer twice per clock).
            "bandwidthGBs": round(mem_max * 2 * bus / 8 / 1000) if bus and mem_max else None,
            "cores": u("nvmlDeviceGetNumGpuCores"),
            "smClockMaxMHz": u("nvmlDeviceGetMaxClockInfo", 1), "memClockMaxMHz": mem_max,
            "smClockMHz": u("nvmlDeviceGetClockInfo", 1), "memClockMHz": u("nvmlDeviceGetClockInfo", 2),
            "pcieGen": u("nvmlDeviceGetCurrPcieLinkGeneration"), "pcieWidth": u("nvmlDeviceGetCurrPcieLinkWidth"),
            "pcieGenMax": u("nvmlDeviceGetMaxPcieLinkGeneration"),
            "pcieWidthMax": u("nvmlDeviceGetMaxPcieLinkWidth"),
            "utilPct": util.gpu if has_util else None, "memUtilPct": util.memory if has_util else None,
            "tempC": u("nvmlDeviceGetTemperature", 0),
            "powerW": round(power / 1000, 1) if power else None,
            "powerLimitW": round(limit / 1000) if limit else None,
            "fanPct": u("nvmlDeviceGetFanSpeed"),
            "pstate": (f"P{pstate.value}" if _NVML.call(lib, "nvmlDeviceGetPerformanceState", h,
                                                       ctypes.byref(pstate)) else ""),
            "live": True,
        })
    return gpus


def _nvidia_smi_gpus():
    """Fallback when NVML can't be loaded."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    out = _run([exe, "--query-gpu=name,memory.total,memory.free,memory.used,driver_version,utilization.gpu,"
                     "temperature.gpu,power.draw,power.limit,clocks.sm,clocks.mem,compute_cap",
                "--format=csv,noheader,nounits"])
    gpus = []

    def num(v):
        try:
            return float(v)
        except ValueError:
            return None
    for i, line in enumerate(out.strip().splitlines()):
        p = [x.strip() for x in line.split(",")]
        if len(p) < 4 or num(p[1]) is None:
            continue
        p += [""] * (12 - len(p))
        cc = p[11] if re.match(r"^\d+\.\d+$", p[11]) else ""
        gpus.append({"index": i, "name": p[0], "shortName": short_gpu_name(p[0]), "vendor": "NVIDIA", "accel": "CUDA",
                     "integrated": False, "driver": p[4], "computeCap": cc, "arch": _nv_arch(cc),
                     "vramMB": int(num(p[1])), "freeMB": int(num(p[2]) or 0), "usedMB": int(num(p[3]) or 0),
                     "utilPct": num(p[5]), "tempC": num(p[6]), "powerW": num(p[7]), "powerLimitW": num(p[8]),
                     "smClockMHz": num(p[9]), "memClockMHz": num(p[10]), "bandwidthGBs": None, "live": True})
    return gpus


def _nvidia_gpus():
    return _nvml_devices() or _nvidia_smi_gpus()


# ---------------------------------------------------------------- AMD / Intel

def _windows_vram_by_name():
    """Accurate VRAM for every display adapter from the registry. (WMI's AdapterRAM is a 32-bit
    field and reports at most 4 GB, so a 24 GB Radeon would look like 4 GB.)"""
    try:
        import winreg
    except ImportError:
        return {}
    found = {}
    base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    for i in range(32):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"{base}\{i:04d}") as key:
                name = winreg.QueryValueEx(key, "DriverDesc")[0]
                size = 0
                for value in ("HardwareInformation.qwMemorySize", "HardwareInformation.MemorySize"):
                    try:
                        raw = winreg.QueryValueEx(key, value)[0]
                        size = int.from_bytes(raw, "little") if isinstance(raw, bytes) else int(raw)
                        if size:
                            break
                    except OSError:
                        continue
                if size:
                    found[name] = size
        except OSError:
            continue
    return found


def _is_integrated(name, vram_mb):
    n = name.lower()
    return (vram_mb <= 2048 or bool(re.search(r"\buhd\b|\biris\b|radeon\(tm\) graphics|radeon graphics|"
                                              r"intel\(r\) graphics|arc\(tm\) graphics|vega \d+ graphics", n)))


_win_info = {}


def _windows_info():
    """Display adapters and CPU name in one PowerShell call (each call costs ~1-2 s)."""
    if not _win_info:
        out = _run(["powershell", "-NoProfile", "-Command",
                    "@{gpus=@(Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM,DriverVersion);"
                    "cpu=(Get-CimInstance Win32_Processor | Select-Object -First 1).Name} | ConvertTo-Json -Depth 3"],
                   timeout=15)
        try:
            data = json.loads(out) if out.strip() else {}
        except ValueError:
            data = {}
        gpus = data.get("gpus") or []
        _win_info.update({"gpus": gpus if isinstance(gpus, list) else [gpus], "cpu": (data.get("cpu") or "").strip()})
    return _win_info


def _windows_other_gpus():
    items = _windows_info()["gpus"]
    registry = _windows_vram_by_name()
    gpus = []
    for item in items:
        name = item.get("Name") or ""
        if "nvidia" in name.lower() or "microsoft basic" in name.lower() or "virtual" in name.lower():
            continue  # NVIDIA comes from NVML with live data
        vendor = "AMD" if ("amd" in name.lower() or "radeon" in name.lower()) else \
                 "Intel" if "intel" in name.lower() else "Other"
        vram = int((registry.get(name) or item.get("AdapterRAM") or 0) / 1048576)
        integrated = _is_integrated(name, vram)
        gpus.append({"index": len(gpus), "name": name, "shortName": short_gpu_name(name), "vendor": vendor,
                     "vramMB": vram, "freeMB": vram, "integrated": integrated, "driver": item.get("DriverVersion") or "",
                     "accel": "shared memory" if integrated else ("ROCm / Vulkan" if vendor == "AMD" else "Vulkan / SYCL"),
                     "live": False})
    return gpus


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def _linux_amd_gpus():
    """AMD GPUs on Linux from sysfs (amdgpu driver): memory, load, temperature, power."""
    gpus = []
    root = "/sys/class/drm"
    if not os.path.isdir(root):
        return gpus
    for card in sorted(os.listdir(root)):
        dev = os.path.join(root, card, "device")
        if not re.match(r"^card\d+$", card) or _read(os.path.join(dev, "vendor")) != "0x1002":
            continue
        total = int(_read(os.path.join(dev, "mem_info_vram_total")) or 0)
        used = int(_read(os.path.join(dev, "mem_info_vram_used")) or 0)
        name = _read(os.path.join(dev, "product_name")) or "AMD Radeon GPU"
        hwmon = os.path.join(dev, "hwmon")
        temp = power = None
        if os.path.isdir(hwmon):
            for h in os.listdir(hwmon):
                t = _read(os.path.join(hwmon, h, "temp1_input"))
                p = _read(os.path.join(hwmon, h, "power1_average")) or _read(os.path.join(hwmon, h, "power1_input"))
                temp = int(t) / 1000 if t else temp
                power = round(int(p) / 1e6, 1) if p else power
        busy = _read(os.path.join(dev, "gpu_busy_percent"))
        vram = total // 1048576
        gpus.append({"index": len(gpus), "name": name, "shortName": short_gpu_name(name), "vendor": "AMD",
                     "accel": "ROCm / Vulkan", "integrated": _is_integrated(name, vram), "vramMB": vram,
                     "freeMB": (total - used) // 1048576, "usedMB": used // 1048576,
                     "utilPct": int(busy) if busy.isdigit() else None, "tempC": temp, "powerW": power,
                     "live": True, "_sysfs": dev})
    return gpus


# ---------------------------------------------------------------- Apple silicon

# Memory bandwidth (GB/s) by chip. Binned Max chips (fewer GPU cores) have a narrower bus.
_APPLE_BANDWIDTH = {
    "M1": 68, "M1 Pro": 200, "M1 Max": 400, "M1 Ultra": 800,
    "M2": 100, "M2 Pro": 200, "M2 Max": 400, "M2 Ultra": 800,
    "M3": 100, "M3 Pro": 150, "M3 Max": 400, "M3 Ultra": 819,
    "M4": 120, "M4 Pro": 273, "M4 Max": 546,
    "M5": 153,
}
_APPLE_BINNED = {("M3 Max", 30): 300, ("M4 Max", 32): 410}


def _sysctl(name):
    return _run(["sysctl", "-n", name], timeout=3).strip()


def _apple_chip():
    """Apple silicon details: chip, GPU cores, CPU core split, unified memory, bandwidth."""
    brand = _sysctl("machdep.cpu.brand_string") or "Apple silicon"
    chip = re.sub(r"^Apple\s+", "", brand).strip()
    gpu_cores = None
    try:
        data = json.loads(_run(["system_profiler", "SPDisplaysDataType", "-json"], timeout=10) or "{}")
        for d in data.get("SPDisplaysDataType", []):
            if d.get("sppci_cores"):
                gpu_cores = int(d["sppci_cores"])
                break
    except (ValueError, TypeError):
        pass
    perf, eff = _sysctl("hw.perflevel0.physicalcpu"), _sysctl("hw.perflevel1.physicalcpu")
    total = int(_sysctl("hw.memsize") or 0)
    wired = int(_sysctl("iogpu.wired_limit_mb") or 0)
    ram_gb = total / 1024 ** 3
    # macOS lets the GPU use ~2/3 of memory on smaller Macs and ~3/4 on larger ones, unless the
    # user raised it with `sudo sysctl iogpu.wired_limit_mb=...`.
    gpu_gb = wired / 1024 if wired else ram_gb * (0.75 if ram_gb > 36 else 0.67)
    bandwidth = _APPLE_BINNED.get((chip, gpu_cores)) or _APPLE_BANDWIDTH.get(chip)
    return {"chip": brand, "chipShort": chip, "gpuCores": gpu_cores,
            "perfCores": int(perf) if perf.isdigit() else None, "effCores": int(eff) if eff.isdigit() else None,
            "unifiedGB": round(ram_gb), "gpuUsableGB": round(gpu_gb, 1), "wiredLimitSet": bool(wired),
            "bandwidthGBs": bandwidth}


def _apple_live():
    """GPU load and memory the GPU is using right now (ioreg, no admin rights needed)."""
    out = _run(["ioreg", "-r", "-d", "1", "-w", "0", "-c", "IOAccelerator"], timeout=3)
    util = re.search(r'"Device Utilization %"\s*=\s*(\d+)', out)
    used = re.search(r'"In use system memory"\s*=\s*(\d+)', out)
    return {"utilPct": int(util.group(1)) if util else None,
            "usedMB": int(used.group(1)) // 1048576 if used else None}


# ---------------------------------------------------------------- RAM / CPU

def _ram_gb():
    """(total, available) system memory in GB."""
    try:
        if sys.platform == "win32":
            class MemStatus(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            stat = MemStatus()
            stat.dwLength = ctypes.sizeof(MemStatus)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
            return round(stat.ullTotalPhys / 1024 ** 3, 1), round(stat.ullAvailPhys / 1024 ** 3, 1)
        if _IS_MAC:
            total = int(_sysctl("hw.memsize") or 0)
            out = _run(["vm_stat"], timeout=3)
            page = int((re.search(r"page size of (\d+)", out) or [0, 16384])[1])
            pages = sum(int(m) for m in re.findall(
                r"Pages (?:free|inactive|speculative|purgeable):\s+(\d+)", out))
            free = pages * page if pages else total * 0.5
            return round(total / 1024 ** 3, 1), round(free / 1024 ** 3, 1)
        info = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":", 1)
                info[k] = int(v.split()[0])
        return round(info["MemTotal"] / 1024 ** 2, 1), round(info.get("MemAvailable", 0) / 1024 ** 2, 1)
    except Exception:
        return 0.0, 0.0


_cpu_last = {}


def _cpu_times():
    if sys.platform == "win32":
        idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
        if ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return idle.value, kernel.value + user.value  # kernel time includes idle
        return None
    line = _read("/proc/stat").splitlines()[:1]
    if line and line[0].startswith("cpu "):
        v = [int(x) for x in line[0].split()[1:]]
        return v[3] + (v[4] if len(v) > 4 else 0), sum(v)
    return None


def cpu_percent():
    """CPU load since the previous call (None on the first call or where unsupported)."""
    now = _cpu_times()
    last, _cpu_last["t"] = _cpu_last.get("t"), now
    if not now or not last or now[1] == last[1]:
        return None
    return round(100 * (1 - (now[0] - last[0]) / (now[1] - last[1])))


def _cpu_name():
    if sys.platform == "win32" and _windows_info()["cpu"]:
        return _windows_info()["cpu"]
    if _IS_MAC:
        out = _sysctl("machdep.cpu.brand_string")
        if out:
            return out
    if os.path.exists("/proc/cpuinfo"):
        m = re.search(r"model name\s*:\s*(.+)", _read("/proc/cpuinfo"))
        if m:
            return m.group(1).strip()
    return platform.processor() or platform.machine()


# ---------------------------------------------------------------- Ollama

def ollama_exe():
    """Path to the Ollama program, or "" if it isn't installed."""
    found = shutil.which("ollama")
    if found:
        return found
    home = os.path.expanduser("~")
    for path in (os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe"),
                 "/Applications/Ollama.app/Contents/Resources/ollama", "/usr/local/bin/ollama",
                 # where Wolf Code's setup installs it when the user can't write to /Applications or /usr
                 os.path.join(home, "Applications", "Ollama.app", "Contents", "Resources", "ollama"),
                 os.path.join(home, ".local", "bin", "ollama")):
        if os.path.isfile(path):
            return path
    return ""


def _get_json(url, timeout=1.5):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.load(r)


OLLAMA = "http://127.0.0.1:11434"  # not "localhost": on Windows that tries IPv6 first and adds ~1 s


def ollama_status(base=OLLAMA):
    """Whether Ollama is installed/running, and which models it has."""
    installed = bool(ollama_exe())
    try:
        models = [m["name"] for m in _get_json(f"{base}/api/tags").get("models", [])]
        return {"installed": True, "running": True, "models": models}
    except Exception:
        return {"installed": installed, "running": False, "models": []}


def ollama_loaded(base=OLLAMA):
    """Models Ollama has in memory now: size, how much is on the GPU, context."""
    try:
        data = _get_json(f"{base}/api/ps", timeout=1)
    except Exception:
        return []
    loaded = []
    for m in data.get("models", []):
        size, vram = m.get("size") or 0, m.get("size_vram") or 0
        details = m.get("details") or {}
        loaded.append({"name": m.get("name") or m.get("model", ""), "sizeGB": round(size / 1024 ** 3, 2),
                       "vramGB": round(vram / 1024 ** 3, 2), "gpuPct": round(100 * vram / size) if size else 0,
                       "params": details.get("parameter_size", ""), "quant": details.get("quantization_level", ""),
                       "context": m.get("context_length") or None, "expiresAt": m.get("expires_at", "")})
    return loaded


# ---------------------------------------------------------------- fit + recommendations

def usable_gpu_gb(vram_gb, ram_gb, apple_silicon=False):
    """Memory the GPU can hold model weights in."""
    if apple_silicon:
        return ram_gb * (0.75 if ram_gb > 36 else 0.67)
    return max(0.0, vram_gb - 0.4)


def fit_for(size_gb, usable_gpu, ram_gb, moe=False, unified=False):
    """How a model of this size runs here: (fit, speed)."""
    if size_gb + 1.0 <= usable_gpu:
        return "gpu", "fast"
    if usable_gpu <= 0 and not unified:
        # No GPU for models: everything runs from RAM. Small models and mixture-of-experts models
        # (only a few billion parameters work per token) are still usable; big dense ones crawl.
        if size_gb + 1.0 > ram_gb * 0.5:
            return "too-big", ""
        return "cpu", "medium" if moe or size_gb <= 3 else "slow"
    if unified or size_gb + 1.0 > usable_gpu + ram_gb * 0.5:
        # On a Mac the GPU already uses the same memory: there is no RAM to spill into.
        return "too-big", ""
    if moe or size_gb <= usable_gpu * 2.5:
        # Enough of the model sits on the GPU (or it's a mixture-of-experts model,
        # which only runs a small part per token) for usable speed.
        return "split", "medium"
    return "cpu", "slow"  # mostly on the CPU: works, but a few tokens per second


def recommend(vram_gb, ram_gb, apple_silicon=False, usable_gb=None, bandwidth_gbs=None):
    """Ranks the local models for this machine: everything that runs, plus the next two
    sizes up (so a bigger machine sees bigger models, a small one isn't flooded)."""
    usable_gpu = usable_gb if usable_gb is not None else usable_gpu_gb(vram_gb, ram_gb, apple_silicon)
    recs, too_big = [], 0
    for tag, size, quality, note, moe in LOCAL_MODELS:
        fit, speed = fit_for(size, usable_gpu, ram_gb, moe=moe, unified=apple_silicon)
        if fit == "too-big":
            too_big += 1
            if too_big > 2:
                continue
        rec = {"model": tag, "sizeGB": size, "quality": quality, "note": note, "fit": fit, "speed": speed, "moe": moe}
        if bandwidth_gbs and fit == "gpu" and not moe:
            # Generating a token reads every weight once: bandwidth / size is the ceiling
            # (real speed is ~60-75% of it).
            rec["maxTokS"] = round(bandwidth_gbs / size)
        recs.append(rec)
    gpu_fit = [r for r in recs if r["fit"] == "gpu"]
    # Fast: the best model fully on the GPU (smallest of equals). Quality: the best model that runs
    # at a usable speed, fully on the GPU or split (biggest of equals), e.g. gpt-oss:120b on a
    # 128 GB Mac or qwen3-coder:480b on a 512 GB one. On a GPU, a model of the same quality that
    # fits entirely beats a bigger split one.
    cpu_ok = [r for r in recs if r["fit"] == "cpu" and r["speed"] == "medium"]  # no-GPU machines
    usable = [r for r in recs if r["fit"] == "gpu" or (r["fit"] == "split" and r["quality"] >= 7)] + cpu_ok
    fast_pool = gpu_fit or [r for r in cpu_ok if not r["moe"]]
    best_fast = max(fast_pool, key=lambda r: (r["quality"], -r["sizeGB"]), default=None)
    best_quality = max(usable, key=lambda r: (r["quality"], r["fit"] == "gpu", r["sizeGB"]), default=None)
    if best_quality is best_fast:
        best_quality = None
    for r in recs:
        r["pick"] = ("fast" if r is best_fast else "quality" if r is best_quality else "")
    return recs


# ---------------------------------------------------------------- detect / live

def _accelerator(gpus, apple, ram_gb, cpu):
    """One-line summary: 'Apple M4 Pro · 48 GB unified memory', 'RTX 4090 · 24 GB', '2× RTX 3090 · 48 GB'."""
    if apple:
        return {"kind": "apple", "name": apple["chip"], "memoryGB": apple["unifiedGB"], "memoryKind": "unified memory",
                "usableGB": apple["gpuUsableGB"], "bandwidthGBs": apple["bandwidthGBs"], "count": 1,
                "label": f"{apple['chip']} · {apple['unifiedGB']} GB unified memory"}
    dedicated = [g for g in gpus if not g.get("integrated")]
    # Models run on one vendor's GPUs together (CUDA or ROCm), so add up the biggest group.
    by_vendor = {}
    for g in dedicated:
        by_vendor.setdefault(g["vendor"], []).append(g)
    group = max(by_vendor.values(), key=lambda gs: sum(g["vramMB"] for g in gs), default=[])
    if group:
        names = [g["shortName"] for g in group]
        name = f"{len(names)}× {names[0]}" if len(set(names)) == 1 and len(names) > 1 else " + ".join(names)
        mem = sum(g["vramMB"] for g in group) / 1024
        mem_s = f"{mem:.0f}" if mem >= 10 else f"{mem:.1f}".rstrip("0").rstrip(".")
        bw = [g.get("bandwidthGBs") for g in group]
        return {"kind": "gpu", "name": name, "memoryGB": round(mem, 1), "memoryKind": "VRAM",
                # Total, not free-right-now: what the machine can run, whatever is loaded at the moment.
                "usableGB": round(sum(max(0.0, g["vramMB"] / 1024 - 0.4) for g in group), 1),
                "bandwidthGBs": min(bw) if all(bw) else None, "count": len(group), "vendor": group[0]["vendor"],
                "label": f"{name} · {mem_s} GB"}
    return {"kind": "cpu", "name": "CPU only", "memoryGB": ram_gb, "memoryKind": "RAM", "usableGB": 0.0,
            "bandwidthGBs": None, "count": 0, "label": f"CPU only · {ram_gb:g} GB RAM", "cpu": cpu}


def detect():
    _win_info.clear()
    apple =_apple_chip() if (_IS_MAC and platform.machine() == "arm64") else None
    gpus = [] if apple else _nvidia_gpus()
    if sys.platform == "win32":
        gpus += _windows_other_gpus()
    elif sys.platform.startswith("linux"):
        gpus += _linux_amd_gpus()
    for g in gpus:
        g.pop("_sysfs", None)
        g["id"] = f"{g['vendor']}-{g['index']}"
    total_ram, free_ram = _ram_gb()
    cpu = _cpu_name()
    acc = _accelerator(gpus, apple, total_ram, cpu)
    cpu_percent()  # first sample, so the first live() call has a load figure
    return {
        "accelerator": acc,
        "apple": apple,
        "gpus": gpus,
        "bestGpu": acc["name"] if acc["kind"] != "cpu" else "",
        "vramGB": acc["memoryGB"] if acc["kind"] != "cpu" else 0.0,
        "ramGB": total_ram, "freeRamGB": free_ram,
        "cpu": cpu, "cores": os.cpu_count() or 0,
        "os": f"{'macOS ' + platform.mac_ver()[0] if _IS_MAC else platform.system() + ' ' + platform.release()}",
        "recommendations": recommend(acc["memoryGB"], total_ram, apple_silicon=bool(apple),
                                     usable_gb=acc["usableGB"], bandwidth_gbs=acc["bandwidthGBs"]),
        "ollama": ollama_status(),
    }


_LIVE_KEYS = ("vramMB", "freeMB", "usedMB", "utilPct", "memUtilPct", "tempC", "powerW", "powerLimitW",
              "smClockMHz", "memClockMHz", "fanPct", "pstate", "pcieGen", "pcieWidth")


def live():
    """Current usage. Cheap: NVML / sysfs / ioreg reads plus one local HTTP call."""
    gpus = []
    if _IS_MAC:
        a = _apple_live()
        if a["utilPct"] is not None or a["usedMB"] is not None:
            gpus.append({"id": "Apple-0", "index": 0, **a})
    else:
        for g in _nvidia_gpus() + (_linux_amd_gpus() if sys.platform.startswith("linux") else []):
            gpus.append({"id": f"{g['vendor']}-{g['index']}", "index": g["index"], "vendor": g["vendor"], "name": g["name"],
                         **{k: g.get(k) for k in _LIVE_KEYS}})
    total, free = _ram_gb()
    return {"time": round(time.time(), 2), "gpus": gpus, "ramGB": total, "freeRamGB": free,
            "cpuPct": cpu_percent(), "ollama": ollama_loaded()}


def free_model_memory_gb(hw, loaded=None):
    """Memory available for a model's weights and context cache right now: free GPU memory
    plus what Ollama's loaded models occupy (Ollama unloads them to make room)."""
    if not hw:
        return None
    acc = hw.get("accelerator") or {}
    if acc.get("kind") == "apple":
        return acc.get("usableGB")
    if acc.get("kind") != "gpu":
        return 0.0
    group = [g for g in hw.get("gpus", []) if not g.get("integrated") and g.get("vendor") == acc.get("vendor")]
    fresh = {g["index"]: g for g in (_nvidia_gpus() if acc.get("vendor") == "NVIDIA" else [])}
    # AMD/Intel cards seen through Windows report no free-memory figure: count them as free
    # (Ollama unloads other models to make room), minus the usual driver reserve.
    free = sum((fresh.get(g["index"]) or g).get("freeMB", g["vramMB"] - 400) for g in group) / 1024
    in_use = sum(m["vramGB"] for m in (loaded if loaded is not None else ollama_loaded()))
    return round(free + in_use, 2)
