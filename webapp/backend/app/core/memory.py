"""How much memory the system can still hand out."""
from __future__ import annotations

import ctypes
import sys
from typing import Optional


class _MemoryStatus(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_uint32), ("dwMemoryLoad", ctypes.c_uint32)] + [
        (name, ctypes.c_uint64) for name in ("total_phys", "avail_phys", "total_commit", "avail_commit", "total_virtual", "avail_virtual", "avail_extended")]


def available_mb() -> Optional[int]:
    """Windows: RAM plus page file not yet promised to a program, which is what allocations
    fail on even while RAM looks free. Linux: available RAM. None if unknown."""
    try:
        if sys.platform == "win32":
            status = _MemoryStatus(dwLength=ctypes.sizeof(_MemoryStatus))
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return None
            return status.avail_commit >> 20
        with open("/proc/meminfo", encoding="ascii") as f:
            return next(int(line.split()[1]) >> 10 for line in f if line.startswith("MemAvailable:"))
    except (OSError, StopIteration, ValueError):
        return None


def require_mb(needed: int, purpose: str) -> None:
    """Fail readably before starting something that would run the whole PC out of memory."""
    free = available_mb()
    if free is not None and free < needed:
        raise MemoryError(f"{purpose} needs about {needed / 1024:.1f} GB of free memory, but only {free / 1024:.1f} GB is left")
