import math
import pathlib

import numpy as np
import pandas as pd
import pytest

from .....models.spectrum import Peak, PeakTags
from .. import normal_distribution as normal_distribution_module
from ..nd import func
from ..normal_distribution import (
    MIN_SPLIT_POSITION_GAP, NormalDistributionFunc, areSplitPositionsValid)

root = pathlib.Path(__file__).parent
RESOLUTION = 150000.0
WINDOW = 0.004
SAMPLE_COUNT = 400


def sigma_norm(resolution):
    return 1 / (2 * math.sqrt(2 * math.log(2)) * resolution)


def make_peak(positions, areas, resolution=RESOLUTION):
    mz = np.linspace(positions[0] - WINDOW, positions[-1] + WINDOW, SAMPLE_COUNT)
    norm = sigma_norm(resolution)
    intensity = np.zeros_like(mz)
    for position, area in zip(positions, areas):
        sigma = norm * math.sqrt(position / 200) * position
        intensity += func(mz, area, position, sigma)
    return Peak(mz=mz, intensity=intensity)


def make_fit_func(resolution=RESOLUTION):
    return NormalDistributionFunc(
        peak_fit_sigma=sigma_norm(resolution), peak_fit_res=resolution)


def test_split():
    fit_func = NormalDistributionFunc(
        peak_fit_sigma=2.852197450904393e-06,
        peak_fit_res=148889.02590153966)
    data = pd.read_csv(root.joinpath("peak_1.csv"))
    peak = Peak(mz=data["mz"], intensity=data["intensity"])
    peaks = fit_func.splitPeak(peak)
    assert peaks


@pytest.mark.parametrize("areas", [
    [1.0, 2.0, 3.0],
    [3.0, 1.0, 2.0],
    [3.0, 2.0, 1.0],
])
def test_split_keeps_peaks_whose_areas_are_not_in_mz_order(areas):
    positions = np.array([100.0, 100.02, 100.04])

    peaks = make_fit_func().splitPeak(make_peak(positions, areas))

    assert len(peaks) == len(positions)
    np.testing.assert_allclose(
        [peak.peak_position for peak in peaks], positions, rtol=0, atol=1e-4)
    assert all(peak.tags != PeakTags.Fail.value for peak in peaks)


@pytest.mark.parametrize("positions, valid", [
    ([100.0, 100.02, 100.04], True),
    ([100.04, 100.0, 100.02], True),
    ([100.0, 100.02], True),
    ([100.0, 100.0 + MIN_SPLIT_POSITION_GAP / 2], False),
    ([99.99, 100.0], False),
    ([100.04, 100.05], False),
])
def test_are_split_positions_valid(positions, valid):
    assert areSplitPositionsValid(np.array(positions), 99.995, 100.045) is valid


def test_split_reduces_peaks_when_components_coincide(monkeypatch):
    def curve_fit_returning_coincident_peaks(func_, mz, intensity, p0, **kwargs):
        p0 = np.array(p0, dtype=float)
        if len(p0) > 2:
            p0[3] = p0[1]
        return p0, None

    monkeypatch.setattr(normal_distribution_module, "curve_fit",
                        curve_fit_returning_coincident_peaks)
    peak = make_peak([100.0, 100.02, 100.04], [3.0, 2.0, 1.0])

    peaks = make_fit_func().splitPeak(peak)

    assert len(peaks) == 1
