"""Calibrate, merge and denoise one batch for the Calibration worker item.

The function is module-level so pickling a pool task points the child at this
Qt-free module instead of ``Orbitool.UI.CalibrationUiPy``.  A ``Calibrator`` is
duck-typed: the parent hands the per-spectrum calibrators through the batch,
and this module only calls ``calibrate_mz``.
"""

import math
from typing import List, Tuple

import numpy as np

from ..spectrum import (Spectrum, averageSpectra, denoiseWithParams,
                        getGlobalShownNoise, getNoiseLODFromParam,
                        getNoiseParams, safeSplitSpectrum)


def calibrateMergeDenoise(data: List[Tuple[Spectrum, List[float], list]],
                          noise_skip: bool, calibrate_skip: bool, average_rtol: float,
                          quantile: float, mass_dependent: bool, n_sigma: bool,
                          spectrum_dependent: bool, points: np.ndarray, deltas: np.ndarray,
                          params: np.ndarray, subtract: bool, poly_coef: np.ndarray, std: float,
                          formula_names: List[str], formula_masses: List[float],
                          formula_deltas: List[int], formula_useable: List[bool],
                          **kwargs
                          ) -> Tuple[Spectrum, List[Tuple[str, float, float, float]]]:
    if not data:
        raise ValueError("no denoised spectra to calibrate")
    spectra = []
    paths = set()
    start_times = []
    end_times = []
    for spectrum, separators, calibrators in data:
        if not calibrate_skip:
            if calibrators is None:
                raise ValueError(
                    f"no calibration info for path {spectrum.path}")
            mz = []
            for mz_part, calibrator in zip(safeSplitSpectrum(spectrum.mz, spectrum.intensity, separators), calibrators):
                mz.append(calibrator.calibrate_mz(mz_part))
            spectrum.mz = np.concatenate(mz)
        spectra.append((spectrum.mz, spectrum.intensity,
                        (spectrum.end_time - spectrum.start_time).total_seconds()))
        paths.add(spectrum.path)
        start_times.append(spectrum.start_time)
        end_times.append(spectrum.end_time)

    path = paths.pop() if len(paths) == 1 else ""
    mz, intensity = averageSpectra(
        spectra, average_rtol, drop_input=True)

    # (formula, mass, noise, LOD); the "global" row carries a blank mass. This
    # is the same table the Noise tab shows, computed on the calibrated and
    # averaged spectrum, and it is what the Spectra List export writes later.
    rows: List[Tuple[str, float, float, float]] = []

    if not noise_skip:
        if spectrum_dependent:
            fit_points = np.asarray(formula_masses, dtype=float)
            fit_deltas = np.asarray(formula_deltas, dtype=np.int32)
            poly_coef, std, slt, params = getNoiseParams(
                mz, intensity, quantile, mass_dependent, fit_points, fit_deltas)
            points = fit_points[slt]
            deltas = fit_deltas[slt]
            param_index = 0
            for i, name in enumerate(formula_names):
                if slt[i]:
                    noise, lod = getNoiseLODFromParam(
                        params[param_index], n_sigma)
                    param_index += 1
                else:
                    noise, lod = 0.0, 0.0
                rows.append((name, float(formula_masses[i]),
                             float(noise), float(lod)))
        else:
            param_index = 0
            for i, name in enumerate(formula_names):
                if formula_useable[i]:
                    noise, lod = getNoiseLODFromParam(
                        params[param_index], n_sigma)
                    param_index += 1
                else:
                    noise, lod = 0.0, 0.0
                rows.append((name, float(formula_masses[i]),
                             float(noise), float(lod)))

        global_noise, global_lod = getGlobalShownNoise(
            poly_coef, n_sigma, std)
        rows.insert(0, ("global", math.nan,
                        float(global_noise), float(global_lod)))

        mz, intensity = denoiseWithParams(
            mz, intensity, poly_coef, std, params, points, deltas, n_sigma, subtract)

    spectrum = Spectrum(
        mz=mz, intensity=intensity, path=path,
        start_time=min(start_times), end_time=max(end_times))
    return spectrum, rows
