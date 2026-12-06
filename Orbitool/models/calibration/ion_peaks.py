"""Per-ion peak fitting for the Calibration tab's split-and-fit worker item.

The function is module-level so pickling a pool task points the child at this
Qt-free module instead of ``Orbitool.UI.CalibrationUiPy``.  Both the fit
function and the calibrator segments are duck-typed: the parent supplies the
peak-shape fit function and the segments, and this module only calls the
methods the operation needs.
"""

import math
from typing import List, Tuple

import numpy as np

from ..spectrum import safeCutSpectrum, splitPeaks


def splitAndFitIonPeaks(data, fit_func, ions: List[float], rtol: float, segments, **kwargs):
    ions_peak: List[Tuple[float, float]] = []
    mz = data.mz
    intensity = data.intensity
    segment_index = 0
    for ion in ions:
        while segments[segment_index].end_point < ion:
            segment_index += 1
        segment = segments[segment_index]
        delta = ion * rtol
        mz_, intensity_ = safeCutSpectrum(
            mz, intensity, ion - delta, ion + delta)

        peaks = splitPeaks(mz_, intensity_)

        # intensity filter for noise
        peaks = [peak for peak in peaks if peak.maxIntensity >
                 segment.intensity_filter]

        # find highest peak within rtol
        find = False
        if len(peaks) > 0:
            indexes = np.argsort(peak.maxIntensity for peak in peaks)
            peaks = [peaks[index] for index in indexes]

            while len(peaks) > 0:
                peak = peaks.pop()
                target_peaks = fit_func.splitPeak(peak)

                index = np.argmax(
                    [peak.peak_intensity for peak in target_peaks])
                peak = target_peaks[index]
                if abs(peak.peak_position / ion - 1) < segment.rtol:
                    ions_peak.append(
                        (peak.peak_position, peak.peak_intensity))
                    find = True
                    break
        if not find:
            ions_peak.append((math.nan, math.nan))

    return data.path, ions_peak
