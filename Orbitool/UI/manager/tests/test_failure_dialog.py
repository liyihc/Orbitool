"""Memory-shortage failures get one actionable warning instead of the raw text.

The tests drive the framework's single ``ui_task`` error fallback with a plain
worker thread, so classification, message text and dialog invocation are
covered without opening a real window.  The classification helper and the
log-folder wrapper are also checked directly.
"""

import importlib

import pytest
from PySide6 import QtCore, QtWidgets

from Orbitool import setting
from Orbitool.errors import is_memory_shortage
from Orbitool.utils import memory
from Orbitool.utils.memory import MemorySnapshot

from ..manager import Manager
from ..task import background, ui_task

task_module = importlib.import_module("Orbitool.UI.manager.task")
failuredialog = importlib.import_module("Orbitool.UI.utils.failuredialog")

# a QApplication with no references gets destroyed, breaking every event
# loop that runs afterwards (each task's busy sleep)
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

GIB = 1024 ** 3


def _commitment_limit_error():
    error = OSError("The paging file is too small to complete this operation")
    error.winerror = 1455  # ERROR_COMMITMENT_LIMIT
    return error


class _ArrayMemoryError(MemoryError):
    """Stands in for NumPy's allocation error, a MemoryError subclass."""


def worker_memory_boom():
    raise MemoryError("Unable to allocate output buffer")


def worker_dll_commitment_boom():
    try:
        raise _commitment_limit_error()
    except OSError as cause:
        raise ImportError("DLL load failed while importing _thermo") from cause


def worker_plain_dll_boom():
    raise ImportError(
        "DLL load failed while importing _thermo: The specified module"
        " could not be found.")


def worker_value_boom():
    raise ValueError("boom from worker")


class _Widget:
    def __init__(self):
        self.manager = Manager()


def _run_worker(work):
    """Drive one background step through the real ui_task error fallback."""
    widget = _Widget()

    @ui_task
    async def task(widget):
        await background(work, "work")

    task.func(widget)
    return widget


@pytest.fixture(autouse=True)
def debug_settings(monkeypatch):
    monkeypatch.setattr(setting.debug, "thread_block_gui", True)
    monkeypatch.setattr(setting.debug, "NO_MULTIPROCESS", True)


@pytest.fixture
def show_info(monkeypatch):
    calls = []
    monkeypatch.setattr(
        task_module, "showInfo",
        lambda *args, **kwargs: calls.append(args))
    return calls


@pytest.fixture
def memory_warning(monkeypatch):
    calls = []
    monkeypatch.setattr(
        task_module, "showMemoryWarning",
        lambda *args, **kwargs: calls.append(args))
    return calls


@pytest.fixture
def system_memory(monkeypatch):
    snapshot = MemorySnapshot(
        commit_total=int(1.5 * GIB),
        commit_limit=8 * GIB,
        ram_total=16 * GIB,
        ram_available=int(0.5 * GIB),
    )
    monkeypatch.setattr(task_module, "snapshot", lambda: snapshot)
    return snapshot


# --- classification -------------------------------------------------------

def test_memory_error_is_a_memory_shortage():
    assert is_memory_shortage(MemoryError("out of memory"))


def test_numpy_array_memory_error_subclass_is_a_memory_shortage():
    assert is_memory_shortage(_ArrayMemoryError("allocate 555. KiB"))


def test_commitment_limit_oserror_is_a_memory_shortage():
    assert is_memory_shortage(_commitment_limit_error())


def test_commitment_limit_error_through_a_cause_chain_is_a_memory_shortage():
    try:
        raise _commitment_limit_error()
    except OSError as cause:
        import_error = ImportError("DLL load failed while importing _thermo")
        import_error.__cause__ = cause

    assert is_memory_shortage(import_error)


def test_commitment_limit_error_through_a_context_chain_is_a_memory_shortage():
    import_error = None
    try:
        try:
            raise _commitment_limit_error()
        except OSError:
            raise ImportError("DLL load failed while importing _thermo")
    except ImportError as caught:
        import_error = caught
        assert caught.__cause__ is None
        assert caught.__context__ is not None

    assert is_memory_shortage(import_error)


def test_commitment_limit_error_inside_an_exception_group_is_recognised():
    group = BaseExceptionGroup(
        "start-up failed", [ValueError("bad setting"), _commitment_limit_error()])
    assert is_memory_shortage(group)


def test_plain_dll_import_error_is_not_a_memory_shortage():
    error = ImportError(
        "DLL load failed while importing _thermo: The specified module"
        " could not be found.")
    assert not is_memory_shortage(error)


def test_ordinary_error_is_not_a_memory_shortage():
    assert not is_memory_shortage(ValueError("boom"))


# --- memory counters ------------------------------------------------------

def test_snapshot_format_uses_gb_with_one_decimal():
    snapshot = MemorySnapshot(
        commit_total=int(1.5 * GIB),
        commit_limit=8 * GIB,
        ram_available=int(0.5 * GIB),
        ram_total=16 * GIB,
    )

    text = memory.format_snapshot(snapshot)

    assert "1.5 GB" in text
    assert "8.0 GB" in text
    assert "0.5 GB" in text
    assert "16.0 GB" in text
    assert "committed memory" in text
    assert "RAM available" in text


def test_snapshot_format_handles_unavailable_counters():
    text = memory.format_snapshot(None)
    assert "unavailable" in text.lower()


def test_snapshot_returns_positive_windows_counters():
    snapshot = memory.snapshot()

    assert snapshot is not None
    assert 0 < snapshot.commit_total <= snapshot.commit_limit
    assert 0 < snapshot.ram_total
    assert 0 <= snapshot.ram_available <= snapshot.ram_total


def test_snapshot_returns_none_when_the_os_call_fails(monkeypatch):
    monkeypatch.setattr(memory, "_get_performance_info", lambda *args: 0)

    assert memory.snapshot() is None


# --- ui_task error fallback ----------------------------------------------

def test_memory_error_shows_one_warning_with_remedy_and_numbers(
        show_info, memory_warning, system_memory):
    widget = _run_worker(worker_memory_boom)

    assert show_info == []
    assert len(memory_warning) == 1
    body, caption = memory_warning[0]
    assert caption == "Short of memory"
    assert "short of memory" in body.lower()
    assert "Close other programs" in body
    assert "use cpu cores" in body
    assert "Settings → General" in body
    assert "retry" in body.lower()
    assert "Open log folder" in body
    assert "committed memory" in body
    assert "1.5 GB" in body and "8.0 GB" in body
    assert "RAM available" in body
    assert "0.5 GB" in body and "16.0 GB" in body
    assert not widget.manager.busy


def test_commitment_limit_behind_dll_import_error_shows_the_warning(
        show_info, memory_warning, system_memory):
    _run_worker(worker_dll_commitment_boom)

    assert show_info == []
    assert len(memory_warning) == 1
    assert memory_warning[0][1] == "Short of memory"


def test_plain_dll_load_failure_keeps_the_information_dialog(
        show_info, memory_warning, system_memory):
    _run_worker(worker_plain_dll_boom)

    assert memory_warning == []
    assert show_info == [(
        "DLL load failed while importing _thermo: The specified module"
        " could not be found.",)]


def test_unclassified_error_keeps_the_existing_information_dialog(
        show_info, memory_warning, system_memory):
    widget = _run_worker(worker_value_boom)

    assert memory_warning == []
    assert show_info == [("boom from worker",)]
    assert not widget.manager.busy


def test_memory_warning_still_shows_when_os_counters_are_unavailable(
        show_info, memory_warning, monkeypatch):
    monkeypatch.setattr(task_module, "snapshot", lambda: None)

    _run_worker(worker_memory_boom)

    assert show_info == []
    assert len(memory_warning) == 1
    body, caption = memory_warning[0]
    assert caption == "Short of memory"
    assert "unavailable" in body.lower()
    assert "use cpu cores" in body


# --- Open log folder ------------------------------------------------------

def test_open_log_folder_selects_an_existing_log(monkeypatch, tmp_path):
    log_path = tmp_path / "log.txt"
    log_path.write_text("log", encoding="utf-8")
    popen_calls = []
    startfile_calls = []
    monkeypatch.setattr(
        failuredialog.subprocess, "Popen",
        lambda args: popen_calls.append(args))
    monkeypatch.setattr(
        failuredialog.os, "startfile",
        lambda path: startfile_calls.append(path), raising=False)

    failuredialog.open_log_folder(log_path, tmp_path)

    assert popen_calls == [["explorer", "/select,", str(log_path)]]
    assert startfile_calls == []


def test_open_log_folder_opens_the_install_folder_when_log_is_missing(
        monkeypatch, tmp_path):
    log_path = tmp_path / "log.txt"  # never created
    popen_calls = []
    startfile_calls = []
    monkeypatch.setattr(
        failuredialog.subprocess, "Popen",
        lambda args: popen_calls.append(args))
    monkeypatch.setattr(
        failuredialog.os, "startfile",
        lambda path: startfile_calls.append(path), raising=False)

    failuredialog.open_log_folder(log_path, tmp_path)

    assert startfile_calls == [str(tmp_path)]
    assert popen_calls == []
