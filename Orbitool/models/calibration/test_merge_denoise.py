"""Item function that averages one batch, then optionally denoises it.

These tests exercise the ``calibrate_skip`` branch the worker takes when the
user asked for a plain merge: the calibrator is never touched, so a batch of
:class:`Spectrum` objects is enough.  The noise-rows test covers the optional
denoise step (global row first, then one row per configured formula).
"""

import math
from datetime import datetime, timedelta

import numpy as np
import pytest

from ..spectrum import Spectrum
from .merge_denoise import calibrateMergeDenoise

_START = datetime(2026, 12, 6, 8, 0, 0)


def _spectrum(path, offset_minutes, mz, intensity):
    start = _START + timedelta(minutes=offset_minutes)
    return Spectrum(
        mz=np.asarray(mz, dtype=float),
        intensity=np.asarray(intensity, dtype=float),
        path=path, start_time=start, end_time=start + timedelta(seconds=30))


def _kwargs(**overrides):
    kwargs = dict(
        noise_skip=True,
        calibrate_skip=True,
        average_rtol=1e-6,
        quantile=0.5,
        mass_dependent=False,
        n_sigma=2.0,
        spectrum_dependent=False,
        points=np.array([], dtype=float),
        deltas=np.array([], dtype=np.int32),
        params=np.zeros((0, 2, 3), dtype=float),
        subtract=False,
        poly_coef=np.array([0.0]),
        std=0.0,
        formula_names=[],
        formula_masses=[],
        formula_deltas=[],
        formula_useable=[],
    )
    kwargs.update(overrides)
    return kwargs


@pytest.mark.parametrize("paths, expected_path", [
    (("a.raw", "a.raw"), "a.raw"),
    (("a.raw", "b.raw"), ""),
])
def test_calibrate_merge_denoise_aggregates_paths_and_spectrum_fields(
        paths, expected_path):
    first = _spectrum(paths[0], 0, [1.0, 2.0, 3.0], [1.0, 2.0, 1.0])
    second = _spectrum(paths[1], 5, [1.0, 2.0, 3.0], [1.0, 2.0, 1.0])
    data = [(first, [], None), (second, [], None)]

    spectrum, rows = calibrateMergeDenoise(data, **_kwargs())

    assert isinstance(spectrum, Spectrum)
    assert spectrum.path == expected_path
    assert spectrum.start_time == first.start_time
    assert spectrum.end_time == second.end_time
    np.testing.assert_allclose(spectrum.mz, [1.0, 2.0, 3.0])
    np.testing.assert_allclose(spectrum.intensity, [1.0, 2.0, 1.0])
    assert rows == []


def test_calibrate_merge_denoise_denoises_and_builds_the_noise_rows():
    spectrum = _spectrum(
        "noisy.raw", 0, [9, 10, 11, 12, 13, 14, 15], [0, 0, 1, 2, 1, 0, 0])
    data = [(spectrum, [], None)]
    kwargs = _kwargs(
        noise_skip=False,
        poly_coef=np.array([0.5]),
        std=0.25,
        formula_names=["NO3-"],
        formula_masses=[62.0],
        formula_deltas=[0],
        formula_useable=[False],
    )

    merged, rows = calibrateMergeDenoise(data, **kwargs)

    assert [row[0] for row in rows] == ["global", "NO3-"]
    assert rows[0][1] != rows[0][1]  # the global row has a blank mass
    assert rows[0][2] == pytest.approx(0.5)
    assert rows[0][3] == pytest.approx(0.5 + 2.0 * 0.25)
    assert rows[1][1:] == (62.0, 0.0, 0.0)

    np.testing.assert_allclose(merged.mz, [10.0, 11.0, 12.0, 13.0, 14.0])
    np.testing.assert_allclose(merged.intensity, [0.0, 1.0, 2.0, 1.0, 0.0])
    assert merged.path == "noisy.raw"


def test_calibrate_merge_denoise_rejects_an_empty_batch():
    with pytest.raises(ValueError, match="no denoised spectra"):
        calibrateMergeDenoise([], **_kwargs())
