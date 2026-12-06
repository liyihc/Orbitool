"""Callables that cross into a process-pool worker.

Every function handed to :class:`multiprocessing.Pool` -- the pool
initializer and the per-item wrapper today, the readiness probe later -- must
live in this module.  Pickle resolves a callable by importing its defining
module in the child, so a fresh worker imports this module before it runs
anything; that import must stay cheap and UI-free.

Therefore the transitive imports here are limited to the standard library and
the package root (settings/logger) plus :mod:`Orbitool.config`.  Do not import
``Orbitool.UI``, Qt, matplotlib, pythonnet/``clr`` or the task machinery from
this module.

The task machinery (``Orbitool.UI.manager.thread``) keeps the QThread and
lifecycle code and imports the callables from here; it must never define or
pass its own methods to the pool.  The boundary is enforced by
``Orbitool/UI/manager/tests/test_worker_boundary.py``.
"""

import logging
import os

from Orbitool import setting
from Orbitool.config import _Setting

logger = logging.getLogger("Orbitool")


def init_process(main_setting: _Setting):
    """Pool initializer: pin BLAS to one thread and adopt the parent settings."""
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    os.environ["GOTO_NUM_THREADS"] = "1"
    os.environ["OMP_NUM_THREADS"] = "1"
    setting.update_from(main_setting)


def process_item(label, func, data, kwargs):
    """Per-item wrapper: run ``func`` and return an exception as a value.

    The pool result channel carries the exception back to the parent, which
    turns it into the task's failure.  ``label`` is unused, kept because the
    pool passes it positionally for every item.
    """
    try:
        ret = func(data, **kwargs)
    except Exception as e:
        logger.error(str(e), exc_info=e)
        return e
    return ret
