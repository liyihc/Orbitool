"""The worker-process import boundary for the pool callables.

The pool pickles its initializer and its per-item wrapper into a freshly
spawned interpreter, so those callables must be importable without the UI
stack.  These tests drive the boundary in a fresh interpreter and through a
real spawn pool; they assert on ``sys.modules`` membership, not on private
helpers or import order.
"""

import logging
import multiprocessing
import subprocess
import sys
import traceback
from pathlib import Path

import pytest

from Orbitool import setting
from Orbitool.worker import init_process, process_item

ROOT = Path(__file__).resolve().parents[4]

# A module is forbidden when it is one of these packages or lives under it.
FORBIDDEN = ("Orbitool.UI", "PySide6", "shiboken6", "matplotlib", "pythonnet", "clr")

# Runs inside the pool worker (where ``process_item`` calls ``eval``) and
# reports the forbidden modules that ended up in the child's sys.modules.
UI_PROBE = (
    "sorted(m for m in __import__('sys').modules if m == 'Orbitool.UI' "
    "or m.startswith('Orbitool.UI.') "
    "or m.split('.')[0] in ('PySide6', 'shiboken6', 'matplotlib', 'pythonnet', 'clr'))"
)


def _fresh_import_probe(module_name: str) -> None:
    """Import ``module_name`` in a fresh interpreter and fail on UI imports.

    A fake ``pytest`` module is installed first so importing the Orbitool
    package root (settings and logger) does not create or append the
    repository's ``log.txt``.
    """
    script = f"""
import sys, types
sys.modules["pytest"] = types.ModuleType("pytest")
import {module_name}
forbidden = {FORBIDDEN!r}
bad = sorted(m for m in sys.modules if any(m == p or m.startswith(p + ".") for p in forbidden))
if bad:
    raise SystemExit("forbidden modules loaded: " + ", ".join(bad))
"""
    proc = subprocess.run(
        [sys.executable, "-B", "-c", script],
        cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, (
        f"fresh interpreter importing {module_name} loaded forbidden modules\n"
        f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}")


@pytest.mark.parametrize("module_name", [
    "Orbitool.worker",
    "Orbitool.models.spectrum.functions",
    "Orbitool.models.calibration.ion_peaks",
    "Orbitool.models.calibration.merge_denoise",
    "Orbitool.models.peakfit.base_fit_func",
    "Orbitool.models.timeseries.functions",
])
def test_worker_side_modules_import_no_ui_stack_in_a_fresh_interpreter(
        module_name):
    _fresh_import_probe(module_name)


def test_denoise_item_function_is_owned_by_the_model_layer():
    from Orbitool.UI.NoiseUiPy import ReadFromFile
    from Orbitool.models.spectrum.functions import buildSpectrumItem

    assert ReadFromFile.func is buildSpectrumItem
    assert ReadFromFile.func.__module__ == "Orbitool.models.spectrum.functions"


def test_calibration_item_functions_are_owned_by_the_model_layer():
    from Orbitool.UI.CalibrationUiPy import CalibrateMergeDenoise, SplitAndFitPeak
    from Orbitool.models.calibration.ion_peaks import splitAndFitIonPeaks
    from Orbitool.models.calibration.merge_denoise import calibrateMergeDenoise

    assert SplitAndFitPeak.func is splitAndFitIonPeaks
    assert SplitAndFitPeak.func.__module__ == "Orbitool.models.calibration.ion_peaks"
    assert CalibrateMergeDenoise.func is calibrateMergeDenoise
    assert CalibrateMergeDenoise.func.__module__ == "Orbitool.models.calibration.merge_denoise"


def test_calibration_task_classes_keep_the_parent_side_hooks():
    from Orbitool.UI.CalibrationUiPy import CalibrateMergeDenoise, SplitAndFitPeak

    for cls in (SplitAndFitPeak, CalibrateMergeDenoise):
        for name in ("read", "read_len", "write", "exception"):
            hook = getattr(cls, name)
            assert hook.__module__ == "Orbitool.UI.CalibrationUiPy", name


def test_peak_fit_item_function_is_owned_by_the_model_layer():
    from Orbitool.UI.PeakFitUiPy import SplitPeaks
    from Orbitool.models.peakfit.base_fit_func import splitPeakItem

    assert SplitPeaks.func is splitPeakItem
    assert SplitPeaks.func.__module__ == "Orbitool.models.peakfit.base_fit_func"


def test_peak_fit_task_class_keeps_the_parent_side_hooks():
    from Orbitool.UI.PeakFitUiPy import SplitPeaks

    for name in ("read", "read_len", "write", "exception"):
        hook = getattr(SplitPeaks, name)
        assert hook.__module__ == "Orbitool.UI.PeakFitUiPy", name


def test_timeseries_item_functions_are_owned_by_the_model_layer():
    from Orbitool.UI.TimeseriesesUiPy import CalcSumTimeSeries, CalcTimeseries
    from Orbitool.models.timeseries.functions import (
        calcSeriesItem, calcSumSeriesItem)

    assert CalcTimeseries.func is calcSeriesItem
    assert CalcTimeseries.func.__module__ == "Orbitool.models.timeseries.functions"
    assert CalcSumTimeSeries.func is calcSumSeriesItem
    assert CalcSumTimeSeries.func.__module__ == "Orbitool.models.timeseries.functions"


def test_timeseries_task_classes_keep_the_parent_side_hooks():
    from Orbitool.UI.TimeseriesesUiPy import CalcSumTimeSeries, CalcTimeseries
    from Orbitool.UI.manager.thread import MultiProcess

    for cls in (CalcTimeseries, CalcSumTimeSeries):
        for name in ("read", "read_len", "write"):
            hook = getattr(cls, name)
            assert hook.__module__ == "Orbitool.UI.TimeseriesesUiPy", name
        # Rollback stays inherited from the framework; the move must not add
        # an override.
        assert "exception" not in cls.__dict__
        assert cls.exception is MultiProcess.exception


def test_pool_callables_are_defined_in_the_worker_module():
    import Orbitool.UI.manager.thread as thread_module

    assert init_process.__module__ == "Orbitool.worker"
    assert process_item.__module__ == "Orbitool.worker"
    # The task machinery re-exports the callables; it must not own them.
    assert thread_module.init_process is init_process
    assert thread_module.process_item is process_item
    assert not hasattr(thread_module.MultiProcess, "process")


def _boom(data, **kwargs):
    raise ValueError(f"boom {data}")


def test_process_item_returns_exception_as_value_and_logs_traceback(caplog):
    with caplog.at_level(logging.ERROR, logger="Orbitool"):
        result = process_item(7, _boom, "item", {})

    assert isinstance(result, ValueError)
    assert str(result) == "boom item"

    records = [r for r in caplog.records if r.name == "Orbitool"]
    assert len(records) == 1
    assert records[0].getMessage() == "boom item"
    assert records[0].levelno == logging.ERROR
    exc_type, exc, tb = records[0].exc_info
    assert exc_type is ValueError and exc is result
    formatted = "".join(traceback.format_exception(exc_type, exc, tb))
    assert "in _boom" in formatted


def test_spawned_worker_runs_item_without_importing_the_ui():
    ctx = multiprocessing.get_context("spawn")
    with ctx.Pool(1, initializer=init_process, initargs=(setting,)) as pool:
        loaded_ui = pool.apply_async(
            process_item, (0, eval, UI_PROBE, {})).get(timeout=300)

    assert loaded_ui == []
