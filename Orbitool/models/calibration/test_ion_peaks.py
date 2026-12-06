"""Item function that cuts one spectrum around each ion and fits its peaks.

The move out of the Calibration tab must not change what the worker computes:
the highest fitted peak inside the ion window wins, and an ion with no peak
still gets a ``(nan, nan)`` placeholder so the columns stay aligned.
"""

import math
from datetime import datetime
from types import SimpleNamespace

import numpy as np
import pytest

from ..peakfit.nofit_func import NoFitFunc
from ..spectrum import Spectrum
from .ion_peaks import splitAndFitIonPeaks

_START = datetime(2026, 12, 6, 8, 0, 0)


def _spectrum():
    mz = np.linspace(99.9, 101.1, 1201)
    intensity = np.exp(-((mz - 100.0) / 0.005) ** 2)
    return Spectrum(
        mz=mz, intensity=intensity, path="sample.raw",
        start_time=_START, end_time=_START)


def test_split_and_fit_returns_the_fitted_peak_and_a_nan_pair_when_missing():
    segment = SimpleNamespace(
        end_point=math.inf, intensity_filter=0.0, rtol=1e-4)

    path, ions_peak = splitAndFitIonPeaks(
        _spectrum(), NoFitFunc(), [100.0, 100.5], 1e-4, [segment])

    assert path == "sample.raw"
    assert len(ions_peak) == 2

    position, intensity = ions_peak[0]
    assert position == pytest.approx(100.0, abs=1e-3)
    assert intensity > 0.5

    assert math.isnan(ions_peak[1][0])
    assert math.isnan(ions_peak[1][1])
