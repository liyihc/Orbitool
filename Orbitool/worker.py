"""Callables that cross into a process-pool worker.

Every function handed to :class:`multiprocessing.Pool` -- the pool
initializer, the per-item wrapper and the readiness probe -- must live in this
module.  Pickle resolves a callable by importing its defining module in the
child, so a fresh worker imports this module before it runs anything; that
import must stay cheap and UI-free.

Therefore the transitive imports here are limited to the standard library, the
package root (settings/logger), :mod:`Orbitool.config` and the Qt-free memory
counters in :mod:`Orbitool.utils.memory`.  Do not import ``Orbitool.UI``, Qt,
matplotlib, pythonnet/``clr`` or the task machinery from this module.

The task machinery (``Orbitool.UI.manager.thread``) keeps the QThread and
lifecycle code and imports the callables from here; it must never define or
pass its own methods to the pool.  The boundary is enforced by
``Orbitool/UI/manager/tests/test_worker_boundary.py``.
"""

import logging
import os

from Orbitool import logger, setting
from Orbitool.config import _Setting
from Orbitool.utils.memory import format_gb, process_working_set, snapshot

_log = logging.getLogger("Orbitool")

MEGABYTE = 1024 ** 2


def _format_working_set(working_set):
    if working_set is None:
        return "unavailable"
    return f"{working_set / MEGABYTE:.1f} MB"


def init_process(main_setting: _Setting):
    """Pool initializer: pin BLAS, adopt settings, log start-up counters."""
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    os.environ["GOTO_NUM_THREADS"] = "1"
    os.environ["OMP_NUM_THREADS"] = "1"
    setting.update_from(main_setting)

    pid = os.getpid()
    state = snapshot()
    working_set = process_working_set(pid)
    commit_available = (
        format_gb(state.commit_limit - state.commit_total)
        if state is not None else "unavailable")
    ram_available = (
        format_gb(state.ram_available)
        if state is not None else "unavailable")
    logger.i(
        "worker",
        f"init_process() pid={pid} "
        f"working_set={_format_working_set(working_set)} "
        f"commit_available={commit_available} "
        f"ram_available={ram_available}")


def probe(task_func):
    """Readiness probe submitted right after the pool is created.

    ``task_func`` is the task's item callable and is never called: unpickling
    it imports its defining module in this child, so a worker that cannot
    import the task's modules dies before answering instead of silently being
    replaced.  Returns the answering worker's pid, the system snapshot and its
    own working set (measured with the task module already imported); all
    three values cross back through the pool result channel.
    """
    pid = os.getpid()
    return pid, snapshot(), process_working_set(pid)


def process_item(label, func, data, kwargs):
    """Per-item wrapper: run ``func`` and return an exception as a value.

    The pool result channel carries the exception back to the parent, which
    turns it into the task's failure.  ``label`` is unused, kept because the
    pool passes it positionally for every item.
    """
    try:
        ret = func(data, **kwargs)
    except Exception as e:
        _log.error(str(e), exc_info=e)
        return e
    return ret
