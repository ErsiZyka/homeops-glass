"""Local AI (Ollama) model monitoring, 16 GB RAM budget calculation, and prompt test."""

from __future__ import annotations

import threading
import time
from typing import Any

import httpx

from app.config import get_settings

_mock_lock = threading.RLock()
_MOCK_INSTALLED = [
    {
        "name": "qwen2.5:3b-instruct",
        "size_gb": 2.05,
        "family": "qwen2.5",
        "quantization": "Q4_K_M",
        "parameter_size": "3.1B",
        "modified_at": "2026-12-03T18:20:00Z",
    },
    {
        "name": "llama3.2:3b",
        "size_gb": 2.02,
        "family": "llama",
        "quantization": "Q4_K_M",
        "parameter_size": "3.2B",
        "modified_at": "2026-12-01T14:10:00Z",
    },
    {
        "name": "qwen2.5-coder:7b",
        "size_gb": 4.68,
        "family": "qwen2.5",
        "quantization": "Q4_K_M",
        "parameter_size": "7.6B",
        "modified_at": "2026-11-28T21:05:00Z",
    },
    {
        "name": "nomic-embed-text:latest",
        "size_gb": 0.27,
        "family": "nomic-bert",
        "quantization": "F16",
        "parameter_size": "137M",
        "modified_at": "2026-11-20T09:00:00Z",
    },
]
_MOCK_LOADED = [
    {
        "name": "qwen2.5:3b-instruct",
        "size_gb": 2.35,
        "vram_gb": 1.65,
        "expires_at": "2026-12-06T00:15:00Z",
    }
]


def _build_memory_budget(loaded: list[dict[str, Any]], total_ram_gb: float = 16.0) -> dict[str, Any]:
    ai_ram_gb = round(sum(float(m.get("size_gb", 0.0)) for m in loaded), 2)
    os_services_gb = 4.85
    free_gb = round(max(0.0, total_ram_gb - os_services_gb - ai_ram_gb), 2)
    return {
        "total_gb": total_ram_gb,
        "os_and_containers_gb": os_services_gb,
        "ai_loaded_gb": ai_ram_gb,
        "free_headroom_gb": free_gb,
        "recommendation": (
            "Su MI9 (16 GB condivisi con Radeon 760M) i modelli 3B–7B Q4_K_M girano in sicurezza; "
            "evita modelli > 9B contemporaneamente ai container PostgreSQL/Coolify."
        ),
    }


async def get_ai_status() -> dict[str, Any]:
    settings = get_settings()
    base_url = settings.ollama_url.rstrip("/")

    if settings.demo_mode != "true":
        try:
            async with httpx.AsyncClient(timeout=2.5) as client:
                tags_resp = await client.get(f"{base_url}/api/tags")
                ps_resp = await client.get(f"{base_url}/api/ps")
                if tags_resp.status_code == 200:
                    tags_data = tags_resp.json().get("models", [])
                    ps_data = ps_resp.json().get("models", []) if ps_resp.status_code == 200 else []
                    installed = [
                        {
                            "name": m.get("name", "unknown"),
                            "size_gb": round(m.get("size", 0) / (1024**3), 2),
                            "family": (m.get("details") or {}).get("family", "-"),
                            "quantization": (m.get("details") or {}).get("quantization_level", "-"),
                            "parameter_size": (m.get("details") or {}).get("parameter_size", "-"),
                            "modified_at": m.get("modified_at", ""),
                        }
                        for m in tags_data
                    ]
                    loaded = [
                        {
                            "name": m.get("name", "unknown"),
                            "size_gb": round(m.get("size", 0) / (1024**3), 2),
                            "vram_gb": round(m.get("size_vram", 0) / (1024**3), 2),
                            "expires_at": m.get("expires_at", ""),
                        }
                        for m in ps_data
                    ]
                    return {
                        "mode": "live",
                        "online": True,
                        "endpoint": base_url,
                        "installed_models": installed,
                        "loaded_models": loaded,
                        "memory_budget": _build_memory_budget(loaded),
                    }
        except Exception:
            if settings.demo_mode == "false":
                return {
                    "mode": "live",
                    "online": False,
                    "endpoint": base_url,
                    "installed_models": [],
                    "loaded_models": [],
                    "memory_budget": _build_memory_budget([]),
                }

    with _mock_lock:
        loaded_copy = list(_MOCK_LOADED)
        installed_copy = list(_MOCK_INSTALLED)
    return {
        "mode": "demo",
        "online": True,
        "endpoint": base_url,
        "installed_models": installed_copy,
        "loaded_models": loaded_copy,
        "memory_budget": _build_memory_budget(loaded_copy),
    }


async def unload_model(model_name: str) -> dict[str, Any]:
    settings = get_settings()
    base_url = settings.ollama_url.rstrip("/")

    if settings.demo_mode != "true":
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.post(
                    f"{base_url}/api/generate",
                    json={"model": model_name, "prompt": "", "keep_alive": 0},
                )
                if resp.status_code == 200:
                    return {"ok": True, "mode": "live", "model": model_name}
        except Exception:
            if settings.demo_mode == "false":
                raise RuntimeError("Ollama non raggiungibile")

    with _mock_lock:
        _MOCK_LOADED[:] = [m for m in _MOCK_LOADED if m["name"] != model_name]
    return {"ok": True, "mode": "demo", "model": model_name}


async def test_prompt(model_name: str, prompt: str) -> dict[str, Any]:
    settings = get_settings()
    base_url = settings.ollama_url.rstrip("/")

    if settings.demo_mode != "true":
        try:
            t0 = time.perf_counter()
            async with httpx.AsyncClient(timeout=45.0) as client:
                resp = await client.post(
                    f"{base_url}/api/generate",
                    json={"model": model_name, "prompt": prompt, "stream": False},
                )
                if resp.status_code == 200:
                    data = resp.json()
                    elapsed_ms = round((time.perf_counter() - t0) * 1000)
                    eval_count = data.get("eval_count") or 0
                    eval_dur = data.get("eval_duration") or 1
                    tok_s = round(eval_count / (eval_dur / 1e9), 1) if eval_count and eval_dur else None
                    return {
                        "mode": "live",
                        "model": model_name,
                        "response": data.get("response", "").strip(),
                        "latency_ms": elapsed_ms,
                        "tokens_per_sec": tok_s,
                    }
        except Exception:
            if settings.demo_mode == "false":
                raise RuntimeError("Errore chiamata Ollama")

    # Demo simulation
    with _mock_lock:
        if not any(m["name"] == model_name for m in _MOCK_LOADED):
            info = next((m for m in _MOCK_INSTALLED if m["name"] == model_name), None)
            size_gb = round((info["size_gb"] if info else 2.0) * 1.12, 2)
            _MOCK_LOADED.append(
                {
                    "name": model_name,
                    "size_gb": size_gb,
                    "vram_gb": round(size_gb * 0.7, 2),
                    "expires_at": "2026-12-06T00:25:00Z",
                }
            )
    return {
        "mode": "demo",
        "model": model_name,
        "response": (
            f"[Preview {model_name} su Ryzen 5 7640HS + Radeon 760M] "
            f"Prompt ricevuto ({len(prompt)} caratteri). Il server MI9 è operativo e risponde in locale senza chiamate cloud."
        ),
        "latency_ms": 640,
        "tokens_per_sec": 28.4,
    }
