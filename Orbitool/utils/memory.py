"""Windows memory counters from the performance API, and their user-facing text.

Stdlib-only and Qt-free, so a worker can import it: importing ``Orbitool.utils``
pulls only ``files`` and ``time_format`` (numpy/sortedcontainers), never Qt.

``GetPerformanceInfo`` reports page counts; ``snapshot`` converts them to bytes.
``process_working_set`` reads one process's ``GetProcessMemoryInfo`` counters
for the worker start-up line.  The commit charge is the number the Windows
commit limit is enforced against — the resource that runs out when the "paging
file is too small" error appears.  Any OS failure (the call missing, returning
zero, or a bad structure) yields ``None`` so a dialog can still be shown without
numbers.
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


class _ProcessMemoryCounters(ctypes.Structure):
    # PROCESS_MEMORY_COUNTERS from psapi.h.  The working set is in bytes.
    _fields_ = [
        ("cb", ctypes.c_uint32),
        ("PageFaultCount", ctypes.c_uint32),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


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

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_VM_READ = 0x0010


def _load_process_memory_info():
    if not hasattr(ctypes, "WinDLL"):
        return None
    try:
        kernel32 = ctypes.WinDLL("kernel32.dll", use_last_error=True)
        psapi = ctypes.WinDLL("psapi.dll", use_last_error=True)
        open_process = kernel32.OpenProcess
        close_handle = kernel32.CloseHandle
        get_current_process = kernel32.GetCurrentProcess
        get_process_memory_info = psapi.GetProcessMemoryInfo
    except (AttributeError, OSError):
        return None
    open_process.argtypes = [
        ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    open_process.restype = ctypes.c_void_p
    close_handle.argtypes = [ctypes.c_void_p]
    close_handle.restype = ctypes.c_int
    get_current_process.argtypes = []
    get_current_process.restype = ctypes.c_void_p
    get_process_memory_info.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(_ProcessMemoryCounters),
        ctypes.c_uint32]
    get_process_memory_info.restype = ctypes.c_int
    return (open_process, close_handle, get_current_process,
            get_process_memory_info)


_process_memory_info = _load_process_memory_info()


def process_working_set(pid: Optional[int] = None) -> Optional[int]:
    """The working set of ``pid`` in bytes, or ``None`` when unavailable.

    Opens the process with the query/read rights ``GetProcessMemoryInfo``
    needs, reads the counters, and always closes the handle.  ``pid=None``
    reads the calling process.  Workers call this for their start-up line; the
    parent can use it for any live worker.
    """
    if _process_memory_info is None:
        return None
    open_process, close_handle, get_current_process, get_info = \
        _process_memory_info
    handle = None
    owns_handle = False
    try:
        if pid is None:
            handle = get_current_process()
        else:
            handle = open_process(
                PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, False, pid)
            owns_handle = True
        if not handle:
            return None
        counters = _ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        if not get_info(handle, ctypes.byref(counters), counters.cb):
            return None
        return int(counters.WorkingSetSize)
    except Exception:
        return None
    finally:
        if owns_handle and handle:
            close_handle(handle)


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
