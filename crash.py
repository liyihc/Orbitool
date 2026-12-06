"""Reporting for failures that happen before (or outside) the application logger.

Deliberately stdlib-only and importable without the ``Orbitool`` package:
importing anything under ``Orbitool`` runs the settings and logger setup, which
can replace the original traceback with a secondary failure (the same reason
``paths.py`` carries no package imports).  Only ``paths`` is imported here.

Two entry points exist:

* :func:`install_child_logging` is called by ``Main.py`` in a multiprocessing
  spawn child, at import time and before ``freeze_support()``/unpickling.  The
  stdlib process bootstrap prints its traceback to ``sys.stderr`` directly (not
  through ``sys.excepthook``), so the child needs a real UTF-8 stream or a
  windowed build shows a PyInstaller script-error box per worker.
* :func:`handle_main_exception` is the main process' top-level handler: it logs
  the traceback as UTF-8, prints it only when a stderr stream exists, and shows
  one native message box naming the error and the log path (Qt may not exist).

Neither path may raise: a reporting failure must never replace the failure
being reported.
"""
from __future__ import annotations

import ctypes
import datetime
import sys
import traceback

import paths

SPAWN_FORK_ARG = "--multiprocessing-fork"
NATIVE_TITLE = "Orbitool failed to start"
MB_ICONERROR = 0x00000010


def is_spawn_child(argv=None) -> bool:
    """Whether this interpreter was started as a multiprocessing spawn child.

    Uses the fork argument in ``sys.argv`` or ``sys.orig_argv`` rather than
    importing ``multiprocessing`` state, because the spawn child must be
    recognised before the process object is unpickled.  A spawn child on
    Python 3.14 can already have ``sys.argv`` rewritten to the parent's
    arguments, while ``sys.orig_argv`` still carries the fork argument.
    """
    if argv is None:
        argv = [*sys.argv, *getattr(sys, "orig_argv", ())]
    return SPAWN_FORK_ARG in argv


def _utf8_safe(text: str) -> str:
    """Replace characters that cannot be encoded as UTF-8 (e.g. lone surrogates)."""
    return text.encode("utf-8", "replace").decode("utf-8")


def format_crash_text(exc_type, exc, tb) -> str:
    """The UTF-8 log text for an exception: a timestamp, newline, then traceback.

    A localized (e.g. zh-CN) exception message is kept verbatim; only characters
    that UTF-8 cannot represent are replaced.
    """
    try:
        body = "".join(traceback.format_exception(exc_type, exc, tb))
    except Exception:
        body = f"{exc_type!r}: {exc!r}\n"
    if not body.endswith("\n"):
        body += "\n"
    return _utf8_safe(f"{datetime.datetime.now().isoformat()}\n{body}")


def write_crash_log(log_path, text: str) -> None:
    """Append ``text`` to ``log_path`` as UTF-8, replacing unencodable characters."""
    with open(log_path, "a", encoding="utf-8", errors="replace") as log_file:
        log_file.write(text)
        if not text.endswith("\n"):
            log_file.write("\n")


def install_child_logging(log_path=None) -> None:
    """Give a spawn child a UTF-8 stderr sink so its traceback reaches the log.

    Call at module import time, before ``freeze_support()`` and before the spawn
    machinery unpickles anything.  A failure while opening the log leaves the
    interpreter as it was instead of raising during start-up.
    """
    if log_path is None:
        log_path = paths.LOG_PATH
    try:
        stream = open(log_path, "a", encoding="utf-8", errors="replace", buffering=1)
    except Exception:
        return

    sys.stderr = stream

    def log_unhandled(exc_type, exc, tb):
        try:
            stream.write(format_crash_text(exc_type, exc, tb))
            stream.flush()
        except Exception:
            pass

    sys.excepthook = log_unhandled


def show_native_message(title: str, text: str) -> None:
    """Show one native error message box (usable before Qt exists)."""
    ctypes.windll.user32.MessageBoxW(None, text, title, MB_ICONERROR)


def _message_body(exc_type, exc, log_path) -> str:
    name = getattr(exc_type, "__name__", "Unknown error")
    try:
        detail = str(exc)
    except Exception:
        detail = ""
    error = f"{name}: {detail}" if detail else name
    return f"{error}\n\nThe traceback was written to:\n{log_path}"


def handle_main_exception(exc_type, exc, tb, *, log_path=None, message_func=None) -> int:
    """Report a failure that prevents start-up; never raises.

    Returns the exit code for the caller to use; the caller (``Main.py``)
    decides to exit.  A spawn child only logs and returns quietly, because its
    traceback must not produce a per-worker error dialog.
    """
    if log_path is None:
        log_path = paths.LOG_PATH

    text = ""
    try:
        text = format_crash_text(exc_type, exc, tb)
    except Exception:
        pass
    if text:
        try:
            write_crash_log(log_path, text)
        except Exception:
            pass

    if is_spawn_child():
        return 1

    if text:
        try:
            stderr = sys.stderr
            if stderr is not None:
                stderr.write(text)
                stderr.flush()
        except Exception:
            pass

    try:
        body = _message_body(exc_type, exc, log_path)
    except Exception:
        body = f"The traceback was written to:\n{log_path}"
    try:
        if message_func is None:
            message_func = show_native_message
        message_func(NATIVE_TITLE, body)
    except Exception:
        pass

    return 1
