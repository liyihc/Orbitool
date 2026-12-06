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
MEGABYTE = 1024 ** 2

# A fresh worker's own import footprint before it has answered the readiness
# probe.  256 MB is deliberately small: the probe normally supplies a measured
# baseline, and this value only keeps the pressure estimate possible when that
# baseline is missing (for example a worker died before answering).
WORKER_BASELINE_FALLBACK = 256 * MEGABYTE


@dataclass(frozen=True)
class MemorySnapshot:
    """System memory counters in bytes at one moment."""
    commit_total: int
    commit_limit: int
    ram_total: int
    ram_available: int


# Session cache of the most recent readiness-probe working set.  It lives in
# this module because both the parent (at pool start) and the failure dialog
# read it; ``reset_worker_baseline`` makes the global state testable.
_worker_baseline: Optional[int] = None


def get_worker_baseline() -> Optional[int]:
    """The cached per-worker working set, or ``None`` before any probe."""
    return _worker_baseline


def set_worker_baseline(working_set: Optional[int]) -> None:
    """Cache a probe's working set for this session.

    A missing or non-positive reading leaves the cache untouched, so
    ``estimated_need`` falls back only when no usable baseline exists.
    """
    global _worker_baseline
    if working_set is not None and working_set > 0:
        _worker_baseline = int(working_set)


def reset_worker_baseline() -> None:
    """Forget the cached baseline (tests, and a clean session)."""
    global _worker_baseline
    _worker_baseline = None


def estimated_need(worker_count: Optional[int]) -> int:
    """Bytes the configured worker processes are estimated to need.

    The configured count times the cached probe working set, or times
    ``WORKER_BASELINE_FALLBACK`` when no probe has reported one yet.  Never
    used to block or pre-empt a task; only to interpret a failure.
    """
    per_worker = (
        _worker_baseline
        if _worker_baseline is not None else WORKER_BASELINE_FALLBACK)
    count = 1 if worker_count is None else max(int(worker_count), 0)
    return count * per_worker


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


@dataclass(frozen=True)
class HeadroomComparison:
    """The expected worker need against the commit headroom observed.

    ``constrained_headroom`` is the smaller of the available measurements, so
    a pool that started with room but failed under pressure is still reported
    as constrained.  A missing measurement is skipped; no measurement at all
    means there is no evidence to report (``below_need`` is ``False``).
    """
    need: int
    start_headroom: Optional[int]
    failure_headroom: Optional[int]

    @property
    def constrained_headroom(self) -> Optional[int]:
        values = [
            value for value in (self.start_headroom, self.failure_headroom)
            if value is not None]
        return min(values) if values else None

    @property
    def below_need(self) -> bool:
        headroom = self.constrained_headroom
        return headroom is not None and headroom < self.need


def commit_headroom(state: Optional[MemorySnapshot]) -> Optional[int]:
    """Bytes of commit still available, or ``None`` when unreadable."""
    if state is None:
        return None
    return max(state.commit_limit - state.commit_total, 0)


def compare_headroom(need: int,
                     snapshot_start: Optional[MemorySnapshot] = None,
                     snapshot_failure: Optional[MemorySnapshot] = None,
                     ) -> HeadroomComparison:
    """Compare the expected need with the headroom at start and failure."""
    return HeadroomComparison(
        need=need,
        start_headroom=commit_headroom(snapshot_start),
        failure_headroom=commit_headroom(snapshot_failure),
    )


def headroom_below(need: int,
                   snapshot_start: Optional[MemorySnapshot] = None,
                   snapshot_failure: Optional[MemorySnapshot] = None) -> bool:
    """Whether the more constrained observed headroom is below ``need``."""
    return compare_headroom(
        need, snapshot_start, snapshot_failure).below_need
