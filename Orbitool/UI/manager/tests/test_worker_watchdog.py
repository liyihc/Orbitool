"""A dead pool worker stops the task instead of leaving it hanging.

These tests drive the real spawn pool deliberately: a worker that dies during
import or in the middle of an item never returns a result, so only the parent's
watchdog can end the run.  There is no autouse synchronous-mode fixture here;
each real-pool test sets and restores the multiprocessing settings itself.
"""

import functools
import importlib
import logging
import multiprocessing
import os
import time

import pytest
from PySide6 import QtCore, QtWidgets

from Orbitool import setting
from Orbitool import worker
from Orbitool.errors import WorkerFailure, format_exit_code
from Orbitool.utils import memory
from ..manager import Manager
from ..task import background, ui_task
from ..thread import EXCEPTION, MultiProcess

thread_module = importlib.import_module("Orbitool.UI.manager.thread")
task_module = importlib.import_module("Orbitool.UI.manager.task")

# a QApplication with no references gets destroyed, breaking QEventLoop
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class abrupt_death_p(MultiProcess):
    """Every item kills its worker with the exit code carried by the input."""

    rollback_calls = 0
    func = staticmethod(os._exit)

    @staticmethod
    def read(file, **kwargs):
        yield file["exit_code"]

    @staticmethod
    def read_len(file, **kwargs):
        return 1

    @staticmethod
    def write(file, rets, **kwargs):
        file["ret"] = list(rets)
        return 0

    @staticmethod
    def exception(file, **kwargs):
        abrupt_death_p.rollback_calls += 1
        file.pop("ret", None)


class _Widget:
    def __init__(self):
        self.manager = Manager()


def _wait_until(cond, timeout=30.0):
    deadline = time.monotonic() + timeout
    while not cond() and time.monotonic() < deadline:
        app.processEvents()
        QtCore.QThread.msleep(5)
    assert cond()


def _raise(error):
    raise error


def test_probe_returns_pid_working_set_and_snapshot():
    pid, state, working_set = worker.probe(abrupt_death_p.func)

    assert pid == os.getpid()
    assert state is not None
    assert 0 < state.commit_total <= state.commit_limit
    assert state.ram_total > 0
    assert working_set is not None and working_set > 0


def test_init_process_logs_pid_working_set_and_counters(caplog):
    with caplog.at_level(logging.INFO, logger="Orbitool"):
        worker.init_process(setting)

    messages = [
        record.getMessage() for record in caplog.records
        if record.name == "Orbitool"]
    line = next(
        message for message in messages
        if message.startswith("[worker] init_process()"))
    assert f"pid={os.getpid()}" in line
    assert "working_set=" in line
    assert "commit_available=" in line
    assert "ram_available=" in line


class _ReadyResult:
    def __init__(self, value):
        self.value = value

    def ready(self):
        return True

    def get(self):
        return self.value


class _PendingResult:
    def ready(self):
        return False


class _RecordingPool:
    def __init__(self, value):
        self.value = value
        self.applied = []

    def apply_async(self, func, args=()):
        self.applied.append((func, args))
        return _ReadyResult(self.value)


class _PendingPool:
    def apply_async(self, func, args=()):
        return _PendingResult()


class _Process:
    def __init__(self, exitcode):
        self.exitcode = exitcode


def test_probe_receives_the_task_item_callable_so_its_module_is_imported():
    pool = _RecordingPool((os.getpid(), None, 1))

    thread_module._wait_for_probe(
        pool, [], None, abrupt_death_p.func, timeout=1)

    # Unpickling the argument imports the callable's module in the child, so
    # a task-module import failure kills the worker before the probe answers.
    assert pool.applied == [(thread_module.probe, (abrupt_death_p.func,))]


def test_any_dead_worker_during_the_probe_wait_is_a_startup_failure(
        monkeypatch):
    slept = []
    monkeypatch.setattr(thread_module, "sleep", lambda _: slept.append(1))

    with pytest.raises(WorkerFailure) as caught:
        thread_module._wait_for_probe(
            _PendingPool(), [_Process(None), _Process(3)], None, worker.probe,
            timeout=30)

    assert caught.value.startup is True
    assert caught.value.exitcodes == (3,)
    assert slept == []


def test_probe_wait_reports_dead_workers_as_a_startup_failure():
    ctx = multiprocessing.get_context("spawn")
    with ctx.Pool(1, initializer=os._exit, initargs=(3,)) as pool:
        processes = list(pool._pool)

        with pytest.raises(WorkerFailure) as caught:
            thread_module._wait_for_probe(
                pool, processes, None, abrupt_death_p.func, timeout=30)

    failure = caught.value
    assert failure.startup is True
    assert 3 in failure.exitcodes


def test_probe_timeout_is_a_startup_failure(monkeypatch):
    from . import watchdog_helpers

    monkeypatch.setattr(thread_module, "probe", watchdog_helpers.slow_probe)
    ctx = multiprocessing.get_context("spawn")
    with ctx.Pool(
            1, initializer=worker.init_process,
            initargs=(setting,)) as pool:
        processes = list(pool._pool)

        with pytest.raises(WorkerFailure) as caught:
            thread_module._wait_for_probe(
                pool, processes, None, worker.probe, timeout=0.5)

    assert caught.value.startup is True


def test_abrupt_worker_death_mid_item_stops_the_run(caplog):
    old_mp = setting.debug.NO_MULTIPROCESS
    old_cores = setting.general.multi_cores
    setting.debug.NO_MULTIPROCESS = False
    setting.general.multi_cores = 1
    try:
        abrupt_death_p.rollback_calls = 0
        file = {"exit_code": 3}
        pp = abrupt_death_p(file)
        notifications = []
        pp.result_ready.connect(
            lambda t: notifications.append(t),
            QtCore.Qt.ConnectionType.DirectConnection)

        with caplog.at_level(logging.INFO, logger="Orbitool"):
            pp.start()
            assert pp.wait(60000), "the run hung after the worker died"

        assert len(notifications) == 1, notifications
        channel, failure = notifications[0]
        assert channel == EXCEPTION
        assert isinstance(failure, WorkerFailure)
        assert failure.startup is False
        assert 3 in failure.exitcodes
        assert abrupt_death_p.rollback_calls == 1
        assert "ret" not in file

        messages = [record.getMessage() for record in caplog.records]
        start_line = next(
            message for message in messages
            if message.startswith("[MultiProcess] _run()"))
        assert "workers=1" in start_line
        assert "baseline=" in start_line
        assert "commit=" in start_line
        assert "ram=" in start_line
        assert any(
            message.startswith("[MultiProcess] _wait_for_probe()")
            and "working_set=" in message
            for message in messages)
        assert any(
            message.startswith("[MultiProcess] _log_worker_failure()")
            and "exit_codes=0x00000003" in message
            for message in messages)
    finally:
        setting.debug.NO_MULTIPROCESS = old_mp
        setting.general.multi_cores = old_cores


def test_pool_dying_during_import_fails_with_a_startup_failure(monkeypatch):
    from . import watchdog_helpers

    old_mp = setting.debug.NO_MULTIPROCESS
    old_cores = setting.general.multi_cores
    setting.debug.NO_MULTIPROCESS = False
    setting.general.multi_cores = 1
    monkeypatch.setattr(
        thread_module, "init_process", watchdog_helpers.exit_initializer)
    try:
        abrupt_death_p.rollback_calls = 0
        pp = abrupt_death_p({"exit_code": 3})
        notifications = []
        pp.result_ready.connect(
            lambda t: notifications.append(t),
            QtCore.Qt.ConnectionType.DirectConnection)

        pp.start()
        assert pp.wait(60000), "the start-up failure hung"

        assert len(notifications) == 1, notifications
        channel, failure = notifications[0]
        assert channel == EXCEPTION
        assert isinstance(failure, WorkerFailure)
        assert failure.startup is True
        assert 3 in failure.exitcodes
        assert abrupt_death_p.rollback_calls == 1
    finally:
        setting.debug.NO_MULTIPROCESS = old_mp
        setting.general.multi_cores = old_cores


def test_worker_death_through_a_task_releases_busy_and_rolls_back_once(
        monkeypatch):
    old_mp = setting.debug.NO_MULTIPROCESS
    old_cores = setting.general.multi_cores
    old_block = setting.debug.thread_block_gui
    setting.debug.NO_MULTIPROCESS = False
    setting.general.multi_cores = 1
    monkeypatch.setattr(setting.debug, "thread_block_gui", False)
    warnings = []
    shown = []
    monkeypatch.setattr(
        task_module, "showWorkerFailure",
        lambda *args: warnings.append(args))
    monkeypatch.setattr(
        task_module, "showInfo",
        lambda *args: shown.append(args))
    try:
        abrupt_death_p.rollback_calls = 0
        widget = _Widget()

        @ui_task
        async def task(widget):
            file = {"exit_code": 3}
            await background(abrupt_death_p(file), "analyzing")

        task.func(widget)
        _wait_until(lambda: not widget.manager.busy)

        assert len(warnings) == 1, warnings
        body, caption = warnings[0]
        assert caption == "Parallel processing failed"
        assert "0x00000003" in body
        assert "partial results were discarded" in body
        assert shown == []
        assert abrupt_death_p.rollback_calls == 1
    finally:
        setting.debug.NO_MULTIPROCESS = old_mp
        setting.general.multi_cores = old_cores
        setting.debug.thread_block_gui = old_block


def test_successful_probe_caches_its_working_set_for_the_session(monkeypatch):
    from . import watchdog_helpers

    known = 123 * 1024 ** 2
    monkeypatch.setattr(
        thread_module, "probe",
        functools.partial(watchdog_helpers.measured_probe, known))
    old_mp = setting.debug.NO_MULTIPROCESS
    old_cores = setting.general.multi_cores
    setting.debug.NO_MULTIPROCESS = False
    setting.general.multi_cores = 1
    memory.reset_worker_baseline()
    try:
        pp = abrupt_death_p({"exit_code": 3})
        pp.start()
        assert pp.wait(60000), "the run hung"

        assert memory.get_worker_baseline() == known
    finally:
        memory.reset_worker_baseline()
        setting.debug.NO_MULTIPROCESS = old_mp
        setting.general.multi_cores = old_cores


def test_format_exit_code_is_unsigned_hex():
    assert format_exit_code(0xC0000017) == "0xC0000017"
    assert format_exit_code(-1073741819) == "0xC0000005"


def test_startup_worker_failure_shows_one_warning_without_blaming_memory(
        monkeypatch):
    monkeypatch.setattr(setting.debug, "thread_block_gui", True)
    monkeypatch.setattr(setting.debug, "NO_MULTIPROCESS", True)
    warnings = []
    shown = []
    memory_warnings = []
    monkeypatch.setattr(
        task_module, "showWorkerFailure",
        lambda *args: warnings.append(args))
    monkeypatch.setattr(
        task_module, "showMemoryWarning",
        lambda *args: memory_warnings.append(args))
    monkeypatch.setattr(
        task_module, "showInfo",
        lambda *args: shown.append(args))
    # A non-memory code proves only that the worker crashed; 0xC0000017 has its
    # own memory-caption test in test_failure_classification.py.
    failure = WorkerFailure(
        startup=True, exitcodes=(0xC0000409,), worker_count=2)
    widget = _Widget()

    @ui_task
    async def task(widget):
        await background(lambda: _raise(failure), "work")

    task.func(widget)

    assert shown == []
    assert memory_warnings == []
    assert len(warnings) == 1
    body, caption = warnings[0]
    assert caption == "Parallel processing failed"
    assert "start" in body.lower()
    assert "0xC0000409" in body
    assert "use cpu cores" not in body
    assert "short of memory" not in body.lower()
    assert not widget.manager.busy
