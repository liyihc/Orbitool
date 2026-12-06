"""Classify task and worker exceptions for the user-facing failure dialogs.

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
