"""Task and worker failure types for the user-facing failure dialogs.

``WorkerFailure`` is raised by the pool watchdog when a worker process dies;
the classification helpers below decide whether an exception proves a memory
shortage.

Deliberately stdlib-only and Qt-free: the same classification is used from the
UI error fallback and may be called around worker code.  Classification is
signal-based only — explicit exception types and the Windows error code — never
log-text matching, so it does not depend on English or Chinese wording.

The signals are:

* ``MemoryError`` anywhere in the exception chain.  NumPy raises
  ``numpy._core._exceptions._ArrayMemoryError``, a ``MemoryError`` subclass, so
  no NumPy import is needed to recognise it.
* ``OSError.winerror == 1455`` (``ERROR_COMMITMENT_LIMIT``), the Windows
  "paging file is too small" failure.  It may be the raised exception itself or
  the ``__cause__``/``__context__`` of a wrapper such as ``ImportError: DLL load
  failed``.

A plain DLL/module load failure has no such cause and stays unclassified.
"""
from __future__ import annotations

from collections.abc import Iterator

ERROR_COMMITMENT_LIMIT = 1455

# The only worker exit code that proves a memory shortage.  Every other native
# crash code (0xE0434352, 0xC0000409, 0xC0000135, ...) identifies a failure but
# not its cause, so it must not be blamed on memory.
STATUS_NO_MEMORY = 0xC0000017


def format_exit_code(code: int) -> str:
    """Show a Windows process exit code as unsigned hex (e.g. ``0xC0000017``)."""
    return f"0x{code & 0xFFFFFFFF:08X}"


def exit_code_is_memory(code: int) -> bool:
    """Whether one exit code proves the worker ran out of memory.

    Explicit policy: only ``STATUS_NO_MEMORY`` counts.  Any code is compared
    in its unsigned 32-bit form, so the signed ``-1073741801`` maps to
    ``0xC0000017`` too; ``-15`` (the pool's own terminate) does not.
    """
    return (code & 0xFFFFFFFF) == STATUS_NO_MEMORY


class WorkerFailure(Exception):
    """A pool worker process exited while the pool was open.

    ``startup`` separates a failure before any item ran (the readiness probe
    could not be answered) from one in the middle of the run.  ``exitcodes``
    are the Windows exit codes of the workers that died; the dialog shows them
    unsigned.  ``snapshot_start``/``snapshot_failure`` are the parent's memory
    counters at pool start and at detection, and ``worker_count`` is the
    configured pool size.  The message is a technical one-liner for the log;
    the user-facing wording lives in ``UI/utils/failuredialog.py``.
    """

    def __init__(self, *, startup: bool, exitcodes=(), snapshot_start=None,
                 snapshot_failure=None, worker_count=None) -> None:
        self.startup = bool(startup)
        self.exitcodes = tuple(exitcodes)
        self.snapshot_start = snapshot_start
        self.snapshot_failure = snapshot_failure
        self.worker_count = worker_count
        super().__init__(str(self))

    def __str__(self) -> str:
        phase = "during start-up" if self.startup else "during the run"
        codes = ", ".join(
            format_exit_code(code) for code in self.exitcodes) or "unknown"
        count = (
            f" workers={self.worker_count}"
            if self.worker_count is not None else "")
        return f"worker process exited {phase} (exit code {codes}){count}"


def exception_chain(exc: BaseException) -> Iterator[BaseException]:
    """Yield ``exc`` and every cause, context and exception-group member once.

    Walks ``__cause__`` and ``__context__`` (not only the displayed chain) so a
    memory failure hidden behind ``raise ... from`` or an implicit context is
    still seen.  ``seen`` guards against the cycles that chained exceptions can
    form.
    """
    stack = [exc]
    seen: set[int] = set()
    while stack:
        current = stack.pop()
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        yield current
        if isinstance(current, BaseExceptionGroup):
            stack.extend(current.exceptions)
        cause = current.__cause__
        context = current.__context__
        if cause is not None:
            stack.append(cause)
        if context is not None:
            stack.append(context)


def _is_commitment_limit(error: BaseException) -> bool:
    return (isinstance(error, OSError)
            and getattr(error, "winerror", None) == ERROR_COMMITMENT_LIMIT)


def is_memory_shortage(exc: BaseException) -> bool:
    """Whether ``exc`` proves that the machine ran out of memory."""
    for current in exception_chain(exc):
        if isinstance(current, MemoryError) or _is_commitment_limit(current):
            return True
    return False


def worker_failure_is_memory(failure: WorkerFailure) -> bool:
    """Whether a ``WorkerFailure``'s exit code proves a memory shortage.

    A failure may carry several codes (workers that died together); one
    ``STATUS_NO_MEMORY`` is enough, because it is positive evidence.  Codes
    such as ``0xE0434352`` or ``0xC0000409`` prove only that the worker
    crashed, so they stay unproven.
    """
    return any(exit_code_is_memory(code) for code in failure.exitcodes)
