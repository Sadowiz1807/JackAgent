from __future__ import annotations

import ctypes
import os
import platform
import shutil


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _memory_total_mb() -> int:
    if os.name == "nt":
        status = _MEMORYSTATUSEX()
        status.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.ullTotalPhys // (1024 * 1024))
    try:
        pages = os.sysconf("SC_PHYS_PAGES")
        size = os.sysconf("SC_PAGE_SIZE")
        return int(pages * size // (1024 * 1024))
    except (AttributeError, ValueError, OSError):
        return 0


def _uptime_s() -> int:
    if os.name == "nt":
        return int(ctypes.windll.kernel32.GetTickCount64() // 1000)
    try:
        with open("/proc/uptime", encoding="utf-8") as handle:
            return int(float(handle.read().split()[0]))
    except OSError:
        return 0


def run(arguments, context):
    fake = context.config.get("mode") == "fake"
    if fake:
        return {
            "status": "succeeded",
            "data": {
                "platform": "Test",
                "release": "1.0",
                "machine": "x86_64",
                "cpu_count": 4,
                "memory_total_mb": 8192,
                "disk_free_mb": 10240,
                "uptime_s": 60,
            },
        }
    try:
        usage = shutil.disk_usage(context.project_root)
    except OSError:
        usage = None
    return {
        "status": "succeeded",
        "data": {
            "platform": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count() or 1,
            "memory_total_mb": _memory_total_mb(),
            "disk_free_mb": int(usage.free // (1024 * 1024)) if usage else 0,
            "uptime_s": _uptime_s(),
        },
    }
