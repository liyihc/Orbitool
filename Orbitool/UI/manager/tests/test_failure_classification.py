"""Evidence-based memory attribution and pressure advice.

The classification helpers are pure: only ``STATUS_NO_MEMORY`` proves a worker
death was caused by memory.  The session baseline and the commit-headroom
comparison live in the Qt-free memory module.  The dialog bodies are driven
through the framework's single ``ui_task`` error fallback at the bottom of this
module.
"""

import importlib

import pytest
from PySide6 import QtCore, QtWidgets

from Orbitool import setting
from Orbitool.errors import (STATUS_NO_MEMORY, WorkerFailure,
                             exit_code_is_memory, worker_failure_is_memory)
from Orbitool.utils import memory
from Orbitool.utils.memory import MemorySnapshot

from ..manager import Manager
from ..task import background, ui_task

task_module = importlib.import_module("Orbitool.UI.manager.task")

# a QApplication with no references gets destroyed, breaking every event
# loop that runs afterwards (each task's busy sleep)
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

GIB = 1024 ** 3
MB = 1024 ** 2


# --- exit-code mapping ----------------------------------------------------

@pytest.mark.parametrize("code", [STATUS_NO_MEMORY, -1073741801])
def test_status_no_memory_exit_code_proves_memory(code):
    # -1073741801 is the signed form of 0xC0000017.
    assert exit_code_is_memory(code)


@pytest.mark.parametrize("code", [
    0xE0434352,  # CLR exception
    0xC0000409,  # stack buffer overrun (the incident dumps)
    0xC0000135,  # DLL not found
    0xC0000142,  # DLL initialization failed
    0xC0000005,  # access violation
    -15,         # pool.terminate(), not a crash code
    3,
])
def test_every_other_exit_code_is_not_memory(code):
    assert not exit_code_is_memory(code)


def test_worker_failure_with_status_no_memory_proves_memory():
    failure = WorkerFailure(startup=False, exitcodes=(STATUS_NO_MEMORY,))
    assert worker_failure_is_memory(failure)


def test_worker_failure_with_other_exit_codes_does_not_prove_memory():
    failure = WorkerFailure(startup=False, exitcodes=(0xC0000409, 3))
    assert not worker_failure_is_memory(failure)


# --- session baseline and estimated need ----------------------------------

@pytest.fixture(autouse=True)
def fresh_baseline():
    memory.reset_worker_baseline()
    yield
    memory.reset_worker_baseline()


def test_fallback_applies_only_when_no_baseline_exists():
    assert memory.get_worker_baseline() is None

    assert memory.estimated_need(3) == 3 * memory.WORKER_BASELINE_FALLBACK
    assert memory.WORKER_BASELINE_FALLBACK == 256 * MB


def test_probe_working_set_is_cached_and_used_for_the_estimated_need():
    memory.set_worker_baseline(200 * MB)

    assert memory.get_worker_baseline() == 200 * MB
    assert memory.estimated_need(4) == 4 * 200 * MB


def test_missing_probe_working_set_keeps_the_fallback():
    memory.set_worker_baseline(None)

    assert memory.get_worker_baseline() is None
    assert memory.estimated_need(2) == 2 * memory.WORKER_BASELINE_FALLBACK


# --- commit-headroom comparison ------------------------------------------

def _state(used, limit=16 * GIB):
    return MemorySnapshot(
        commit_total=used,
        commit_limit=limit,
        ram_total=32 * GIB,
        ram_available=8 * GIB,
    )


def test_headroom_below_need_uses_the_more_constrained_snapshot():
    need = 4 * 200 * MB  # 800 MB
    start = _state(14 * GIB)                    # 2 GB headroom
    failure = _state(16 * GIB - 500 * MB)       # 500 MB headroom

    comparison = memory.compare_headroom(need, start, failure)

    assert comparison.need == need
    assert comparison.start_headroom == 2 * GIB
    assert comparison.failure_headroom == 500 * MB
    assert comparison.constrained_headroom == 500 * MB
    assert comparison.below_need is True


@pytest.mark.parametrize("used", [14 * GIB, 15 * GIB])
def test_headroom_at_or_above_need_is_sufficient(used):
    need = 4 * 200 * MB  # 800 MB
    start = _state(used)

    comparison = memory.compare_headroom(need, start, start)

    assert comparison.constrained_headroom == 16 * GIB - used
    assert comparison.below_need is False


def test_missing_snapshot_falls_back_to_the_other_headroom():
    need = 4 * 200 * MB  # 800 MB

    comparison = memory.compare_headroom(
        need, None, _state(16 * GIB - 500 * MB))

    assert comparison.start_headroom is None
    assert comparison.constrained_headroom == 500 * MB
    assert comparison.below_need is True


def test_no_memory_numbers_mean_no_pressure_claim():
    comparison = memory.compare_headroom(4 * 200 * MB, None, None)

    assert comparison.constrained_headroom is None
    assert comparison.below_need is False


def test_at_need_headroom_is_sufficient():
    need = 800 * MB
    start = _state(16 * GIB - need)

    comparison = memory.compare_headroom(need, start, start)

    assert comparison.constrained_headroom == need
    assert comparison.below_need is False


# --- dialog bodies through the ui_task error fallback ---------------------

class _Widget:
    def __init__(self):
        self.manager = Manager()


@pytest.fixture
def gui_settings(monkeypatch):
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
def worker_warning(monkeypatch):
    calls = []
    monkeypatch.setattr(
        task_module, "showWorkerFailure",
        lambda *args, **kwargs: calls.append(args))
    return calls


@pytest.fixture
def system_memory(monkeypatch):
    state = _state(10 * GIB)
    monkeypatch.setattr(task_module, "snapshot", lambda: state)
    return state


def _raise(error):
    raise error


def _run_worker(work):
    widget = _Widget()

    @ui_task
    async def task(widget):
        await background(work, "work")

    task.func(widget)
    return widget


@pytest.mark.parametrize("startup, outcome", [
    (True, "failed during start-up"),
    (False, "partial results were discarded"),
])
def test_status_no_memory_worker_failure_uses_the_memory_caption(
        startup, outcome, gui_settings, show_info, memory_warning,
        worker_warning, system_memory):
    failure = WorkerFailure(
        startup=startup,
        exitcodes=(STATUS_NO_MEMORY,),
        snapshot_start=_state(10 * GIB),
        snapshot_failure=_state(15 * GIB),
        worker_count=2,
    )

    widget = _run_worker(lambda: _raise(failure))

    assert show_info == []
    assert worker_warning == []
    assert len(memory_warning) == 1
    body, caption = memory_warning[0]
    assert caption == "Short of memory"
    assert "the system is short of memory" in body.lower()
    assert "use cpu cores" in body
    assert "0xC0000017" in body
    assert outcome in body
    assert "Open log folder" in body
    assert not widget.manager.busy


def test_worker_failure_with_memory_error_cause_uses_the_memory_caption(
        gui_settings, show_info, memory_warning, worker_warning, system_memory):
    failure = WorkerFailure(
        startup=False, exitcodes=(3,), worker_count=1)
    failure.__cause__ = MemoryError("Unable to allocate output buffer")

    widget = _run_worker(lambda: _raise(failure))

    assert show_info == []
    assert worker_warning == []
    assert len(memory_warning) == 1
    body, caption = memory_warning[0]
    assert caption == "Short of memory"
    assert "0x00000003" in body
    assert not widget.manager.busy


def test_other_exit_code_with_low_headroom_adds_numbers_and_advice(
        gui_settings, show_info, memory_warning, worker_warning):
    memory.set_worker_baseline(200 * MB)  # 4 workers need 800 MB
    failure = WorkerFailure(
        startup=False,
        exitcodes=(0xC0000409,),
        snapshot_start=_state(16 * GIB - 300 * MB),
        snapshot_failure=_state(16 * GIB - 100 * MB),
        worker_count=4,
    )

    _run_worker(lambda: _raise(failure))

    assert show_info == []
    assert memory_warning == []
    assert len(worker_warning) == 1
    body, caption = worker_warning[0]
    assert caption == "Parallel processing failed"
    assert "0xC0000409" in body
    assert "partial results were discarded" in body
    assert "cannot prove this failure was caused by memory" in body
    assert "0.3 GB" in body   # headroom at pool start
    assert "0.1 GB" in body   # the more constrained headroom at failure
    assert "0.8 GB" in body   # estimated need for 4 workers
    assert "use cpu cores" in body
    assert "the system is short of memory" not in body.lower()


def test_other_exit_code_with_ample_headroom_keeps_unproven_wording(
        gui_settings, show_info, memory_warning, worker_warning):
    memory.set_worker_baseline(200 * MB)
    failure = WorkerFailure(
        startup=False,
        exitcodes=(0xC0000135,),
        snapshot_start=_state(10 * GIB),
        snapshot_failure=_state(11 * GIB),
        worker_count=4,
    )

    _run_worker(lambda: _raise(failure))

    assert show_info == []
    assert memory_warning == []
    assert len(worker_warning) == 1
    body, caption = worker_warning[0]
    assert caption == "Parallel processing failed"
    assert "0xC0000135" in body
    assert "partial results were discarded" in body
    assert "use cpu cores" not in body
    assert "estimated need" not in body
    assert "the system is short of memory" not in body.lower()
