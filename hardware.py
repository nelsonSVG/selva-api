"""Local hardware inspection and open-source model fit recommender for SELVA laptops.

Detects real host CPU, RAM, Apple Silicon unified memory, NVIDIA GPU VRAM,
and local Ollama/LM Studio availability using Python stdlib only, then ranks
local open-source models while reminding teams to prioritize free cloud APIs.
"""
import ctypes
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.request import Request, urlopen

TEAM_HARDWARE_PRESETS = [
    {"id": "auto", "label": "Este equipo (auto)"},
    {"id": "mba-8gb", "label": "MacBook Air · 8 GB RAM", "ram_gb": 8, "unified_memory": True, "chip": "Apple Silicon (8 GB)"},
    {"id": "mb-16gb", "label": "MacBook · 16 GB RAM", "ram_gb": 16, "unified_memory": True, "chip": "Apple Silicon (16 GB)"},
    {"id": "mb-24gb", "label": "MacBook Pro · 24 GB RAM", "ram_gb": 24, "unified_memory": True, "chip": "Apple Silicon (24 GB)"},
    {"id": "ws-32gb", "label": "Laptop / Desktop · 32 GB", "ram_gb": 32, "unified_memory": True, "chip": "32 GB RAM / GPU"},
]

LOCAL_OPEN_MODELS = [
    {
        "id": "qwen2.5-coder:1.5b",
        "name": "Qwen 2.5 Coder 1.5B",
        "params": "1.5B",
        "quant": "Q4_K_M",
        "ram_gb": 1.3,
        "context": 16384,
        "workflows": ["fast", "vibecoding"],
        "use_case": "Autocompletado instantáneo, scripts cortos y edición offline sin drenar batería.",
        "api_note": "Útil en modo avión; en línea usa Groq o Cerebras gratis.",
    },
    {
        "id": "phi4-mini:3.8b",
        "name": "Phi-4 Mini 3.8B",
        "params": "3.8B",
        "quant": "Q4_K_M",
        "ram_gb": 2.7,
        "context": 32768,
        "workflows": ["fast", "agentic"],
        "use_case": "Lógica compacta y comandos CLI rápidos en MacBook Air de 8 GB.",
        "api_note": "Para tool-calling complejo prioriza selva/auto-agentic.",
    },
    {
        "id": "qwen3:4b",
        "name": "Qwen3 4B",
        "params": "4B",
        "quant": "Q4_K_M",
        "ram_gb": 2.8,
        "context": 32768,
        "workflows": ["vibecoding", "reasoning", "fast"],
        "use_case": "Mejor equilibrio para laptops de 8 GB: código limpio y razonamiento ligero offline.",
        "api_note": "Excelente respaldo local cuando viajas sin internet.",
    },
    {
        "id": "gemma3:4b",
        "name": "Gemma 3 4B",
        "params": "4B",
        "quant": "Q4_K_M",
        "ram_gb": 3.4,
        "context": 32768,
        "workflows": ["vibecoding", "multimodal"],
        "use_case": "Redacción técnica, UI y explicación de código en equipos de 8 GB.",
        "api_note": "Con internet, Gemini 2.5 Flash gratis ofrece 1M de contexto.",
    },
    {
        "id": "qwen2.5-coder:7b",
        "name": "Qwen 2.5 Coder 7B",
        "params": "7B",
        "quant": "Q4_K_M",
        "ram_gb": 4.9,
        "context": 32768,
        "workflows": ["vibecoding", "agentic"],
        "use_case": "El estándar offline para 16 GB RAM: diffs sólidos, tests y refactor local.",
        "api_note": "En 8 GB corre ajustado; cierra navegador pesado antes.",
    },
    {
        "id": "deepseek-r1:7b",
        "name": "DeepSeek R1 Distill 7B",
        "params": "7B",
        "quant": "Q4_K_M",
        "ram_gb": 5.0,
        "context": 16384,
        "workflows": ["reasoning"],
        "use_case": "Debugging paso a paso y planificación local sin enviar código fuera.",
        "api_note": "Con internet, DeepSeek V4.1 Flash Free en OpenCode Zen es muy superior.",
    },
    {
        "id": "qwen3:8b",
        "name": "Qwen3 8B",
        "params": "8B",
        "quant": "Q4_K_M",
        "ram_gb": 5.4,
        "context": 32768,
        "workflows": ["agentic", "vibecoding", "reasoning"],
        "use_case": "Agente local versátil y tool-calling básico fluido en laptops de 16 GB.",
        "api_note": "En línea prioriza Qwen3 32B/480B vía Groq, Cerebras u OpenRouter.",
    },
    {
        "id": "gemma3:12b",
        "name": "Gemma 3 12B",
        "params": "12B",
        "quant": "Q4_K_M",
        "ram_gb": 8.3,
        "context": 32768,
        "workflows": ["vibecoding", "reasoning"],
        "use_case": "Calidad notable en arquitectura UI y documentación dentro de 16 GB RAM.",
        "api_note": "Requiere ~8.3 GB libres; ideal con pocas apps abiertas.",
    },
    {
        "id": "qwen2.5-coder:14b",
        "name": "Qwen 2.5 Coder 14B",
        "params": "14B",
        "quant": "Q4_K_M",
        "ram_gb": 9.5,
        "context": 32768,
        "workflows": ["agentic", "vibecoding"],
        "use_case": "Edición multiarchivo offline muy fiable para MacBook 16 GB / 24 GB.",
        "api_note": "Tope práctico en 16 GB; para repos grandes usa APIs gratuitas.",
    },
    {
        "id": "deepseek-r1:14b",
        "name": "DeepSeek R1 Distill 14B",
        "params": "14B",
        "quant": "Q4_K_M",
        "ram_gb": 9.6,
        "context": 32768,
        "workflows": ["reasoning"],
        "use_case": "Razonamiento local profundo para algoritmos y análisis privado.",
        "api_note": "Recomendado con >= 16 GB RAM unificada.",
    },
    {
        "id": "devstral:24b",
        "name": "Devstral 24B (Local)",
        "params": "24B",
        "quant": "Q4_K_M",
        "ram_gb": 15.5,
        "context": 32768,
        "workflows": ["agentic"],
        "use_case": "Agente local SWE-grade para equipos de 24 GB o 32 GB RAM.",
        "api_note": "En laptops de 8–16 GB usa mejor APIs gratuitas en la nube.",
    },
    {
        "id": "qwen3:30b-a3b",
        "name": "Qwen3 30B-A3B MoE",
        "params": "30B (3B activos)",
        "quant": "Q4_K_M",
        "ram_gb": 18.8,
        "context": 32768,
        "workflows": ["agentic", "vibecoding", "fast"],
        "use_case": "Velocidad de modelo 3B con conocimiento de 30B para 24 GB–32 GB RAM.",
        "api_note": "Ideal en estaciones de trabajo o MacBook Pro >= 24 GB.",
    },
]


def _run_short(cmd: list[str], timeout: float = 1.5) -> str:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        if res.returncode == 0:
            return (res.stdout or "").strip()
    except Exception:
        pass
    return ""


def _detect_ram_gb() -> float:
    if sys.platform == "darwin":
        raw = _run_short(["sysctl", "-n", "hw.memsize"])
        if raw.isdigit():
            return round(int(raw) / (1024 ** 3), 1)
    if sys.platform.startswith("linux"):
        try:
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith("MemTotal:"):
                    kb = int(line.split()[1])
                    return round(kb / (1024 ** 2), 1)
        except Exception:
            pass
    if sys.platform == "win32":
        try:
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]
            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return round(stat.ullTotalPhys / (1024 ** 3), 1)
        except Exception:
            pass
    try:
        if hasattr(os, "sysconf"):
            pages = os.sysconf("SC_PHYS_PAGES")
            page_size = os.sysconf("SC_PAGE_SIZE")
            if isinstance(pages, int) and isinstance(page_size, int) and pages > 0:
                return round((pages * page_size) / (1024 ** 3), 1)
    except Exception:
        pass
    return 16.0


def _detect_cpu(arch: str) -> str:
    if sys.platform == "darwin":
        brand = _run_short(["sysctl", "-n", "machdep.cpu.brand_string"])
        if brand:
            return brand
    if sys.platform.startswith("linux"):
        try:
            for line in Path("/proc/cpuinfo").read_text().splitlines():
                if line.lower().startswith("model name"):
                    val = line.split(":", 1)[1].strip()
                    if val and val.lower() != "unknown":
                        return val
        except Exception:
            pass
    proc = platform.processor()
    if proc and proc.lower() != "unknown":
        return proc
    arch_map = {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "ARM64", "arm64": "ARM64"}
    return arch_map.get((arch or "").lower(), arch or "CPU estándar")


def _detect_gpu(arch: str, ram_gb: float) -> tuple[str | None, float | None, bool]:
    if sys.platform == "darwin" and "arm" in arch.lower():
        return "Apple Silicon GPU (Memoria Unificada)", ram_gb, True
    smi = _run_short(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"])
    if smi:
        first = smi.splitlines()[0]
        parts = [p.strip() for p in first.split(",")]
        if parts:
            name = parts[0]
            vram = None
            if len(parts) > 1:
                try:
                    vram = round(float(parts[1]) / 1024.0, 1)
                except ValueError:
                    vram = None
            return name, vram, False
    return None, None, False


def _probe_local_ollama() -> list[str]:
    try:
        req = Request("http://127.0.0.1:11434/api/tags", headers={"User-Agent": "SelvaAPI/1.0"})
        with urlopen(req, timeout=0.6) as resp:
            data = json.loads(resp.read(200_000))
            return [str(m.get("name", "")) for m in (data.get("models") or []) if m.get("name")]
    except Exception:
        return []


def detect_hardware() -> dict:
    """Detect real local machine hardware capabilities and local runtimes."""
    arch = platform.machine() or "unknown"
    os_map = {"darwin": "macOS", "win32": "Windows"}
    os_name = os_map.get(sys.platform, "Linux" if sys.platform.startswith("linux") else platform.system())
    ram_gb = _detect_ram_gb()
    cpu = _detect_cpu(arch)
    cores = os.cpu_count() or 4
    gpu_name, vram_gb, unified_memory = _detect_gpu(arch, ram_gb)
    ollama_installed = shutil.which("ollama") is not None
    ollama_tags = _probe_local_ollama()
    lmstudio_installed = (Path.home() / ".lmstudio").exists() or Path("/Applications/LM Studio.app").exists()
    return {
        "os": os_name,
        "arch": arch,
        "cpu": cpu,
        "cores": cores,
        "ram_gb": ram_gb,
        "gpu_name": gpu_name,
        "vram_gb": vram_gb,
        "unified_memory": unified_memory,
        "ollama_installed": ollama_installed,
        "ollama_running": bool(ollama_tags),
        "ollama_models": ollama_tags,
        "lmstudio_installed": lmstudio_installed,
        "profile_label": f"{cpu} · {ram_gb:g} GB RAM" + (" unificada" if unified_memory else ""),
    }


def _usable_budget_gb(ram_gb: float, unified_memory: bool = True, vram_gb: float | None = None) -> float:
    ram = max(2.0, float(ram_gb or 8.0))
    if not unified_memory and vram_gb and vram_gb >= 4.0:
        return round(max(2.0, float(vram_gb) - 0.8), 1)
    if ram <= 8.5:
        reserve = 3.0
    elif ram <= 16.5:
        reserve = 4.5
    else:
        reserve = 5.5
    return round(max(2.0, ram - reserve), 1)


def recommend_local_models(
    ram_gb: float,
    unified_memory: bool = True,
    vram_gb: float | None = None,
    installed_tags: list[str] | None = None,
) -> dict:
    """Evaluate which local open-source models run comfortably on the target hardware."""
    usable = _usable_budget_gb(ram_gb, unified_memory=unified_memory, vram_gb=vram_gb)
    installed_set = {str(t).lower() for t in (installed_tags or [])}

    if ram_gb <= 9:
        tier_summary = "Laptop ligera (8 GB): ideal para modelos locales 1.5B–4B en modo offline; usa APIs gratuitas para OpenCode agéntico."
    elif ram_gb <= 18:
        tier_summary = "Laptop estándar (16 GB): corre con fluidez modelos locales de 7B–14B Q4; mantén las APIs gratuitas para modelos >30B."
    else:
        tier_summary = "Estación amplia (24+ GB): admite modelos locales de 14B–32B MoE además de las rutas API gratuitas."

    evaluated = []
    optimal_count = 0
    tight_count = 0
    for model in LOCAL_OPEN_MODELS:
        req = model["ram_gb"]
        if req <= round(usable * 0.85, 1):
            fit = "optimal"
            fit_label = "Fluido"
            optimal_count += 1
        elif req <= round(usable * 1.08, 1):
            fit = "tight"
            fit_label = "Ajustado"
            tight_count += 1
        else:
            fit = "too_heavy"
            fit_label = "Requiere más RAM"

        mid_lower = model["id"].lower()
        is_installed = mid_lower in installed_set or any(t.startswith(mid_lower) for t in installed_set)
        evaluated.append({
            **model,
            "fit": fit,
            "fit_label": fit_label,
            "installed": is_installed,
            "pull_cmd": f"ollama pull {model['id']}",
        })

    order = {"optimal": 0, "tight": 1, "too_heavy": 2}
    evaluated.sort(key=lambda m: (order[m["fit"]], -m["ram_gb"] if m["fit"] != "too_heavy" else m["ram_gb"]))

    return {
        "ram_gb": round(float(ram_gb), 1),
        "usable_gb": usable,
        "unified_memory": bool(unified_memory),
        "vram_gb": vram_gb,
        "optimal_count": optimal_count,
        "tight_count": tight_count,
        "tier_summary": tier_summary,
        "api_first_advice": (
            "Prioridad SELVA: las APIs gratuitas (OpenCode Zen, OpenRouter, Groq, Gemini, Cerebras) "
            "te dan modelos de 70B–671B con 131K–1M de contexto a $0 sin calentar tu MacBook ni consumir RAM. "
            "Usa estos modelos locales como respaldo offline o para código privado."
        ),
        "models": evaluated,
        "presets": TEAM_HARDWARE_PRESETS,
    }


def analyze_machine(ram_gb: float | None = None, unified_memory: bool | None = None, vram_gb: float | None = None) -> dict:
    """Detect current host machine and compute recommendations (supporting team spec simulation)."""
    host = detect_hardware()
    eff_ram = float(ram_gb) if isinstance(ram_gb, (int, float)) and ram_gb > 0 else host["ram_gb"]
    eff_unified = host["unified_memory"] if unified_memory is None else bool(unified_memory)
    eff_vram = vram_gb if ram_gb is not None else host["vram_gb"]
    rec = recommend_local_models(
        ram_gb=eff_ram,
        unified_memory=eff_unified,
        vram_gb=eff_vram,
        installed_tags=host["ollama_models"],
    )
    return {
        "host": host,
        "simulated": ram_gb is not None,
        "recommendation": rec,
    }
