"""User-facing warnings for failures the framework can explain.

Only the modal dialog and the Explorer helper live here; classification and the
memory counters are in the Qt-free ``Orbitool/errors.py`` and
``Orbitool/utils/memory.py``.  The ``ui_task`` error fallback imports this
module's functions by name so tests can replace them at the task module.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess

from PySide6.QtWidgets import QMessageBox

import paths

from ...errors import WorkerFailure, format_exit_code
from ...utils.memory import MemorySnapshot, format_snapshot

MEMORY_CAPTION = "Short of memory"
WORKER_FAILURE_CAPTION = "Parallel processing failed"
OPEN_LOG_FOLDER = "Open log folder"


def memory_warning_text(state: MemorySnapshot | None = None) -> str:
    """The warning body: what happened, the remedy, the numbers, the log."""
    return (
        "Orbitool could not finish because the system is short of memory.\n\n"
        "Close other programs to free memory, lower \"use cpu cores\" on the "
        "Settings → General tab, and retry the task. Fewer CPU cores means "
        "fewer parallel worker processes, so each run needs less memory.\n\n"
        f"{format_snapshot(state)}\n\n"
        "Details were written to log.txt next to Orbitool.exe. Use Open log "
        "folder to find it and attach it to a support request."
    )


def worker_failure_text(failure: WorkerFailure) -> str:
    """Name the worker failure and its exit code without claiming a cause."""
    codes = ", ".join(
        format_exit_code(code) for code in failure.exitcodes) or "unknown"
    if failure.startup:
        happened = (
            "A worker process failed during start-up, before any item was"
            " processed.")
        outcome = "The task was stopped."
    else:
        happened = (
            "A worker process failed in the middle of the run, so one item"
            " could not finish.")
        outcome = (
            "The task was stopped and its partial results were discarded.")
    return (
        f"{happened}\n\n{outcome}\n\nExit code: {codes}\n\n"
        "Details were written to log.txt next to Orbitool.exe. Use Open log"
        " folder to find it and attach it to a support request."
    )


def open_log_folder(log_path=None, root_path=None) -> None:
    """Open Explorer with ``log.txt`` selected.

    Without a log file (or when Explorer cannot select it) open the install
    folder instead, so the button always does something sensible.
    """
    log_path = Path(paths.LOG_PATH if log_path is None else log_path)
    if log_path.is_file():
        subprocess.Popen(["explorer", "/select,", str(log_path)])
        return
    folder = Path(paths.ROOT_PATH if root_path is None else root_path)
    if hasattr(os, "startfile"):
        os.startfile(str(folder))
    else:
        subprocess.Popen(["explorer", str(folder)])


def _show_warning(content: str, cap: str, default_caption: str) -> None:
    box = QMessageBox()
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(cap or default_caption)
    box.setText(str(content))
    open_button = box.addButton(
        OPEN_LOG_FOLDER, QMessageBox.ButtonRole.ActionRole)
    box.addButton(QMessageBox.StandardButton.Ok)
    box.exec()
    if box.clickedButton() is open_button:
        try:
            open_log_folder()
        except Exception:
            pass


def showMemoryWarning(content: str, cap: str = MEMORY_CAPTION) -> None:
    """Modal warning with a warning icon and an Open log folder button."""
    _show_warning(content, cap, MEMORY_CAPTION)


def showWorkerFailure(content: str,
                      cap: str = WORKER_FAILURE_CAPTION) -> None:
    """Modal worker-failure warning; never claims a memory cause."""
    _show_warning(content, cap, WORKER_FAILURE_CAPTION)
