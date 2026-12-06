"""Windows memory counters from the performance API, and their user-facing text.

Stdlib-only and Qt-free, so a worker can import it: importing ``Orbitool.utils``
pulls only ``files`` and ``time_format`` (numpy/sortedcontainers), never Qt.

``GetPerformanceInfo`` reports page counts; ``snapshot`` converts them to bytes.
The commit charge is the number the Windows commit limit is enforced against —
the resource that runs out when the "paging file is too small" error appears.
Any OS failure (the call missing, returning zero, or a bad structure) yields
``None`` so a dialog can still be shown without numbers.
"""
from __future__ import annotations

import ctypes
from dataclasses import dataclass
from typing import Optional

GIB = 1024 ** 3


@dataclass(frozen=True)
class MemorySnapshot:
    """System memory counters in bytes at one moment."""
    commit_total: int
    commit_limit: int
    ram_total: int
    ram_available: int


class _PerformanceInformation(ctypes.Structure):
    # PERFORMANCE_INFORMATION from psapi.h.  Fields are SIZE_T page counts,
    # except the leading size and the trailing count DWORDs.
    _fields_ = [
        ("cb", ctypes.c_uint32),
        ("CommitTotal", ctypes.c_size_t),
        ("CommitLimit", ctypes.c_size_t),
        ("CommitPeak", ctypes.c_size_t),
        ("PhysicalTotal", ctypes.c_size_t),
        ("PhysicalAvailable", ctypes.c_size_t),
        ("SystemCache", ctypes.c_size_t),
        ("KernelTotal", ctypes.c_size_t),
        ("KernelPaged", ctypes.c_size_t),
        ("KernelNonpaged", ctypes.c_size_t),
        ("PageSize", ctypes.c_size_t),
        ("HandleCount", ctypes.c_uint32),
        ("ProcessCount", ctypes.c_uint32),
        ("ThreadCount", ctypes.c_uint32),
    ]


def _load_get_performance_info():
    if not hasattr(ctypes, "WinDLL"):
        return None
    try:
        psapi = ctypes.WinDLL("psapi.dll", use_last_error=True)
        function = psapi.GetPerformanceInfo
    except (AttributeError, OSError):
        return None
    function.argtypes = [
        ctypes.POINTER(_PerformanceInformation), ctypes.c_uint32]
    function.restype = ctypes.c_int
    return function


_get_performance_info = _load_get_performance_info()


def snapshot() -> Optional[MemorySnapshot]:
    """Read the current commit and physical-memory counters, or ``None``."""
    if _get_performance_info is None:
        return None
    try:
        info = _PerformanceInformation()
        info.cb = ctypes.sizeof(info)
        if not _get_performance_info(ctypes.byref(info), info.cb):
            return None
        page = info.PageSize
        return MemorySnapshot(
            commit_total=info.CommitTotal * page,
            commit_limit=info.CommitLimit * page,
            ram_total=info.PhysicalTotal * page,
            ram_available=info.PhysicalAvailable * page,
        )
    except Exception:
        return None


def format_gb(byte_count: int) -> str:
    """One decimal is enough for a user to judge pressure at a glance."""
    return f"{byte_count / GIB:.1f} GB"


def format_snapshot(state: Optional[MemorySnapshot]) -> str:
    """One-line summary labelled as the current state, not as a cause."""
    if state is None:
        return "System memory numbers are unavailable."
    return (
        "System right now: committed memory "
        f"{format_gb(state.commit_total)} of {format_gb(state.commit_limit)}, "
        f"RAM available {format_gb(state.ram_available)}"
        f" of {format_gb(state.ram_total)}."
    )
