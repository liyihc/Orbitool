from datetime import datetime

import numpy as np

from ..functions import calcSeriesItem, calcSumSeriesItem
from ...peakfit import NoFitFunc
from ...spectrum import Spectrum


def _spectrum() -> Spectrum:
    start = datetime(2026, 12, 6, 8, 0, 0)
    end = datetime(2026, 12, 6, 8, 0, 1)
    # One peak (max 3.0 at m/z 100.0) between two zero runs.
    mz = np.array([98.0, 98.5, 99.0, 99.5, 100.0, 100.5, 101.0, 101.5, 102.0])
    intensity = np.array([0.0, 0.0, 0.0, 1.0, 3.0, 1.0, 0.0, 0.0, 0.0])
    return Spectrum(mz=mz, intensity=intensity, path="sample.raw",
                    start_time=start, end_time=end)


def test_calc_series_item_returns_the_peak_max_for_a_hit_and_none_for_a_miss():
    spectrum = _spectrum()

    time, series = calcSeriesItem(
        spectrum, NoFitFunc(), [(99.0, 101.0), (200.0, 201.0)], (98.0, 102.0))

    assert time == spectrum.start_time
    assert series == [(100.0, 3.0), None]


def test_calc_sum_series_item_returns_the_peak_sum_for_the_range():
    spectrum = _spectrum()

    time, value = calcSumSeriesItem(
        spectrum, NoFitFunc(), (98.0, 102.0), "peak_intensity")

    assert time == spectrum.start_time
    assert value == 3.0
