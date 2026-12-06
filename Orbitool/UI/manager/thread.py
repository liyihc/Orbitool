import logging
import threading
import time
from collections import deque
from multiprocessing import Pool
from multiprocessing.pool import AsyncResult
from queue import Queue
from typing import (Any, Deque, Generator, Generic, Iterable, List, Tuple,
                    TypeVar, final)

from PySide6 import QtCore

from ... import setting
from ...errors import WorkerFailure, format_exit_code
from ...logger import logger as log
from ...utils.memory import (MEGABYTE, format_gb, get_worker_baseline,
                             set_worker_baseline, snapshot)
from ...worker import init_process, probe, process_item
from ..utils import sleep
from . import manager
from .progress import ProgressScope

logger = logging.getLogger("Orbitool")

# result-signal payload channel: (RESULT, value) or (EXCEPTION, exception).
# Receivers dispatch on the tag, never on the payload's truthiness, so falsy
# values (0 / empty tuple / None) round-trip untouched.
RESULT = "result"
EXCEPTION = "exception"

# Cold-disk and antivirus delays can make the first worker import take minutes;
# tests monkeypatch this to keep the start-up path quick.
PROBE_TIMEOUT = 300.0


def _dead_worker_exitcodes(processes) -> tuple[int, ...]:
    """Exit codes of the held process objects that have already exited."""
    return tuple(
        code for code in (process.exitcode for process in processes)
        if code is not None)


def _memory_fields(state) -> str:
    if state is None:
        return "commit=unavailable ram=unavailable"
    return (
        f"commit={format_gb(state.commit_total)}/{format_gb(state.commit_limit)}"
        f" ram={format_gb(state.ram_available)}/{format_gb(state.ram_total)}")


def _format_working_set(working_set) -> str:
    if working_set is None:
        return "unknown"
    return f"{working_set / MEGABYTE:.1f} MB"


def _log_worker_failure(failure: WorkerFailure) -> None:
    codes = ", ".join(
        format_exit_code(code) for code in failure.exitcodes) or "unknown"
    log.error(
        "MultiProcess",
        f"_log_worker_failure() workers={failure.worker_count}"
        f" exit_codes={codes}"
        f" start[{_memory_fields(failure.snapshot_start)}]"
        f" failure[{_memory_fields(failure.snapshot_failure)}]")


def _wait_for_probe(pool, processes, start_snapshot, task_func, timeout=None,
                    is_aborted=None):
    """Submit the readiness probe and wait for a worker to answer.

    ``task_func`` is the task's item callable; it is pickled to the probe, so
    unpickling the argument imports the task's module in the child before the
    probe answers.  ``processes`` are the ``Pool`` workers snapshotted right
    after creation.  A worker that cannot import the task module dies without
    answering; the held ``Process`` objects keep their ``exitcode`` readable
    even after the pool drops and replaces the dead worker.  Raises
    ``WorkerFailure`` with ``startup=True`` when any held worker has exited or
    the probe misses the timeout.  ``is_aborted`` lets a user abort break the
    wait without being reported as a worker failure (returns ``None`` then).
    """
    if timeout is None:
        timeout = PROBE_TIMEOUT

    def startup_failure():
        return WorkerFailure(
            startup=True,
            exitcodes=_dead_worker_exitcodes(processes),
            snapshot_start=start_snapshot,
            snapshot_failure=snapshot(),
            worker_count=len(processes))

    result = pool.apply_async(probe, (task_func,))
    deadline = time.monotonic() + timeout
    while not result.ready():
        if is_aborted is not None and is_aborted():
            return None
        if any(process.exitcode is not None for process in processes):
            raise startup_failure()
        if time.monotonic() >= deadline:
            raise startup_failure()
        sleep(.1)

    try:
        answered = result.get()
    except Exception as e:
        raise startup_failure() from e
    if isinstance(answered, tuple) and len(answered) >= 3:
        log.i(
            "MultiProcess",
            f"_wait_for_probe() working_set={_format_working_set(answered[2])}")
    return answered


class Thread(QtCore.QThread):
    result_ready = QtCore.Signal(tuple)

    def __init__(self, func, args=(), kwargs={}) -> None:
        super().__init__()
        self.func = func
        self.args = args
        self.kwargs = kwargs
        self.result = None
        self.tqdm: manager.TQDMER = None

    def run(self):
        try:
            with ProgressScope(self.tqdm):
                result = self.func(*self.args, **self.kwargs)
            self.result = (RESULT, result)
        except Exception as e:
            self.result = (EXCEPTION, e)
        self.result_ready.emit(self.result)

    def set_tqdmer(self, tqdmer: manager.TQDMER):
        self.tqdm = tqdmer


Data = TypeVar("Data")
Result = TypeVar("Result")


class MultiProcess(QtCore.QThread, Generic[Data, Result]):
    result_ready = QtCore.Signal(tuple)

    @final
    def __init__(self, file, read_kwargs: dict = None, func_kwargs: dict = None, write_kwargs: dict = None) -> None:
        super().__init__()
        self.file = file
        self.read_kwargs = read_kwargs or {}
        self.func_kwargs = func_kwargs or {}
        self.write_kwargs = write_kwargs or {}
        self.aborted = False
        self.tqdm: manager.TQDMER = None
        self.result = None
        self._emitted = False
        self._finished_normally = False
        self._rolled_back = False
        self._emit_lock = threading.Lock()

    @final
    def finished_emit(self, t: tuple) -> bool:
        """Emit the terminal notification; the first one wins.

        Returns True when this call emitted, False when a previous
        notification already won and this one was suppressed. Records
        whether the winner was a normal RESULT, which is what decides if
        a late abort must roll the file back (it must not).
        """
        with self._emit_lock:
            if self._emitted:
                suppressed = t
            else:
                self._emitted = True
                self.result = t
                self._finished_normally = t[0] == RESULT
                suppressed = None
        if suppressed is not None:
            if suppressed[0] == EXCEPTION:
                exc = suppressed[1]
                logger.error(
                    "finished notification already sent, suppressed", exc_info=exc)
            return False
        self.result_ready.emit(t)
        return True

    @final
    def set_tqdmer(self, tqdmer: manager.TQDMER):
        self.tqdm = tqdmer

    @final
    def run(self):
        try:
            if self.tqdm is None:
                self.tqdm = manager.TQDMER()
            with ProgressScope(self.tqdm):
                if setting.debug.NO_MULTIPROCESS:
                    self._single_run_memory()
                else:
                    self._run()
        except Exception as e:
            self.finished_emit((EXCEPTION, e))
        finally:
            self._finish_cleanup()

    @final
    def _finish_cleanup(self):
        # An abort only rolls back when it won the terminal notification.
        # A natural completion that emitted first must not roll back even if
        # a late abort raced in after it (first terminal notification wins).
        if self.aborted and not self._finished_normally:
            try:
                self._rollback()
            except Exception as e:
                logger.error(str(e), exc_info=e)

    @final
    def _run(self):
        file = self.file
        results: Deque[AsyncResult] = deque()
        queue = Queue()
        length = self.read_len(file, **self.read_kwargs)
        lock = QtCore.QMutex()

        def read_iter():
            it = iter(self.read(file, **self.read_kwargs))
            while True:
                try:
                    lock.lock()
                    value = next(it)
                except StopIteration as e:
                    return
                finally:
                    lock.unlock()
                yield value

        def write_queue():
            tqdm = self.tqdm(msg="write", length=length)
            while True:
                result = queue.get()
                if result is None:
                    break
                lock.lock()
                yield result
                lock.unlock()
                tqdm.update()

        write_thread = Thread(
            self.write, (file, write_queue()), self.write_kwargs)
        write_thread.start()

        multi_cores = setting.general.multi_cores
        times = setting.pop_global_val("multi-process-tmp-times", 1.)

        with Pool(multi_cores, initializer=init_process, initargs=(setting,)) as pool:
            def abort():
                queue.put(None)
                pool.terminate()

            start_snapshot = snapshot()
            startup_workers = list(pool._pool)
            log.i(
                "MultiProcess",
                f"_run() workers={len(startup_workers)}"
                f" baseline={_format_working_set(get_worker_baseline())}"
                f" {_memory_fields(start_snapshot)}")

            def stop_worker_failure(failure: WorkerFailure):
                _log_worker_failure(failure)
                self.finished_emit((EXCEPTION, failure))
                # No second notification: set the flag _finish_cleanup needs so
                # the existing rollback runs exactly once.
                self.aborted = True
                abort()

            try:
                answered = _wait_for_probe(
                    pool, startup_workers, start_snapshot, self.func,
                    is_aborted=lambda: self.aborted)
            except WorkerFailure as failure:
                if self.aborted:
                    return abort()
                stop_worker_failure(failure)
                return
            if answered is None:  # the user aborted during the probe wait
                return abort()
            if self.aborted:
                return abort()

            # The probe's own working set is the session's per-worker baseline;
            # the failure dialog multiplies it by the configured worker count.
            if isinstance(answered, tuple) and len(answered) >= 3:
                set_worker_baseline(answered[2])

            # A worker that exited while the probe was answered is still a
            # crash; only a clean start gets the fresh mid-run snapshot.
            startup_exitcodes = _dead_worker_exitcodes(startup_workers)
            if startup_exitcodes:
                stop_worker_failure(WorkerFailure(
                    startup=True,
                    exitcodes=startup_exitcodes,
                    snapshot_start=start_snapshot,
                    snapshot_failure=snapshot(),
                    worker_count=len(startup_workers)))
                return

            # A worker replaced between the checks above must not fail the run
            # at once, so the mid-run watch starts from a fresh snapshot.
            run_workers = list(pool._pool)

            def dead_worker_failure():
                exitcodes = _dead_worker_exitcodes(run_workers)
                if not exitcodes:
                    return None
                return WorkerFailure(
                    startup=False,
                    exitcodes=exitcodes,
                    snapshot_start=start_snapshot,
                    snapshot_failure=snapshot(),
                    worker_count=len(run_workers))

            def wait_to_ready(force: bool):
                if len(results) == 0:
                    return
                ret = results[0]
                while not ret.ready():
                    if self.aborted:
                        return
                    failure = dead_worker_failure()
                    if failure is not None:
                        if not self.aborted:
                            stop_worker_failure(failure)
                        return
                    if not force:
                        not_ready_num = len(
                            [r for r in results if not r.ready()])
                        # could put more task
                        if not_ready_num < multi_cores and len(results) < times * multi_cores:
                            return
                    sleep(.1)
                    if self.aborted:
                        return
                while len(results) > 0 and results[0].ready():
                    ret = results.popleft().get()
                    if isinstance(ret, Exception):
                        self.finished_emit((EXCEPTION, ret))
                        self.abort()
                        return
                    queue.put(ret)

            for i, input_data in self.tqdm(
                    enumerate(read_iter()),
                    length=length, msg="read",
                    immediate=True):

                if self.aborted:
                    return abort()
                results.append(pool.apply_async(
                    process_item, (i, self.func, input_data, self.func_kwargs)))
                wait_to_ready(False)

            while results:
                if self.aborted:
                    return abort()
                wait_to_ready(True)

            queue.put(None)

        write_thread.wait()
        self.finished_emit(write_thread.result)

    @final
    def _single_run_memory(self):
        file = self.file

        def read_process():
            for i, data in enumerate(self.tqdm(self.read(file, **self.read_kwargs), "process")):
                if self.aborted:
                    return
                yield process_item(i, self.func, data, self.func_kwargs)
        ret = self.write(file, read_process(), **self.write_kwargs)
        self.finished_emit((RESULT, ret))

    @final
    def abort(self, send=True):
        self.aborted = True
        if send:
            self.finished_emit(
                (EXCEPTION, RuntimeError("Aborted")))

    @final
    def _rollback(self):
        if self._rolled_back:
            return
        self._rolled_back = True
        self.exception(self.file)

    @staticmethod
    def func(data: Data, **kwargs) -> Result:
        raise NotImplementedError()

    @staticmethod
    def read(file, **kwargs) -> Generator[Data, Any, Any]:
        raise NotImplementedError()
        # example
        for i in range(10):
            yield i

    @staticmethod
    def read_len(file, **read_kwargs) -> int:
        return -1

    @staticmethod
    def write(file, rets: Iterable[Result], **kwargs):
        raise NotImplementedError()
        # example
        for ret in rets:
            print(ret)
        return file

    @staticmethod
    def exception(file, **kwargs):
        raise NotImplementedError()
