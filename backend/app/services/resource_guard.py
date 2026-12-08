"""System resource governance (75% CPU, RAM, VRAM, and Disk caps)."""

from __future__ import annotations

import ctypes
import gc
import logging
import os
import pathlib
import shutil
import subprocess
import sys
import time
from typing import Any

from app.config import settings

logger = logging.getLogger("radonc.resource_guard")

_VRAM_CACHE: tuple[float, dict[str, Any] | None] = (0.0, None)


class ResourceBudgetExceeded(RuntimeError):
    """Raised when a system resource exceeds its configured cap ratio (default 75%)."""


def get_cpu_budget(cap_ratio: float | None = None) -> int:
    """Return max logical CPU threads allowed under the configured cap ratio."""
    ratio = settings.resource_cap_ratio if cap_ratio is None else cap_ratio
    total_cores = os.cpu_count() or 4
    return max(1, int(total_cores * ratio))


def apply_process_cpu_cap() -> dict[str, Any]:
    """Bind the current process to <=75% of logical cores and below-normal priority on Windows."""
    max_threads = get_cpu_budget()
    total_cores = os.cpu_count() or 4
    applied = False
    if sys.platform == "win32" and settings.cpu_affinity_enabled:
        try:
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.GetCurrentProcess()
            mask = (1 << max_threads) - 1
            if kernel32.SetProcessAffinityMask(handle, ctypes.c_size_t(mask)):
                applied = True
            # BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
            kernel32.SetPriorityClass(handle, 0x00004000)
        except Exception as exc:
            logger.debug("Windows CPU affinity/priority setup skipped: %s", exc)
    return {
        "total_cores": total_cores,
        "max_threads": max_threads,
        "cap_percent": round(settings.resource_cap_ratio * 100.0, 1),
        "affinity_applied": applied,
    }


def get_ram_stats() -> dict[str, Any]:
    """Read physical RAM totals and current utilization percentage without external deps."""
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
                total_mb = round(stat.ullTotalPhys / (1024 * 1024), 1)
                avail_mb = round(stat.ullAvailPhys / (1024 * 1024), 1)
                used_mb = round(total_mb - avail_mb, 1)
                used_pct = round((used_mb / total_mb) * 100.0, 2) if total_mb > 0 else 0.0
                return {"total_mb": total_mb, "available_mb": avail_mb, "used_mb": used_mb, "used_percent": used_pct}
        except Exception:
            pass
    meminfo = pathlib.Path("/proc/meminfo")
    if meminfo.is_file():
        vals: dict[str, int] = {}
        for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                vals[parts[0].rstrip(":")] = int(parts[1])
        total_kb = vals.get("MemTotal", 0)
        avail_kb = vals.get("MemAvailable", vals.get("MemFree", 0))
        if total_kb > 0:
            total_mb = round(total_kb / 1024.0, 1)
            avail_mb = round(avail_kb / 1024.0, 1)
            used_mb = round(total_mb - avail_mb, 1)
            return {
                "total_mb": total_mb,
                "available_mb": avail_mb,
                "used_mb": used_mb,
                "used_percent": round((used_mb / total_mb) * 100.0, 2),
            }
    return {"total_mb": 0.0, "available_mb": 0.0, "used_mb": 0.0, "used_percent": 0.0}


def get_vram_stats(ttl_seconds: float = 2.0) -> dict[str, Any] | None:
    """Query NVIDIA GPU VRAM via nvidia-smi (cached briefly); returns None if unavailable."""
    global _VRAM_CACHE
    now = time.monotonic()
    if now - _VRAM_CACHE[0] < ttl_seconds:
        return _VRAM_CACHE[1]

    result: dict[str, Any] | None = None
    try:
        from app.services.ollama import _no_window_subprocess_kwargs

        proc = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.total,memory.used,memory.free", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
            **_no_window_subprocess_kwargs(),
        )
        if proc.returncode == 0 and proc.stdout.strip():
            first = proc.stdout.strip().splitlines()[0]
            parts = [float(p.strip()) for p in first.split(",")]
            if len(parts) >= 3 and parts[0] > 0:
                total_mb, used_mb, free_mb = parts[0], parts[1], parts[2]
                result = {
                    "total_mb": total_mb,
                    "used_mb": used_mb,
                    "free_mb": free_mb,
                    "used_percent": round((used_mb / total_mb) * 100.0, 2),
                }
    except Exception:
        result = None

    _VRAM_CACHE = (now, result)
    return result


def get_disk_stats(target_path: pathlib.Path | str | None = None) -> dict[str, Any]:
    """Read disk usage for the data directory or repository root."""
    path = pathlib.Path(target_path or settings.data_dir or pathlib.Path(__file__).resolve().parents[3])
    probe = path if path.exists() else path.parent
    usage = shutil.disk_usage(probe)
    used_pct = round((usage.used / usage.total) * 100.0, 2) if usage.total > 0 else 0.0
    return {
        "path": str(probe),
        "total_gb": round(usage.total / (1024 ** 3), 2),
        "used_gb": round(usage.used / (1024 ** 3), 2),
        "free_gb": round(usage.free / (1024 ** 3), 2),
        "used_percent": used_pct,
    }


def check_ram_budget(cap_ratio: float | None = None) -> dict[str, Any]:
    ratio = settings.resource_cap_ratio if cap_ratio is None else cap_ratio
    cap_pct = ratio * 100.0
    stats = get_ram_stats()
    if stats["total_mb"] > 0 and stats["used_percent"] >= cap_pct:
        gc.collect()
        stats = get_ram_stats()
        if stats["used_percent"] >= cap_pct and settings.enforce_resource_caps:
            raise ResourceBudgetExceeded(
                f"System RAM usage is {stats['used_percent']}% (cap: {cap_pct:.0f}%)."
            )
    return stats


def check_vram_budget(cap_ratio: float | None = None) -> dict[str, Any] | None:
    ratio = settings.resource_cap_ratio if cap_ratio is None else cap_ratio
    cap_pct = ratio * 100.0
    stats = get_vram_stats()
    if stats and stats["used_percent"] >= cap_pct and settings.enforce_resource_caps:
        raise ResourceBudgetExceeded(
            f"GPU VRAM usage is {stats['used_percent']}% (cap: {cap_pct:.0f}%)."
        )
    return stats


def check_disk_budget(
    target_path: pathlib.Path | str | None = None,
    min_free_gb: float | None = None,
) -> dict[str, Any]:
    threshold_gb = settings.min_free_disk_gb if min_free_gb is None else min_free_gb
    stats = get_disk_stats(target_path)
    if stats["total_gb"] > 0 and stats["free_gb"] < threshold_gb and settings.enforce_resource_caps:
        raise ResourceBudgetExceeded(
            f"Free disk space on {stats['path']} is {stats['free_gb']} GB (minimum required: {threshold_gb:.1f} GB)."
        )
    return stats


def enforce_preflight_resource_budgets(target_path: pathlib.Path | str | None = None) -> dict[str, Any]:
    """Run RAM, VRAM, and Disk pre-flight checks before launching heavy workloads."""
    ram = check_ram_budget()
    vram = check_vram_budget()
    disk = check_disk_budget(target_path=target_path)
    return {"ram": ram, "vram": vram, "disk": disk}


def get_resource_snapshot(target_path: pathlib.Path | str | None = None) -> dict[str, Any]:
    """Return non-raising resource utilization snapshot for /api/runtime."""
    cap_pct = round(settings.resource_cap_ratio * 100.0, 1)
    ram = get_ram_stats()
    vram = get_vram_stats()
    disk = get_disk_stats(target_path=target_path)
    cpu = {
        "total_cores": os.cpu_count() or 4,
        "max_threads": get_cpu_budget(),
        "cap_percent": cap_pct,
    }
    within_budget = (
        ram["used_percent"] < cap_pct
        and disk["free_gb"] >= settings.min_free_disk_gb
        and (vram is None or vram["used_percent"] < cap_pct)
    )
    return {
        "cap_percent": cap_pct,
        "min_free_disk_gb": settings.min_free_disk_gb,
        "enforce_caps": settings.enforce_resource_caps,
        "within_budget": within_budget,
        "cpu": cpu,
        "ram": ram,
        "vram": vram,
        "disk": disk,
    }
